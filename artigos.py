"""Biblioteca de artigos: importação, preparo do roteiro de áudio pelo Claude e registro da sessão."""
from __future__ import annotations

import hashlib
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
import estrutura
import idiomas
import llm

PAGINAS_POR_LOTE = 4
CARACTERES_POR_LOTE = 10000
VERSAO_PLANO = 1        # mude se a divisão em lotes mudar: o preparo salvo deixa de valer
_locks: dict[str, threading.Lock] = {}
_preparando: set[str] = set()
_threads: dict[str, threading.Thread] = {}
_parar: dict[str, str] = {}          # aid -> "pausar" ou "cancelar"


def _etiqueta(aid: str) -> str:
    return f"preparo:{aid}"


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
        if not m:          # artigo removido enquanto era preparado: não recria a pasta pela metade
            return m
        m.update(mudancas)
        gravar_json(pasta(aid) / "meta.json", m)
        return m


def roteiro(aid: str) -> dict:
    return ler_json(pasta(aid) / "roteiro.json",
                    {"titulo": "", "autores": "", "glossario": [], "segmentos": []})


def sessao(aid: str) -> dict:
    return ler_json(pasta(aid) / "sessao.json", {"eventos": []})


def registrar_uso(aid: str, tarefa: str, uso: dict | None) -> None:
    """Soma em meta.json os tokens gastos por tarefa (preparo, tutor, grafo, notas)."""
    if not uso:
        return
    with _lock(aid):
        m = meta(aid)
        if not m:
            return
        total = m.setdefault("uso", {}).setdefault(tarefa, {})
        for k, v in uso.items():
            total[k] = round(total.get(k, 0) + v, 4)
        gravar_json(pasta(aid) / "meta.json", m)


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
        if m and m.get("id") == p.name:     # ignora restos de artigos removidos
            m["n_segmentos"] = len(roteiro(m["id"])["segmentos"])
            itens.append(m)
    return sorted(itens, key=lambda m: m.get("criado", ""), reverse=True)


def remover(aid: str) -> None:
    # se ainda está sendo preparado, para a IA antes: no Windows não dá para apagar a pasta
    # enquanto um processo trabalha nela, e o preparo seguiria gastando cota à toa
    _interromper(aid, "cancelar", esperar=True)
    shutil.rmtree(pasta(aid), ignore_errors=True)


def pausar(aid: str) -> bool:
    """Para o preparo agora. O que já ficou pronto fica salvo; continuar retoma dali."""
    if aid not in _preparando:
        return False
    _interromper(aid, "pausar", esperar=False)
    return True


def _interromper(aid: str, motivo: str, esperar: bool) -> None:
    if aid not in _preparando:
        return
    _parar[aid] = motivo
    llm.interromper(_etiqueta(aid))
    t = _threads.get(aid)
    if esperar and t and t is not threading.current_thread():
        t.join(timeout=20)


# ---------------------------------------------------------------- importação
def importar_arquivo(nome: str, conteudo: bytes, modo: str, idioma: str = idiomas.PADRAO) -> dict:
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
    return _criar(aid, Path(nome).stem, nome, tipo, modo, idioma)


def importar_url(url: str, modo: str, idioma: str = idiomas.PADRAO) -> dict:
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
        m = importar_arquivo(nome if nome.lower().endswith(".pdf") else nome + ".pdf", dados, modo, idioma)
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
    return _criar(aid, titulo, url, "texto", modo, idioma)


def idioma_de(m: dict) -> str:
    """Idioma do conteúdo do artigo. Os artigos de antes do suporte a idiomas são pt-BR."""
    return idiomas.valido(m.get("idioma"))


def _criar(aid: str, titulo: str, fonte: str, tipo: str, modo: str, idioma: str) -> dict:
    h = _hash(aid)
    idioma = idiomas.valido(idioma)
    m = {"id": aid, "titulo": titulo, "fonte": fonte, "tipo": tipo, "modo": modo, "idioma": idioma,
         "criado": agora(), "estado": "novo", "progresso": "", "erro": "", "posicao": 0,
         "notas": None, "hash": h}
    gravar_json(pasta(aid) / "meta.json", m)
    _reaproveitar_preparo(aid, h, modo, idioma)
    preparar_em_segundo_plano(aid)
    return m


def _hash(aid: str) -> str:
    d = pasta(aid)
    orig = d / "original.pdf" if (d / "original.pdf").exists() else d / "original.txt"
    return hashlib.sha256(orig.read_bytes()).hexdigest() if orig.exists() else ""


def _reaproveitar_preparo(aid: str, h: str, modo: str, idioma: str) -> str | None:
    """O mesmo arquivo já foi importado e preparado (no todo ou em parte) no mesmo modo e idioma: copia
    o que já foi feito, e o preparo só chama a IA para o que faltar."""
    if not h or not config.ARTIGOS.exists():
        return None
    melhor, n_melhor = None, 0
    for outro in config.ARTIGOS.iterdir():
        if outro.name == aid:
            continue
        m = ler_json(outro / "meta.json", None)
        if not m or (m.get("modo") or "") != modo or idioma_de(m) != idioma:
            continue
        if not m.get("hash"):                 # artigo de antes desta versão: calcula agora
            m["hash"] = _hash(outro.name)
            salvar_meta(outro.name, hash=m["hash"])
        n = len(list(outro.glob("preparo_*.txt")))
        if m["hash"] == h and n > n_melhor:
            melhor, n_melhor = outro, n
    if not melhor:
        return None
    d = pasta(aid)
    for arq in [*melhor.glob("preparo_*.txt"), melhor / "preparo_plano.json",
                melhor / "conteudo.pdf"]:
        if arq.exists():
            shutil.copy2(arq, d / arq.name)
    return melhor.name


def descartar_preparo(aid: str) -> None:
    """Apaga o preparo salvo (ex.: o modo de leitura mudou): o próximo preparo começa do zero."""
    d = pasta(aid)
    for arq in [*d.glob("preparo_*.txt"), d / "preparo_plano.json"]:
        arq.unlink(missing_ok=True)


# ---------------------------------------------------------------- preparo (roteiro)
def _gravar_paginas(origem: Path, paginas: list[int], destino: Path) -> None:
    from pypdf import PdfReader, PdfWriter

    leitor, escritor = PdfReader(str(origem)), PdfWriter()
    for p in paginas:
        escritor.add_page(leitor.pages[p - 1])
    tmp = destino.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        escritor.write(f)
    tmp.replace(destino)


def _lotes(aid: str, completo: bool = False) -> list[dict]:
    """Divide o documento em lotes. `completo=True` manda todas as páginas, como as versões
    antigas faziam (para retomar um preparo começado antes desta versão)."""
    d = pasta(aid)
    if (d / "original.pdf").exists():
        from pypdf import PdfReader

        n = len(PdfReader(str(d / "original.pdf")).pages)
        paginas, como = list(range(1, n + 1)), "documento inteiro"
        if not completo:
            try:
                paginas, como = estrutura.paginas_de_conteudo(d / "original.pdf")
            except Exception:              # PDF estranho: melhor ler tudo do que falhar
                paginas, como = list(range(1, n + 1)), "documento inteiro"
        arquivo = "original.pdf"
        if len(paginas) < n:
            arquivo = "conteudo.pdf"           # só as páginas que vão para a IA
            plano = ler_json(d / "preparo_plano.json", {})
            if not (d / arquivo).exists() or plano.get("paginas") != paginas:
                _gravar_paginas(d / "original.pdf", paginas, d / arquivo)
        t = len(paginas)
        return [{"tipo": "pdf", "arquivo": arquivo, "de": a, "ate": min(a + PAGINAS_POR_LOTE - 1, t),
                 "total": t, "paginas": paginas, "paginas_original": n, "como": como}
                for a in range(1, t + 1, PAGINAS_POR_LOTE)]
    texto = (d / "original.txt").read_text(encoding="utf-8")
    if not completo:
        texto = estrutura.cortar_referencias(texto)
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
                 pasta_art: Path | None = None, idioma: str = idiomas.PADRAO) -> str:
    arquivo = lote.get("arquivo", "original.pdf")
    if lote["tipo"] == "pdf" and como_pdf == "ferramenta":
        fonte = (f'O arquivo {arquivo} tem {lote["total"]} páginas. Use a ferramenta Read com '
                 f'pages="{lote["de"]}-{lote["ate"]}" e adapte SOMENTE essas páginas.')
    elif lote["tipo"] == "pdf" and como_pdf == "anexo":
        fonte = (f'Em anexo estão as páginas {lote["de"]} a {lote["ate"]} de um artigo com '
                 f'{lote["total"]} páginas. Adapte SOMENTE essas páginas.')
    elif lote["tipo"] == "pdf":
        texto = llm.texto_pdf(pasta_art / arquivo, lote["de"], lote["ate"])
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
    cab = ""
    if primeiro:
        cab = llm.CABECALHO_PRIMEIRA + ("" if idiomas.tem_abertura_fixa(idioma) else llm.LINHA_ABERTURA)
    texto = (f"{fonte}\n\n{contexto}\n\nModo: {llm.MODOS.get(modo, llm.MODOS['palestra'])}\n\n"
             f"{llm.REGRAS_PREPARO}\n\n{llm.FORMATO_PREPARO.replace('{cabecalho}', cab)}")
    return llm.prompt(texto, idiomas.nome(idioma))


ROTULOS = re.compile(r"^\**(TITULO|TÍTULO|AUTORES|GLOSSARIO|GLOSSÁRIO|ABERTURA|SECAO|SEÇÃO|FALA|FIGURA)\**\s*:\s*(.*)$",
                     re.I)


def _limpar(s: str) -> str:
    s = re.sub(r"[*_`#]+", "", s)
    return re.sub(r"\s+", " ", s).strip()


def interpretar(saida: str) -> dict:
    r = {"titulo": "", "autores": "", "glossario": [], "abertura": "", "itens": [], "fim": False}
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
        elif rot == "ABERTURA":
            r["abertura"] = val
        elif rot == "GLOSSARIO":
            termo, _, expl = val.partition("|")
            if termo.strip():
                r["glossario"].append({"termo": termo.strip(), "explicacao": expl.strip()})
        elif val:
            atual = {"tipo": {"SECAO": "secao", "FALA": "fala", "FIGURA": "figura"}[rot],
                     "texto": val}
            r["itens"].append(atual)
    return r


def _intro(rt: dict, idioma: str = idiomas.PADRAO, abertura_ia: str = "") -> str:
    termos = ", ".join(g["termo"] for g in rt["glossario"])
    return (idiomas.abertura(idioma, rt["titulo"], rt["autores"], termos) or abertura_ia
            or " ".join(x for x in (rt["titulo"] + ".", rt["autores"]) if x.strip(". ")))


def _chave_plano(lotes: list[dict], modo: str, idioma: str = idiomas.PADRAO) -> str:
    desc = [{k: v for k, v in lote.items() if k != "texto"} |
            ({"texto": hashlib.sha256(lote["texto"].encode()).hexdigest()} if "texto" in lote else {})
            for lote in lotes]
    base = {"versao": VERSAO_PLANO, "modo": modo, "lotes": desc}
    if idioma != idiomas.PADRAO:                # pt-BR fica fora: não invalida os planos antigos
        base["idioma"] = idioma
    bruto = json.dumps(base, sort_keys=True)
    return hashlib.sha256(bruto.encode()).hexdigest()[:16]


def _plano(aid: str, modo: str, idioma: str = idiomas.PADRAO) -> list[dict]:
    """Os lotes do preparo, conferidos com o que já foi feito antes.

    Cada lote pronto fica em preparo_NN.txt. Se o plano (lotes + modo) for o mesmo da última
    vez, esses arquivos são reaproveitados e só os lotes que faltam vão para a IA: uma falha
    no lote 13 de 15, ou fechar a SophIA no meio, não obriga a pagar os 12 primeiros de novo."""
    d = pasta(aid)
    arq = d / "preparo_plano.json"
    salvo = ler_json(arq, None)
    # preparo começado antes desta versão (sem plano salvo): continua com a divisão antiga
    completo = salvo.get("completo", False) if salvo else any(d.glob("preparo_*.txt"))
    lotes = _lotes(aid, completo)
    chave = _chave_plano(lotes, modo, idioma)
    if salvo and salvo.get("chave") != chave:
        descartar_preparo(aid)
        if completo:
            lotes = _lotes(aid)
            chave = _chave_plano(lotes, modo, idioma)
            completo = False
    paginas = lotes[0].get("paginas") if lotes else None
    gravar_json(arq, {"chave": chave, "modo": modo, "completo": completo, "lotes": len(lotes),
                      "paginas": paginas})
    if lotes and lotes[0]["tipo"] == "pdf":
        salvar_meta(aid, paginas={"lidas": lotes[0]["total"],
                                  "total": lotes[0].get("paginas_original", lotes[0]["total"]),
                                  "como": lotes[0].get("como", "")})
    return lotes


def _fim_plausivel(lote: dict, i: int, n_lotes: int) -> bool:
    """A IA disse que o texto principal acabou. Antes da metade do documento isso é engano
    (já aconteceu na capa de um TCC, e o roteiro parou na página 4 de 60): segue lendo."""
    if lote["tipo"] == "pdf":
        return lote["ate"] >= lote["total"] * 0.5
    return (i + 1) >= n_lotes * 0.5


def preparar(aid: str) -> None:
    cfg = config.carregar()
    d = pasta(aid)
    m = meta(aid)
    modo = m.get("modo") or cfg["llm"]["modo_leitura"]
    idioma = idioma_de(m)
    rt = {"titulo": m["titulo"], "autores": "", "glossario": [], "segmentos": [],
          "ultima_secao": "", "completo": False}
    salvar_meta(aid, estado="preparando", erro="", progresso="")
    try:
        lotes = _plano(aid, modo, idioma)
        salvar_meta(aid, progresso=f"0/{len(lotes)}")
        for i, lote in enumerate(lotes):
            if aid in _parar:
                raise llm.Interrompido()
            pronto = d / f"preparo_{i + 1:02d}.txt"
            if pronto.exists():
                saida = pronto.read_text(encoding="utf-8")     # feito antes: não chama a IA
            else:
                como = llm.modo_pdf(cfg, "preparo")
                prompt = _prompt_lote(lote, i == 0, rt, modo, como, d, idioma)
                pdf = None
                if lote["tipo"] == "pdf" and como == "ferramenta":
                    pdf = b""                  # sinaliza: liberar a leitura do arquivo
                elif lote["tipo"] == "pdf" and como == "anexo":
                    pdf = llm.paginas_pdf(d / lote.get("arquivo", "original.pdf"),
                                          lote["de"], lote["ate"])
                uso: dict = {}
                try:
                    saida = llm.gerar("preparo", prompt,
                                      llm.prompt(llm.SISTEMA_PREPARO, idiomas.nome(idioma)), cfg=cfg, cwd=d,
                                      pdf=pdf, timeout=900, max_tokens=32000, uso=uso,
                                      etiqueta=_etiqueta(aid))
                finally:
                    registrar_uso(aid, "preparo", uso)
                tmp = pronto.with_suffix(".tmp")
                tmp.write_text(saida, encoding="utf-8")
                tmp.replace(pronto)
            p = interpretar(saida)
            if i == 0:
                rt["titulo"] = p["titulo"] or rt["titulo"]
                if p["titulo"]:
                    salvar_meta(aid, titulo=p["titulo"])
                rt["autores"] = p["autores"]
                rt["glossario"] = p["glossario"]
                rt["segmentos"].append({"tipo": "intro", "secao": "",
                                        "texto": _intro(rt, idioma, p["abertura"])})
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
            if p["fim"] and _fim_plausivel(lote, i, len(lotes)):
                break
        rt["completo"] = True
        gravar_json(d / "roteiro.json", rt)
        salvar_meta(aid, estado="pronto", progresso="")
    except Exception as e:
        motivo = _parar.get(aid)
        if motivo == "pausar":
            salvar_meta(aid, estado="pausado", erro="")
        elif motivo != "cancelar":           # cancelado: a pasta vai ser apagada
            salvar_meta(aid, estado="erro", erro=str(e))
    finally:
        _parar.pop(aid, None)
        if _threads.get(aid) is threading.current_thread():
            _threads.pop(aid, None)
        llm.liberar(_etiqueta(aid))
        _preparando.discard(aid)            # por último: libera um novo preparo deste artigo


def preparando_algum() -> bool:
    return bool(_preparando)


def preparar_em_segundo_plano(aid: str) -> bool:
    if aid in _preparando:
        return False
    _preparando.add(aid)
    _parar.pop(aid, None)
    llm.liberar(_etiqueta(aid))
    t = threading.Thread(target=preparar, args=(aid,), daemon=True)
    _threads[aid] = t
    t.start()
    return True


def retomar_preparos_interrompidos() -> None:
    for m in listar():
        if m.get("estado") in ("novo", "preparando", "parcial"):
            preparar_em_segundo_plano(m["id"])


def aguardar(aid: str, segundos: float = 0.5) -> None:
    time.sleep(segundos)
