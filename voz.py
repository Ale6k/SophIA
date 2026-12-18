"""Voz: texto→fala (Edge grátis ou ElevenLabs) e fala→texto (Whisper local ou ElevenLabs Scribe)."""
from __future__ import annotations

import asyncio
import hashlib
import io
import threading
import time
from pathlib import Path

import httpx

ELEVEN = "https://api.elevenlabs.io/v1"


class ErroVoz(RuntimeError):
    pass


# ---------------------------------------------------------------- texto → fala
def assinatura_tts(cfg: dict, papel: str) -> str:
    t = cfg["tts"]
    if usa_eleven(cfg):
        voz = t["eleven_voz_tutor" if papel == "tutor" else "eleven_voz"] or t["eleven_voz"]
        return f"el|{voz}|{t['eleven_modelo']}|{t['eleven_velocidade']}|{t['eleven_estabilidade']}"
    voz = t["edge_voz_tutor" if papel == "tutor" else "edge_voz"]
    return f"edge|{voz}|{t['edge_velocidade']}"


def usa_eleven(cfg: dict) -> bool:
    t = cfg["tts"]
    return t["provedor"] == "elevenlabs" and bool(t["eleven_chave"]) and bool(t["eleven_voz"])


def chave_cache(texto: str, cfg: dict, papel: str) -> str:
    return hashlib.sha1(f"{assinatura_tts(cfg, papel)}\n{texto}".encode()).hexdigest()[:12]


def falar(texto: str, destino: Path, cfg: dict, papel: str = "leitor",
          anterior: str = "", seguinte: str = "", tentativas: int = 3) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    # cada chamada usa o seu .part: duas gerações do mesmo trecho (player e MP3) não se atrapalham
    tmp = destino.with_name(f"{destino.stem}.{threading.get_ident()}.part")
    ultimo = None
    for tentativa in range(tentativas):
        try:
            if usa_eleven(cfg):
                _eleven_tts(texto, tmp, cfg, papel, anterior, seguinte)
            else:
                _edge_tts(texto, tmp, cfg, papel)
            tmp.replace(destino)
            return
        except ErroVoz:
            raise
        except Exception as e:             # o serviço de voz às vezes derruba a conexão
            ultimo = e
            if tentativa + 1 < tentativas:
                time.sleep(min(1.5 * (tentativa + 1), 6))
    tmp.unlink(missing_ok=True)
    raise ErroVoz(f"Falha ao gerar a voz: {ultimo}")


def _edge_tts(texto: str, destino: Path, cfg: dict, papel: str) -> None:
    import edge_tts

    t = cfg["tts"]
    voz = t["edge_voz_tutor" if papel == "tutor" else "edge_voz"]
    asyncio.run(edge_tts.Communicate(texto, voz, rate=t["edge_velocidade"]).save(str(destino)))


def _eleven_tts(texto, destino, cfg, papel, anterior, seguinte) -> None:
    t = cfg["tts"]
    voz = (t["eleven_voz_tutor"] if papel == "tutor" else "") or t["eleven_voz"]
    corpo = {
        "text": texto,
        "model_id": t["eleven_modelo"],
        "voice_settings": {"stability": float(t["eleven_estabilidade"]), "similarity_boost": 0.75,
                           "speed": float(t["eleven_velocidade"])},
    }
    # contexto vizinho deixa a entonação contínua entre trechos
    if anterior:
        corpo["previous_text"] = anterior[-800:]
    if seguinte:
        corpo["next_text"] = seguinte[:800]
    r = httpx.post(f"{ELEVEN}/text-to-speech/{voz}", params={"output_format": "mp3_44100_128"},
                   headers={"xi-api-key": t["eleven_chave"]}, json=corpo, timeout=180)
    if r.status_code in (401, 402, 403, 422, 429):
        raise ErroVoz(f"ElevenLabs recusou ({r.status_code}): {_detalhe(r)}")
    r.raise_for_status()
    destino.write_bytes(r.content)


def _detalhe(r: httpx.Response) -> str:
    try:
        d = r.json().get("detail")
        if isinstance(d, dict):
            return d.get("message") or d.get("status") or str(d)
        return str(d)[:300]
    except Exception:
        return r.text[:300]


# ---------------------------------------------------------------- ElevenLabs: conta e vozes
def eleven_testar(chave: str) -> dict:
    r = httpx.get(f"{ELEVEN}/user/subscription", headers={"xi-api-key": chave}, timeout=30)
    if r.status_code != 200:
        raise ErroVoz(f"Chave recusada ({r.status_code}): {_detalhe(r)}")
    s = r.json()
    return {"plano": s.get("tier"), "usado": s.get("character_count"),
            "limite": s.get("character_limit"), "renova": s.get("next_character_count_reset_unix")}


def eleven_vozes(chave: str) -> list[dict]:
    r = httpx.get(f"{ELEVEN}/voices", headers={"xi-api-key": chave}, timeout=30)
    if r.status_code != 200:
        raise ErroVoz(f"Não consegui listar as vozes ({r.status_code}): {_detalhe(r)}")
    vozes = []
    for v in r.json().get("voices", []):
        rot = v.get("labels") or {}
        desc = ", ".join(x for x in (rot.get("gender"), rot.get("accent"), rot.get("description"))
                         if x)
        vozes.append({"id": v["voice_id"], "nome": v.get("name", ""), "descricao": desc,
                      "amostra": v.get("preview_url")})
    return vozes


_cache_edge: list[dict] | None = None


def _todas_edge() -> list[dict]:
    """Lista de vozes do Edge. O serviço às vezes derruba a conexão: tenta algumas vezes e,
    se falhar, usa a última lista salva em disco."""
    global _cache_edge
    if _cache_edge is None:
        import json

        import config
        import edge_tts

        salvo = config.DADOS / "vozes_edge.json"
        for tentativa in range(4):
            try:
                _cache_edge = asyncio.run(edge_tts.list_voices())
                salvo.write_text(json.dumps(_cache_edge, ensure_ascii=False), encoding="utf-8")
                break
            except Exception:
                time.sleep(1.5 * (tentativa + 1))
        else:
            if not salvo.exists():
                raise ErroVoz("Não consegui obter a lista de vozes do Edge. Tente de novo.")
            _cache_edge = json.loads(salvo.read_text(encoding="utf-8"))
    return _cache_edge


def edge_vozes(prefixo: str = "pt-") -> list[dict]:
    """Vozes do Edge de um idioma (prefixo do Locale, como "pt-BR" ou "en-")."""
    return [{"id": v["ShortName"], "nome": v["ShortName"].split("-", 2)[-1],
             "descricao": f'{v.get("Gender", "")}, {v["Locale"]}'}
            for v in _todas_edge() if v["Locale"].startswith(prefixo)]


# ---------------------------------------------------------------- fala → texto
_modelos: dict[str, object] = {}
_lock_modelo = threading.Lock()


def _whisper(nome: str):
    with _lock_modelo:
        if nome not in _modelos:
            from faster_whisper import WhisperModel

            _modelos[nome] = WhisperModel(nome, device="cpu", compute_type="int8")
        return _modelos[nome]


def precarregar_whisper(cfg: dict) -> None:
    if cfg["stt"]["provedor"] == "local":
        threading.Thread(target=lambda: _whisper(cfg["stt"]["whisper_modelo"]), daemon=True).start()


def _decodificar(dados: bytes):
    import av
    import numpy as np

    reamostrar = av.AudioResampler(format="flt", layout="mono", rate=16000)
    partes = []
    with av.open(io.BytesIO(dados)) as c:
        for quadro in c.decode(audio=0):
            partes += [f.to_ndarray().flatten() for f in reamostrar.resample(quadro)]
    partes += [f.to_ndarray().flatten() for f in reamostrar.resample(None)]
    return np.concatenate(partes) if partes else np.zeros(0, dtype="float32")


def transcrever(dados: bytes, cfg: dict, dica: str = "") -> str:
    s = cfg["stt"]
    if s["provedor"] == "elevenlabs":
        chave = cfg["tts"]["eleven_chave"]
        if not chave:
            raise ErroVoz("Configure a chave da ElevenLabs para usar o Scribe.")
        r = httpx.post(f"{ELEVEN}/speech-to-text", headers={"xi-api-key": chave},
                       data={"model_id": s["eleven_modelo"], "language_code": s.get("idioma") or "pt"},
                       files={"file": ("fala.webm", dados, "audio/webm")}, timeout=120)
        if r.status_code != 200:
            raise ErroVoz(f"ElevenLabs Scribe recusou ({r.status_code}): {_detalhe(r)}")
        return (r.json().get("text") or "").strip()
    audio = _decodificar(dados)
    if len(audio) < 16000 * 0.4:
        return ""
    modelo = _whisper(s["whisper_modelo"])
    # o título e os termos do glossário ajudam o Whisper a acertar palavras técnicas
    segs, _ = modelo.transcribe(audio, language=s.get("idioma") or "pt", vad_filter=True, beam_size=5,
                                initial_prompt=dica[:800] or None)
    return " ".join(x.text.strip() for x in segs).strip()
