"""SophIA: servidor local. Rode  python app.py  e o navegador abre em http://127.0.0.1:8740"""
from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

import artigos  # noqa: E402
import config  # noqa: E402
import llm  # noqa: E402
import grafo
import notas  # noqa: E402
import voz  # noqa: E402

PORTA = int(os.environ.get("PORT") or 8740)
app = FastAPI(title="SophIA")
_locks_audio: dict[str, threading.Lock] = {}


def _erro(e: Exception, status: int = 400):
    raise HTTPException(status, str(e))


# ---------------------------------------------------------------- configurações
@app.get("/api/ping")
def ping():
    return {"app": "SophIA"}


@app.post("/api/encerrar")
def encerrar():
    """Fecha o servidor (botão "Fechar SophIA"). Responde antes de sair."""
    threading.Timer(0.5, _sair).start()
    return {"ok": True}


def _sair(motivo: str = "botão Fechar") -> None:
    print(f"SophIA encerrando ({motivo}).")
    llm.encerrar_filhos()
    os._exit(0)


# Presença das abas: se todas as abas da SophIA forem fechadas, o servidor se encerra sozinho
# (depois de uma folga, para um recarregar de página não derrubar nada), a não ser que esteja
# preparando um artigo ou gerando notas.
_abas: dict[str, float] = {}
_abas_lock = threading.Lock()
_ultima_aba = 0.0
FOLGA_FECHADA = int(os.environ.get("SOPHIA_FOLGA", 45))   # segundos sem nenhuma aba aberta
SEM_SINAL = 300             # aba que não dá sinal há 5 min conta como fechada


@app.post("/api/presenca")
def presenca(dados: dict = Body(...)):
    global _ultima_aba
    aba = str(dados.get("aba") or "")[:40]
    with _abas_lock:
        if dados.get("fechada"):
            _abas.pop(aba, None)
        elif aba:
            _abas[aba] = time.time()
        _ultima_aba = time.time()
    return {"ok": True}


def _vigia() -> None:
    while True:
        time.sleep(10)
        agora = time.time()
        with _abas_lock:
            for a, t in list(_abas.items()):
                if agora - t > SEM_SINAL:
                    _abas.pop(a)
            vazio = not _abas and _ultima_aba and agora - _ultima_aba > FOLGA_FECHADA
        if vazio and not artigos.preparando_algum() and not llm.ocupado():
            _sair("todas as abas foram fechadas")


@app.get("/api/config")
def ler_config():
    return config.publico(config.carregar())


@app.post("/api/config")
def gravar_config(novo: dict = Body(...)):
    tts = novo.get("tts", {})
    if "eleven_chave" in tts and not tts["eleven_chave"]:
        tts.pop("eleven_chave")      # vazio = manter a chave já salva
    for k in ("eleven_chave_definida", "eleven_chave_final"):
        tts.pop(k, None)
    ia = novo.get("llm", {})
    for nome in ("anthropic_chave", "gemini_chave", "openai_chave"):
        ia.pop(nome + "_final", None)
        if nome in ia and not ia[nome]:
            ia.pop(nome)             # vazio = manter a chave já salva
    novo["configurado"] = True
    cfg = config.salvar(novo)
    voz.precarregar_whisper(cfg)
    return config.publico(cfg)


@app.post("/api/config/apagar-chave")
def apagar_chave():
    cfg = config.carregar()
    cfg["tts"]["eleven_chave"] = ""
    cfg["tts"]["provedor"] = "edge"
    if cfg["stt"]["provedor"] == "elevenlabs":
        cfg["stt"]["provedor"] = "local"
    return config.publico(config.salvar(cfg))


@app.post("/api/config/apagar-chave-ia")
def apagar_chave_ia(dados: dict = Body(...)):
    nome = {"anthropic": "anthropic_chave", "gemini": "gemini_chave", "openai": "openai_chave"}.get(dados.get("provedor"))
    if not nome:
        _erro(ValueError("Provedor inválido"))
    cfg = config.carregar()
    cfg["llm"][nome] = ""
    return config.publico(config.salvar(cfg))


@app.get("/api/ia/provedores")
def ia_provedores():
    cfg = config.carregar()
    return {k: {**v, "estado": llm.disponivel(k, cfg)} for k, v in llm.PROVEDORES.items()}


@app.get("/api/ia/modelos")
def ia_modelos(provedor: str):
    try:
        return llm.listar_modelos(provedor, config.carregar())
    except Exception as e:
        _erro(e, 502)


@app.post("/api/ia/testar")
def ia_testar(dados: dict = Body(...)):
    """Testa uma combinação provedor/modelo/esforço com um pedido mínimo."""
    cfg = config.carregar()
    cfg["llm"]["tarefas"]["teste"] = {"provedor": dados.get("provedor", "claude"),
                                     "modelo": dados.get("modelo", ""),
                                     "esforco": dados.get("esforco", "")}
    inicio = time.time()
    try:
        r = llm.gerar("teste", "Diga, em uma frase curta em português, que modelo você é.",
                      "Responda em uma frase curta.", cfg=cfg, cwd=config.DADOS, timeout=180)
    except Exception as e:
        _erro(e, 502)
    return {"resposta": r[:300], "segundos": round(time.time() - inicio, 1)}


@app.post("/api/elevenlabs/testar")
def eleven_testar(dados: dict = Body(default={})):
    chave = dados.get("chave") or config.carregar()["tts"]["eleven_chave"]
    if not chave:
        _erro(ValueError("Informe a chave."))
    try:
        return voz.eleven_testar(chave)
    except Exception as e:
        _erro(e)


@app.get("/api/elevenlabs/vozes")
def eleven_vozes():
    chave = config.carregar()["tts"]["eleven_chave"]
    if not chave:
        return []
    try:
        return voz.eleven_vozes(chave)
    except Exception as e:
        _erro(e)


@app.get("/api/edge/vozes")
def edge_vozes():
    try:
        return voz.edge_vozes()
    except Exception as e:
        _erro(e, 502)


@app.post("/api/voz/amostra")
def amostra(dados: dict = Body(default={})):
    cfg = config.carregar()
    papel = dados.get("papel", "leitor")
    texto = ("Olá. Vamos estudar este artigo juntos, com calma. Quando quiser, é só me "
             "interromper e perguntar.")
    destino = config.DADOS / "amostras" / f"{voz.chave_cache(texto, cfg, papel)}.mp3"
    if not destino.exists():
        try:
            voz.falar(texto, destino, cfg, papel)
        except Exception as e:
            _erro(e)
    return FileResponse(destino, media_type="audio/mpeg")


# ---------------------------------------------------------------- biblioteca
@app.get("/api/artigos")
def listar():
    return artigos.listar()


@app.post("/api/artigos")
def importar(arquivo: UploadFile | None = File(None), url: str = Form(""), modo: str = Form("")):
    modo = modo or config.carregar()["llm"]["modo_leitura"]
    try:
        if arquivo is not None and arquivo.filename:
            return artigos.importar_arquivo(arquivo.filename, arquivo.file.read(), modo)
        if url.strip():
            return artigos.importar_url(url.strip(), modo)
    except Exception as e:
        _erro(e)
    _erro(ValueError("Envie um arquivo ou uma URL."))


@app.get("/api/artigos/{aid}")
def abrir(aid: str):
    m = artigos.meta(aid)
    if not m:
        _erro(ValueError("Artigo não encontrado"), 404)
    return {"meta": m, "roteiro": artigos.roteiro(aid), "sessao": artigos.sessao(aid)}


@app.delete("/api/artigos/{aid}")
def remover(aid: str):
    artigos.remover(aid)
    return {"ok": True}


@app.post("/api/artigos/{aid}/preparar")
def repreparar(aid: str, dados: dict = Body(default={})):
    if dados.get("modo"):
        artigos.salvar_meta(aid, modo=dados["modo"])
    return {"iniciado": artigos.preparar_em_segundo_plano(aid)}


@app.post("/api/artigos/{aid}/posicao")
def posicao(aid: str, dados: dict = Body(...)):
    artigos.salvar_meta(aid, posicao=int(dados.get("seg", 0)))
    return {"ok": True}


def _texto_falado(seg: dict) -> str:
    return f"{seg['texto']}." if seg["tipo"] == "secao" else seg["texto"]


@app.get("/api/artigos/{aid}/audio/{n}")
def audio_trecho(aid: str, n: int):
    cfg = config.carregar()
    segs = artigos.roteiro(aid)["segmentos"]
    if not 0 <= n < len(segs):
        _erro(ValueError("Trecho inexistente"), 404)
    texto = _texto_falado(segs[n])
    destino = artigos.pasta(aid) / "audio" / f"{n:04d}-{voz.chave_cache(texto, cfg, 'leitor')}.mp3"
    with _locks_audio.setdefault(str(destino), threading.Lock()):
        if not destino.exists():
            ant = segs[n - 1]["texto"] if n > 0 else ""
            seg = segs[n + 1]["texto"] if n + 1 < len(segs) else ""
            try:
                voz.falar(texto, destino, cfg, "leitor", ant, seg)
            except Exception as e:
                _erro(e, 502)
    return FileResponse(destino, media_type="audio/mpeg")


# ---------------------------------------------------------------- perguntas e ideias
@app.post("/api/artigos/{aid}/transcrever")
def transcrever(aid: str, audio: UploadFile = File(...)):
    cfg = config.carregar()
    rt = artigos.roteiro(aid)
    dica = rt["titulo"] + ". " + ", ".join(g["termo"] for g in rt["glossario"])
    try:
        return {"texto": voz.transcrever(audio.file.read(), cfg, dica)}
    except Exception as e:
        _erro(e, 502)


@app.post("/api/artigos/{aid}/perguntar")
def perguntar(aid: str, dados: dict = Body(...)):
    cfg = config.carregar()
    pid = str(dados.get("id") or "")
    texto = (dados.get("texto") or "").strip()
    tipo = dados.get("tipo", "pergunta")
    n = int(dados.get("seg", 0))
    if not texto:
        _erro(ValueError("Pergunta vazia"))
    rt = artigos.roteiro(aid)
    segs = rt["segmentos"]
    perto = "\n".join(s["texto"] for s in segs[max(0, n - 3):n])
    atual = segs[n]["texto"] if 0 <= n < len(segs) else ""
    glossario = "; ".join(f"{g['termo']}: {g['explicacao']}" for g in rt["glossario"])
    completo = _artigo_inteiro(segs, n)
    situacao = ("O roteiro do artigo está completo." if rt.get("completo") else
                "Atenção: o artigo ainda está sendo preparado; abaixo está só a parte já pronta.")
    prompt = f"""Perfil de aprendizagem da pessoa:
{config.perfil() or '(não informado)'}

Artigo: {rt['titulo']} ({rt.get('autores', '')})
Conceitos-chave do artigo: {glossario or '(não listados)'}
Seção atual: {segs[n].get('secao', '') if 0 <= n < len(segs) else ''}

ARTIGO INTEIRO (versão adaptada para áudio). {situacao}
Os trechos marcados [JÁ OUVIDO] vieram antes do ponto atual; [AINDA NÃO OUVIDO], depois.
<<<
{completo}
>>>

O que foi ouvido pouco antes:
{perto}

Trecho que estava tocando agora:
{atual}

Conversa até aqui nesta sessão:
{notas.historico(aid, limite=6)}

{'Pergunta' if tipo == 'pergunta' else 'Ideia em elaboração'}: {texto}

Responda em no máximo {cfg['llm']['palavras_resposta']} palavras, a menos que o pedido seja para \
aprofundar ou para um resumo geral do artigo (aí use até o triplo)."""
    try:
        resposta = llm.gerar("tutor", prompt, llm.SISTEMA_TUTOR, cfg=cfg, cwd=artigos.pasta(aid),
                             timeout=300)
    except Exception as e:
        _erro(e, 502)
    if pid and pid in CANCELADAS:
        CANCELADAS.discard(pid)
        return {"cancelada": True}
    ev = artigos.registrar_evento(aid, {"tipo": tipo, "seg": n, "texto": texto,
                                        "resposta": resposta})
    grafo.atualizar(aid)
    destino = artigos.pasta(aid) / "respostas" / f"{ev['n']:03d}.mp3"
    erro_voz = ""
    try:
        voz.falar(resposta, destino, cfg, "tutor")
    except Exception as e:
        erro_voz = str(e)
    return {"evento": ev, "audio": f"/api/artigos/{aid}/resposta/{ev['n']}" if not erro_voz else "",
            "erro_voz": erro_voz}


CANCELADAS: set[str] = set()


@app.post("/api/artigos/{aid}/cancelar")
def cancelar_pergunta(aid: str, dados: dict = Body(...)):
    """A pessoa cancelou a pergunta: a resposta que ainda está sendo gerada não é registrada."""
    if dados.get("id"):
        CANCELADAS.add(str(dados["id"]))
    return {"ok": True}


def _artigo_inteiro(segs: list[dict], n: int, limite: int = 120_000) -> str:
    """Todo o roteiro, com marcas de onde a pessoa está. Corta no meio se for enorme."""
    linhas, secao = [], None
    for i, s in enumerate(segs):
        if s["tipo"] == "intro":
            continue
        if s.get("secao") and s["secao"] != secao:
            secao = s["secao"]
            linhas.append(f"\n## {secao}")
        marca = "[TRECHO ATUAL]" if i == n else ("[JÁ OUVIDO]" if i < n else "[AINDA NÃO OUVIDO]")
        linhas.append(f"{marca} {s['texto']}")
    texto = "\n".join(linhas)
    if len(texto) > limite:
        texto = texto[:limite // 2] + "\n[...trecho omitido por tamanho...]\n" + texto[-limite // 2:]
    return texto


@app.get("/api/artigos/{aid}/resposta/{n}")
def audio_resposta(aid: str, n: int):
    p = artigos.pasta(aid) / "respostas" / f"{n:03d}.mp3"
    if not p.exists():
        _erro(ValueError("Áudio não encontrado"), 404)
    return FileResponse(p, media_type="audio/mpeg")


@app.get("/api/artigos/{aid}/grafo")
def ver_grafo(aid: str):
    return grafo.estado(aid)


@app.post("/api/artigos/{aid}/grafo/atualizar")
def atualizar_grafo(aid: str):
    grafo.atualizar(aid)
    return grafo.estado(aid)


@app.post("/api/artigos/{aid}/marcar")
def marcar(aid: str, dados: dict = Body(...)):
    return artigos.registrar_evento(aid, {"tipo": "marcador", "seg": int(dados.get("seg", 0)),
                                          "texto": dados.get("texto", "")})


# ---------------------------------------------------------------- notas
def _gerar_notas(aid: str):
    try:
        artigos.salvar_meta(aid, notas={"estado": "gerando"})
        r = notas.gerar(aid)
        artigos.salvar_meta(aid, notas={"estado": "pronto", **r})
    except Exception as e:
        artigos.salvar_meta(aid, notas={"estado": "erro", "erro": str(e)})


@app.post("/api/artigos/{aid}/notas")
def gerar_notas(aid: str):
    if (artigos.meta(aid).get("notas") or {}).get("estado") == "gerando":
        return {"iniciado": False}
    threading.Thread(target=_gerar_notas, args=(aid,), daemon=True).start()
    return {"iniciado": True}


@app.post("/api/abrir-pasta")
def abrir_pasta(dados: dict = Body(default={})):
    alvo = config.pasta_notas(config.carregar())
    alvo.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(alvo)  # noqa: S606
    return {"pasta": str(alvo)}


@app.middleware("http")
async def _sem_cache(request, call_next):
    # a interface muda com frequência: o navegador sempre confere se há versão nova
    resp = await call_next(request)
    if not request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


app.mount("/", StaticFiles(directory=config.BASE / "static", html=True), name="static")


def _e_sophia(porta: int) -> bool:
    import httpx

    try:
        return httpx.get(f"http://127.0.0.1:{porta}/api/ping", timeout=2).json().get("app") == "SophIA"
    except Exception:
        return False


def main():
    import socket

    import uvicorn

    global PORTA
    sem_navegador = "--sem-navegador" in sys.argv
    # aberta pelo atalho (pythonw, sem console): o registro vai para dados/servidor.log
    if sys.stdout is None or sys.stderr is None:
        config.DADOS.mkdir(parents=True, exist_ok=True)
        log = open(config.DADOS / "servidor.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log
    for p in range(PORTA, PORTA + 20):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                PORTA = p                   # primeira porta livre
                break
        if _e_sophia(p):                    # já está aberta: só mostra no navegador
            if not sem_navegador:
                webbrowser.open(f"http://127.0.0.1:{p}")
            print(f"SophIA já estava aberta em http://127.0.0.1:{p}")
            return
    config.ARTIGOS.mkdir(parents=True, exist_ok=True)
    artigos.retomar_preparos_interrompidos()
    voz.precarregar_whisper(config.carregar())
    if not sem_navegador:
        threading.Timer(1.2, lambda: webbrowser.open(f"http://127.0.0.1:{PORTA}")).start()
    if not sem_navegador or "--vigiar" in sys.argv:   # pelo atalho: fecha junto com as abas
        threading.Thread(target=_vigia, daemon=True).start()
    print(f"SophIA rodando em http://127.0.0.1:{PORTA}  (Ctrl+C para encerrar)")
    try:
        uvicorn.run(app, host="127.0.0.1", port=PORTA, log_level="warning")
    finally:                                 # Ctrl+C no terminal também leva os filhos junto
        llm.encerrar_filhos()


if __name__ == "__main__":
    main()
