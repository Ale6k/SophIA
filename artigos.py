"""Biblioteca de artigos: importação, preparo do roteiro de áudio pelo Claude e registro da sessão."""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path

import config
import llm

PAGINAS_POR_LOTE = 4
CARACTERES_POR_LOTE = 10000
_locks: dict[str, threading.Lock] = {}
_preparando: set[str] = set()


def _lock(aid: str) -> threading.Lock:
    return _locks.setdefault(aid, threading.Lock())


def agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^\w\s-]", "", s).strip().lower()
    return re.sub(r"[\s_-]+", "-", s)[:40] or "artigo"


def pasta(aid: str) -> Path:
    p = (config.ARTIGOS / aid).resolve()
    if p.parent != config.ARTIGOS.resolve():
        raise ValueError("id inválido")
    return p


def ler_json(p: Path, padrao):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else padrao


def gravar_json(p: Path, dados) -> None:
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


# ---------------------------------------------------------------- acesso
def meta(aid: str) -> dict:
    return ler_json(pasta(aid) / "meta.json", {})


def salvar_meta(aid: str, **mudancas) -> dict:
    with _lock(aid):
        m = meta(aid)
        m.update(mudancas)
        gravar_json(pasta(aid) / "meta.json", m)
        return m


def roteiro(aid: str) -> dict:
    return ler_json(pasta(aid) / "roteiro.json",
                    {"titulo": "", "autores": "", "glossario": [], "segmentos": []})


def sessao(aid: str) -> dict:
    return ler_json(pasta(aid) / "sessao.json", {"eventos": []})


def registrar_evento(aid: str, evento: dict) -> dict:
    with _lock(aid):
        s = sessao(aid)
        evento = {"n": len(s["eventos"]) + 1, "hora": agora(), **evento}
        s["eventos"].append(evento)
        gravar_json(pasta(aid) / "sessao.json", s)
        return evento


def listar() -> list[dict]:
    if not config.ARTIGOS.exists():
        return []
    itens = []
    for p in config.ARTIGOS.iterdir():
        m = ler_json(p / "meta.json", None)
        if m:
            m["n_segmentos"] = len(roteiro(m["id"])["segmentos"])
            itens.append(m)
    return sorted(itens, key=lambda m: m.get("criado", ""), reverse=True)


def remover(aid: str) -> None:
    shutil.rmtree(pasta(aid), ignore_errors=True)


# ---------------------------------------------------------------- importação
def importar_arquivo(nome: str, conteudo: bytes, modo: str) -> dict:
    ext = Path(nome).suffix.lower()
    if ext not in (".pdf", ".txt", ".md"):
        raise ValueError("Use PDF, TXT ou MD.")
    aid = f"{datetime.now():%Y%m%d-%H%M%S}-{slug(Path(nome).stem)}"
    d = pasta(aid)
    d.mkdir(parents=True)
    if ext == ".pdf":
        (d / "original.pdf").write_bytes(conteudo)
        tipo = "pdf"
    else:
        (d / "original.txt").write_text(conteudo.decode("utf-8", errors="replace"), encoding="utf-8")
        tipo = "texto"
    return _criar(aid, Path(nome).stem, nome, tipo, modo)


def importar_url(url: str, modo: str) -> dict:
    import re
    import urllib.request

    import trafilatura

    url = url.strip()
    # arXiv: a página /abs/ só tem o resumo; o artigo inteiro está no PDF
    url = re.sub(r"arxiv\.org/abs/", "arxiv.org/pdf/", url)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (SophIA)"})
        with urllib.request.urlopen(req, timeout=60) as r:
            tipo_conteudo = r.headers.get("Content-Type", "")
            dados = r.read()
    except Exception as e:
        raise ValueError(f"Não consegui baixar o link ({e}).") from e
    if dados[:5] == b"%PDF-" or "application/pdf" in tipo_conteudo:
        nome = url.rstrip("/").rsplit("/", 1)[-1].split("?")[0] or "artigo"
        m = importar_arquivo(nome if nome.lower().endswith(".pdf") else nome + ".pdf", dados, modo)
        m["fonte"] = url
        gravar_json(pasta(m["id"]) / "meta.json", m)
        return m
    html = dados.decode("utf-8", errors="replace") or trafilatura.fetch_url(url)
    if not html:
        raise ValueError("Não consegui baixar a página.")
    texto = trafilatura.extract(html, include_comments=False, favor_precision=True) or ""
    if len(texto) < 300:
        raise ValueError("Encontrei pouco texto nessa página.")
    info = trafilatura.extract_metadata(html)
    titulo = info.title if info and info.title else url
    aid = f"{datetime.now():%Y%m%d-%H%M%S}-{slug(titulo)}"
    d = pasta(aid)
    d.mkdir(parents=True)
    (d / "original.txt").write_text(texto, encoding="utf-8")
    return _criar(aid, titulo, url, "texto", modo)


def _criar(aid: str, titulo: str, fonte: str, tipo: str, modo: str) -> dict:
    m = {"id": aid, "titulo": titulo, "fonte": fonte, "tipo": tipo, "modo": modo,
         "criado": agora(), "estado": "novo", "progresso": "", "erro": "", "posicao": 0,
         "notas": None}
    gravar_json(pasta(aid) / "meta.json", m)
    preparar_em_segundo_plano(aid)
    return m


# ---------------------------------------------------------------- preparo (roteiro)
def _lotes(aid: str) -> list[dict]:
    d = pasta(aid)
    if (d / "original.pdf").exists():
        from pypdf import PdfReader

        n = len(PdfReader(str(d / "original.pdf")).pages)
        return [{"tipo": "pdf", "de": a, "ate": min(a + PAGINAS_POR_LOTE - 1, n), "total": n}
                for a in range(1, n + 1, PAGINAS_POR_LOTE)]
    texto = (d / "original.txt").read_text(encoding="utf-8")
    partes, atual = [], ""
    for par in re.split(r"\n\s*\n", texto):
        if atual and len(atual) + len(par) > CARACTERES_POR_LOTE:
            partes.append(atual)
            atual = ""
        atual += par + "\n\n"
    if atual.strip():
        partes.append(atual)
    return [{"tipo": "texto", "texto": t, "i": i + 1, "total": len(partes)}
            for i, t in enumerate(partes)]


def _prompt_lote(lote: dict, primeiro: bool, anterior: dict, modo: str, como_pdf: str = "ferramenta",
                 pasta_art: Path | None = None) -> str:
    if lote["tipo"] == "pdf" and como_pdf == "ferramenta":
        fonte = (f'O arquivo original.pdf tem {lote["total"]} páginas. Use a ferramenta Read com '
                 f'pages="{lote["de"]}-{lote["ate"]}" e adapte SOMENTE essas páginas.')
    elif lote["tipo"] == "pdf" and como_pdf == "anexo":
        fonte = (f'Em anexo estão as páginas {lote["de"]} a {lote["ate"]} de um artigo com '
                 f'{lote["total"]} páginas. Adapte SOMENTE essas páginas.')
    elif lote["tipo"] == "pdf":
        texto = llm.texto_pdf(pasta_art / "original.pdf", lote["de"], lote["ate"])
        fonte = (f'Texto extraído das páginas {lote["de"]} a {lote["ate"]} de um artigo com '
                 f'{lote["total"]} páginas (pode ter quebras de linha e hifenização estranhas). '
                 f'Você não vê as figuras: quando o texto falar de uma, explique-a a partir da '
                 f'legenda e do que o texto diz sobre ela.\n"""\n{texto}\n"""\nAdapte somente estas páginas.')
    else:
        fonte = (f'Parte {lote["i"]} de {lote["total"]} do texto do artigo:\n"""\n'
                 f'{lote["texto"]}\n"""\nAdapte somente esta parte.')
    if primeiro:
        contexto = "Esta é a primeira parte do artigo."
    else:
        ultimas = " ".join(s["texto"] for s in anterior["segmentos"][-2:])
        contexto = (f'Você já adaptou as partes anteriores. Última seção: '
                    f'"{anterior.get("ultima_secao", "")}". Últimas falas: "{ultimas[-700:]}"')
    cab = llm.CABECALHO_PRIMEIRA if primeiro else ""
    return (f"{fonte}\n\n{contexto}\n\nModo: {llm.MODOS.get(modo, llm.MODOS['palestra'])}\n\n"
            f"{llm.REGRAS_PREPARO}\n\n{llm.FORMATO_PREPARO.format(cabecalho=cab)}")


ROTULOS = re.compile(r"^\**(TITULO|TÍTULO|AUTORES|GLOSSARIO|GLOSSÁRIO|SECAO|SEÇÃO|FALA|FIGURA)\**\s*:\s*(.*)$",
                     re.I)


def _limpar(s: str) -> str:
    s = re.sub(r"[*_`#]+", "", s)
    return re.sub(r"\s+", " ", s).strip()


def interpretar(saida: str) -> dict:
    r = {"titulo": "", "autores": "", "glossario": [], "itens": [], "fim": False}
    atual = None
    for linha in saida.splitlines():
        s = linha.strip()
        if not s:
            atual = None
            continue
        if "FIM_DO_CONTEUDO" in s.upper():
            r["fim"] = True
            continue
        m = ROTULOS.match(s)
        if not m:
            if atual is not None:
                atual["texto"] = _limpar(atual["texto"] + " " + s)
            continue
        rot = unicodedata.normalize("NFKD", m.group(1).upper()).encode("ascii", "ignore").decode()
        val = _limpar(m.group(2))
        atual = None
        if rot == "TITULO":
            r["titulo"] = val
        elif rot == "AUTORES":
            r["autores"] = val
        elif rot == "GLOSSARIO":
            termo, _, expl = val.partition("|")
            if termo.strip():
                r["glossario"].append({"termo": termo.strip(), "explicacao": expl.strip()})
        elif val:
            atual = {"tipo": {"SECAO": "secao", "FALA": "fala", "FIGURA": "figura"}[rot],
                     "texto": val}
            r["itens"].append(atual)
    return r


def _intro(rt: dict) -> str:
    partes = [f"Vamos ouvir o artigo: {rt['titulo']}."]
    if rt["autores"]:
        partes.append(f"De {rt['autores']}.")
    if rt["glossario"]:
        termos = ", ".join(g["termo"] for g in rt["glossario"])
        partes.append(f"Alguns conceitos que vão aparecer: {termos}. "
                      "Se algum não estiver claro, é só me interromper e perguntar.")
    return " ".join(partes)


def preparar(aid: str) -> None:
    cfg = config.carregar()
    d = pasta(aid)
    m = meta(aid)
    modo = m.get("modo") or cfg["llm"]["modo_leitura"]
    lotes = _lotes(aid)
    rt = {"titulo": m["titulo"], "autores": "", "glossario": [], "segmentos": [],
          "ultima_secao": "", "completo": False}
    salvar_meta(aid, estado="preparando", erro="", progresso=f"0/{len(lotes)}")
    try:
        for i, lote in enumerate(lotes):
            como = llm.modo_pdf(cfg, "preparo")
            prompt = _prompt_lote(lote, i == 0, rt, modo, como, d)
            pdf = None
            if lote["tipo"] == "pdf" and como == "ferramenta":
                pdf = b""                      # sinaliza: liberar a leitura do arquivo
            elif lote["tipo"] == "pdf" and como == "anexo":
                pdf = llm.paginas_pdf(d / "original.pdf", lote["de"], lote["ate"])
            saida = llm.gerar("preparo", prompt, llm.SISTEMA_PREPARO, cfg=cfg, cwd=d, pdf=pdf,
                              timeout=900, max_tokens=32000)
            (d / f"preparo_{i + 1:02d}.txt").write_text(saida, encoding="utf-8")
            p = interpretar(saida)
            if i == 0:
                rt["titulo"] = p["titulo"] or rt["titulo"]
                if p["titulo"]:
                    salvar_meta(aid, titulo=p["titulo"])
                rt["autores"] = p["autores"]
                rt["glossario"] = p["glossario"]
                rt["segmentos"].append({"tipo": "intro", "secao": "", "texto": _intro(rt)})
            for it in p["itens"]:
                if it["tipo"] == "secao":
                    rt["ultima_secao"] = it["texto"]
                rt["segmentos"].append({**it, "secao": rt["ultima_secao"]})
            for j, s in enumerate(rt["segmentos"]):
                s["id"] = j
            gravar_json(d / "roteiro.json", rt)
            # já dá para começar a ouvir depois do primeiro lote
            salvar_meta(aid, titulo=rt["titulo"], estado="parcial",
                        progresso=f"{i + 1}/{len(lotes)}")
            if p["fim"]:
                break
        rt["completo"] = True
        gravar_json(d / "roteiro.json", rt)
        salvar_meta(aid, estado="pronto", progresso="")
    except Exception as e:
        salvar_meta(aid, estado="erro", erro=str(e))
    finally:
        _preparando.discard(aid)


def preparando_algum() -> bool:
    return bool(_preparando)


def preparar_em_segundo_plano(aid: str) -> bool:
    if aid in _preparando:
        return False
    _preparando.add(aid)
    threading.Thread(target=preparar, args=(aid,), daemon=True).start()
    return True


def retomar_preparos_interrompidos() -> None:
    for m in listar():
        if m.get("estado") in ("novo", "preparando", "parcial"):
            preparar_em_segundo_plano(m["id"])


def aguardar(aid: str, segundos: float = 0.5) -> None:
    time.sleep(segundos)
