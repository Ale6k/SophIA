"""Áudio da leitura: cada trecho em um MP3 (o player toca um por vez) e o artigo inteiro em um
MP3 só, para baixar e ouvir em qualquer lugar.

O MP3 inteiro junta os trechos já gerados (gera os que faltam com a voz configurada), põe entre
eles as mesmas pausas do player e marca cada seção como capítulo, que aplicativos de podcast e
players de celular mostram para pular de seção. Não usa IA: só a voz (Edge é grátis; a
ElevenLabs gasta caracteres, e por isso a interface mostra antes quantos faltam).
"""
from __future__ import annotations

import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

import artigos
import config
import idiomas
import voz

_locks_audio: dict[str, threading.Lock] = {}
_rodando: set[str] = set()
_cancelar: set[str] = set()
_threads: dict[str, threading.Thread] = {}
TAXA_BITS = 64000           # fala em mono: 64 kbps soa limpo e dá ~30 MB por hora


class Cancelado(Exception):
    pass


# ---------------------------------------------------------------- um trecho
def texto_falado(seg: dict) -> str:
    return f"{seg['texto']}." if seg["tipo"] == "secao" else seg["texto"]


def arquivo_trecho(aid: str, n: int, cfg: dict, segs: list[dict]) -> Path:
    texto = texto_falado(segs[n])
    return artigos.pasta(aid) / "audio" / f"{n:04d}-{voz.chave_cache(texto, cfg, 'leitor')}.mp3"


def cfg_artigo(aid: str, cfg: dict | None = None) -> dict:
    """A config com a voz do idioma do artigo (cada artigo pode estar num idioma)."""
    return idiomas.cfg_para(cfg or config.carregar(), artigos.idioma_de(artigos.meta(aid)))


def garantir_trecho(aid: str, n: int, cfg: dict, segs: list[dict], tentativas: int = 3) -> Path:
    """O MP3 do trecho n, gerando-o se ainda não existir."""
    cfg = cfg_artigo(aid, cfg)
    destino = arquivo_trecho(aid, n, cfg, segs)
    with _locks_audio.setdefault(str(destino), threading.Lock()):
        if not destino.exists():
            ant = segs[n - 1]["texto"] if n > 0 else ""
            seg = segs[n + 1]["texto"] if n + 1 < len(segs) else ""
            voz.falar(texto_falado(segs[n]), destino, cfg, "leitor", ant, seg, tentativas)
    return destino


# ---------------------------------------------------------------- artigo inteiro
def _destino(aid: str) -> Path:
    return artigos.pasta(aid) / "export" / "artigo.mp3"


def _chave(cfg: dict, segs: list[dict]) -> str:
    p = cfg["player"]
    bruto = json.dumps([voz.assinatura_tts(cfg, "leitor"), p["pausa_trechos_ms"],
                        p["pausa_secoes_ms"], [s["texto"] for s in segs]], ensure_ascii=False)
    return hashlib.sha1(bruto.encode()).hexdigest()[:12]


def estimativa(aid: str) -> dict:
    """O que falta para o MP3: quantos trechos ainda não têm voz e quantos caracteres isso dá."""
    cfg = cfg_artigo(aid)
    rt = artigos.roteiro(aid)
    segs = rt["segmentos"]
    faltam = [n for n in range(len(segs)) if not arquivo_trecho(aid, n, cfg, segs).exists()]
    return {"trechos": len(segs), "faltam": len(faltam),
            "caracteres": sum(len(texto_falado(segs[n])) for n in faltam),
            "voz": "elevenlabs" if voz.usa_eleven(cfg) else "edge",
            "completo": bool(rt.get("completo")), "pronto": atual(aid, cfg, segs)}


def atual(aid: str, cfg: dict | None = None, segs: list[dict] | None = None) -> bool:
    """Existe um MP3 e ele corresponde ao roteiro e à voz de agora (senão, é preciso gerar de novo)."""
    m = artigos.meta(aid).get("mp3") or {}
    if m.get("estado") != "pronto" or not _destino(aid).exists():
        return False
    cfg = cfg_artigo(aid, cfg)
    segs = segs if segs is not None else artigos.roteiro(aid)["segmentos"]
    return m.get("chave") == _chave(cfg, segs)


def rodando(aid: str) -> bool:
    return aid in _rodando


def iniciar(aid: str) -> bool:
    if aid in _rodando:
        return False
    _rodando.add(aid)
    _cancelar.discard(aid)
    t = threading.Thread(target=_exportar, args=(aid,), daemon=True)
    _threads[aid] = t
    t.start()
    return True


def cancelar(aid: str, esperar: bool = True) -> None:
    if aid not in _rodando:
        return
    _cancelar.add(aid)
    t = _threads.get(aid)
    if esperar and t:
        t.join(timeout=30)


def _exportar(aid: str) -> None:
    try:
        cfg = cfg_artigo(aid)
        rt = artigos.roteiro(aid)
        segs = rt["segmentos"]
        if not segs:
            raise ValueError("O roteiro ainda não tem nenhum trecho.")
        chave = _chave(cfg, segs)
        anterior = artigos.meta(aid).get("mp3") or {}
        if anterior.get("chave") == chave and _destino(aid).exists():
            artigos.salvar_meta(aid, mp3={**anterior, "estado": "pronto"})
            return
        total = len(segs)
        feitos = [0]
        trava = threading.Lock()
        artigos.salvar_meta(aid, mp3={"estado": "gerando", "feitos": 0, "total": total})

        def um(n: int) -> Path:
            if aid in _cancelar:
                raise Cancelado()
            # num artigo longo são centenas de trechos: insiste mais que o player antes de
            # desistir (o serviço do Edge chegou a derrubar 3 de cada 10 conexões)
            arq = garantir_trecho(aid, n, cfg, segs, tentativas=8)
            with trava:
                feitos[0] += 1
                if feitos[0] % 5 == 0 or feitos[0] == total:
                    artigos.salvar_meta(aid, mp3={"estado": "gerando", "feitos": feitos[0],
                                                  "total": total})
            return arq

        # dois de cada vez: o Edge recusou a conexão com 4 simultâneos (2 deixam ~2x mais rápido
        # que um por vez) e a ElevenLabs limita pedidos simultâneos conforme o plano
        paralelo = 2
        with ThreadPoolExecutor(paralelo) as ex:
            arquivos = list(ex.map(um, range(total)))
        artigos.salvar_meta(aid, mp3={"estado": "juntando", "feitos": total, "total": total})
        segundos = _juntar(aid, arquivos, segs, rt, cfg)
        artigos.salvar_meta(aid, mp3={"estado": "pronto", "chave": chave, "segundos": round(segundos),
                                      "parcial": not rt.get("completo"), "trechos": total})
    except Cancelado:
        artigos.salvar_meta(aid, mp3={})       # (não faz nada se o artigo foi removido)
    except Exception as e:
        artigos.salvar_meta(aid, mp3={"estado": "erro", "erro": str(e)[:300]})
    finally:
        _cancelar.discard(aid)
        _threads.pop(aid, None)
        _rodando.discard(aid)


def _juntar(aid: str, arquivos: list[Path], segs: list[dict], rt: dict, cfg: dict) -> float:
    """Decodifica cada trecho, põe as pausas entre eles e codifica um MP3 único com capítulos."""
    import av

    with av.open(str(arquivos[0])) as c:
        taxa = c.streams.audio[0].codec_context.sample_rate      # Edge: 24 kHz; ElevenLabs: 44,1 kHz
    destino = _destino(aid)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".part")
    saida = av.open(str(tmp), "w", format="mp3")
    saida.metadata.update({"title": rt.get("titulo") or "Artigo", "artist": rt.get("autores") or "",
                           "album": "SophIA", "genre": "Speech"})
    fluxo = saida.add_stream("libmp3lame", rate=taxa, layout="mono")
    fluxo.codec_context.bit_rate = TAXA_BITS
    formato = "s16p"
    fluxo.codec_context.format = formato
    reamostrar = av.AudioResampler(format=formato, layout="mono", rate=taxa)
    fifo = av.AudioFifo()
    escritos = [0]
    tam: list[int] = []
    # os pacotes ficam na memória (~30 MB por hora) e só vão para o arquivo no fim: o MP3 guarda
    # os capítulos no cabeçalho, que é escrito no primeiro pacote, e as posições dos capítulos
    # só se conhecem depois de decodificar todos os trechos
    pacotes: list = []

    def codificar(final: bool = False) -> None:
        if not tam:
            fluxo.codec_context.open(strict=False)
            tam.append(fluxo.codec_context.frame_size or 1152)
        while fifo.samples >= tam[0] or (final and fifo.samples):
            q = fifo.read(tam[0]) or fifo.read()
            q.pts = escritos[0]
            q.time_base = Fraction(1, taxa)
            escritos[0] += q.samples
            pacotes.extend(fluxo.encode(q))

    def escrever(quadro) -> None:
        quadro.pts = None
        fifo.write(quadro)
        codificar()

    def silencio(ms: int) -> None:
        n = int(taxa * ms / 1000)
        if n <= 0:
            return
        q = av.AudioFrame(format=formato, layout="mono", samples=n)
        for plano in q.planes:
            plano.update(bytes(plano.buffer_size))
        q.sample_rate = taxa
        escrever(q)

    capitulos: list[dict] = []
    pausa_trecho, pausa_secao = cfg["player"]["pausa_trechos_ms"], cfg["player"]["pausa_secoes_ms"]
    abertura = idiomas.capitulo_abertura(artigos.idioma_de(artigos.meta(aid)))
    for n, arq in enumerate(arquivos):
        if aid in _cancelar:
            saida.close()
            tmp.unlink(missing_ok=True)
            raise Cancelado()
        s = segs[n]
        if n > 0:
            silencio(pausa_secao if s["tipo"] == "secao" else pausa_trecho)
        if n == 0 or s["tipo"] == "secao":
            capitulos.append({"inicio": escritos[0] + fifo.samples,
                              "titulo": s["texto"] if s["tipo"] == "secao" else abertura})
        with av.open(str(arq)) as c:
            for quadro in c.decode(audio=0):
                for r in reamostrar.resample(quadro):
                    escrever(r)
        for r in reamostrar.resample(None):
            escrever(r)
        reamostrar = av.AudioResampler(format=formato, layout="mono", rate=taxa)
    codificar(final=True)
    pacotes.extend(fluxo.encode(None))
    fim = escritos[0]
    try:
        saida.set_chapters([
            {"id": i + 1, "start": c["inicio"], "end": capitulos[i + 1]["inicio"] if i + 1 < len(capitulos) else fim,
             "time_base": Fraction(1, taxa), "metadata": {"title": c["titulo"][:120]}}
            for i, c in enumerate(capitulos)])
    except Exception:
        pass                                  # sem capítulos o MP3 continua válido
    for pacote in pacotes:
        saida.mux(pacote)
    saida.close()
    tmp.replace(destino)
    return fim / taxa
