"""Acha, antes de chamar a IA, as páginas de um documento que não viram áudio.

Capa, folha de rosto, ficha catalográfica, listas de figuras e siglas, sumário, o resumo
repetido em outra língua, referências e anexos: a IA já não lia nada disso (o roteiro manda
pular), mas cada página enviada era paga. Aqui elas saem antes, e só o resto vai para a IA.

Vale para qualquer documento, com dois caminhos:
1. O PDF tem sumário embutido (marcadores): usa os títulos e as páginas de cada seção.
2. Não tem: olha só o começo do documento e só pula páginas que se apresentam claramente
   como pré-textuais (título "Lista de figuras", "Sumário", linhas com pontilhado e número de
   página...). Sem sinal claro, não pula nada.
O fim do texto (referências) segue o mesmo critério do roteiro: a partir da primeira seção de
referências, anexos ou apêndices, nada mais é lido. Em qualquer dúvida, a página fica.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

# Títulos que, ANTES do texto principal, marcam páginas que não se leem
PRE = re.compile(
    r"^(capa|folha de rosto|folha de aprovacao|termo de aprovacao|ficha catalografica|"
    r"ficha de catalogacao|dados internacionais de catalogacao.*|errata|dedicatoria|"
    r"dedication|agradecimentos?|acknowledge?ments?|epigrafe|epigraph|banca examinadora|"
    r"lista d[aeo]s? .+|list of .+|sumario|indice|table of contents|contents|"
    r"abreviaturas.*|siglas.*|simbolos.*|nomenclatur[ae].*|title page|copyright.*)$")
# O resumo fica (é conteúdo), mas só o primeiro: os outros repetem o mesmo em outra língua
RESUMO = re.compile(r"^(resumo|abstract|resumen|riassunto|zusammenfassung|resume)( .{0,40})?$")
# Títulos que, DEPOIS do texto principal, marcam o fim do que se lê (mesmo critério do roteiro)
POS = re.compile(
    r"^(referencias( bibliograficas)?|references( cited)?|bibliografia|bibliography|"
    r"works cited|literature cited|obras citadas|apendices?( .*)?|appendix( .*)?|appendices|"
    r"anexos?( .*)?|annex(es)?( .*)?|indice remissivo|index|agradecimentos?|"
    r"acknowledge?ments?|funding|financiamento|author contributions?|"
    r"contribuicoes? dos autores|credit authorship contribution statement|"
    r"conflicts? of interests?|conflitos? de interesses?|declaration of competing interests?|"
    r"competing interests?|data availability( statement)?|disponibilidade de dados|"
    r"supplementary (material|information|data)|material suplementar)$")
# Uma linha de sumário: texto, pontilhado (ou espaços) e o número da página no fim
LINHA_SUMARIO = re.compile(r"(\.{3,}|…|\s{3,}|_{3,})\s*\d{1,4}\s*$")
FRACAO_MINIMA = 0.3     # se sobrar menos que isto do documento, algo saiu errado: lê tudo


def normalizar(titulo: str) -> str:
    """'2.1 – Lista de Símbolos:' -> 'lista de simbolos'"""
    s = unicodedata.normalize("NFKD", titulo).encode("ascii", "ignore").decode().strip()
    # numeração da seção: "2.1", "3.", "IV.", "A)" (letra só com ponto ou parêntese)
    s = re.sub(r"^(\d+(\.\d+)*\.?|[IVXLC]+[.)]|[A-Za-z][.)])\s*[-–—:]?\s*", "", s).lower()
    s = re.sub(r"^(apendice|anexo|appendix|annex)\b.*", r"\1", s)
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _tipo(titulo: str) -> str:
    t = normalizar(titulo)
    if RESUMO.match(t):
        return "resumo"
    if PRE.match(t):
        return "pre"
    if POS.match(t):
        return "pos"
    return "conteudo"


# ---------------------------------------------------------------- caminho 1: sumário do PDF
def _marcadores(leitor) -> list[tuple[int, str, int]]:
    """(nível, título, página) de cada marcador do PDF, na ordem do documento."""
    saida: list[tuple[int, str, int]] = []

    def andar(itens, nivel):
        for x in itens:
            if isinstance(x, list):
                andar(x, nivel + 1)
                continue
            try:
                saida.append((nivel, str(x.title or ""), leitor.get_destination_page_number(x) + 1))
            except Exception:
                pass

    try:
        andar(leitor.outline, 0)
    except Exception:
        return []
    return saida


def _pelo_sumario(marcadores: list[tuple[int, str, int]], n: int) -> list[int] | None:
    # o nível que descreve as seções: o primeiro com pelo menos 3 marcadores
    # (muitos artigos têm um só marcador no topo, o título, com as seções dentro dele)
    for nivel in range(3):
        itens = sorted({(p, t) for nv, t, p in marcadores if nv == nivel and 1 <= p <= n})
        if len(itens) >= 3:
            break
    else:
        return None
    tipos = [_tipo(t) for _, t in itens]
    if "conteudo" not in tipos:
        return None
    primeiro = tipos.index("conteudo")
    # fim: a primeira seção de referências/anexos depois do texto principal
    fim = next((i for i in range(primeiro + 1, len(itens)) if POS.match(normalizar(itens[i][1]))),
               len(itens))

    def faixa(i: int) -> range:
        ini = itens[i][0]
        prox = itens[i + 1][0] if i + 1 < len(itens) else n + 1
        return range(ini, max(ini + 1, prox))

    manter: set[int] = {1}                     # a primeira página tem título e autores
    resumo_visto = False
    for i in range(primeiro):                   # parte pré-textual
        if tipos[i] == "resumo" and not resumo_visto:
            manter.update(faixa(i))
            resumo_visto = True
    if itens[0][0] > 1 and primeiro == 0:      # o sumário começa já no texto: nada antes sai
        manter.update(range(1, itens[0][0]))
    for i in range(primeiro, fim):
        manter.update(faixa(i))
    if fim < len(itens):
        # a conclusão pode terminar na mesma página em que as referências começam
        manter.add(itens[fim][0])
    return sorted(p for p in manter if 1 <= p <= n)


# ---------------------------------------------------------------- caminho 2: sem sumário
def _linhas(texto: str) -> list[str]:
    return [s.strip() for s in texto.splitlines() if s.strip()]


def _tipo_pagina(texto: str) -> str:
    linhas = _linhas(texto)
    for s in linhas[:4]:                       # o título fica nas primeiras linhas
        if len(s) > 60:
            continue
        t = _tipo(s)
        if t in ("pre", "resumo"):
            return t
    if sum(bool(LINHA_SUMARIO.search(s)) for s in linhas) >= 5:
        return "pre"                           # continuação de sumário ou de lista
    return "conteudo"


def _pelo_texto(textos: list[str]) -> list[int]:
    n = len(textos)
    todas = list(range(1, n + 1))
    if n < 8:                                  # artigo curto: não tem parte pré-textual
        return todas
    janela = min(30, int(n * 0.4))
    tipos = [_tipo_pagina(t) for t in textos[:janela]]
    pre = [i for i, t in enumerate(tipos) if t == "pre" and i > 0]
    if not pre:
        return todas                           # nenhum sinal claro: lê tudo
    ultima_pre = pre[-1]
    pular: set[int] = set()
    resumo_visto = False
    for i in range(1, ultima_pre + 1):
        t = tipos[i]
        if t == "pre":
            pular.add(i)
        elif t == "resumo":
            if resumo_visto:
                pular.add(i)
            resumo_visto = True
        elif len(textos[i].strip()) < 700:
            pular.add(i)                       # folha de rosto, dedicatória, epígrafe...
    return [p for p in todas if p - 1 not in pular]


# ---------------------------------------------------------------- interface
def paginas_de_conteudo(caminho: Path) -> tuple[list[int], str]:
    """As páginas (a partir de 1) que vão para a IA e como isso foi decidido."""
    from pypdf import PdfReader

    leitor = PdfReader(str(caminho))
    n = len(leitor.pages)
    paginas, como = None, ""
    marcadores = _marcadores(leitor)
    if marcadores:
        paginas, como = _pelo_sumario(marcadores, n), "sumário do PDF"
    if paginas is None:
        textos = []
        for pg in leitor.pages:
            try:
                textos.append(pg.extract_text() or "")
            except Exception:
                textos.append("")
        paginas, como = _pelo_texto(textos), "títulos das páginas"
    if len(paginas) < max(1, FRACAO_MINIMA * n):
        return list(range(1, n + 1)), "documento inteiro (a separação parecia errada)"
    if len(paginas) == n:
        return paginas, "documento inteiro"
    return paginas, como


# Linha sozinha que abre a lista de referências num texto (TXT, MD, página da web)
TITULO_REFERENCIAS = re.compile(
    r"^\s*#*\s*\**\s*(\d+(\.\d+)*\.?\s+)?(refer[eê]ncias( bibliogr[aá]ficas)?|references|"
    r"bibliografia|bibliography|works cited|literature cited|obras citadas)\s*:?\**\s*$",
    re.I | re.M)


def cortar_referencias(texto: str) -> str:
    """Tira a lista de referências do fim de um texto. Só corta na segunda metade, para não
    confundir com uma menção no começo; sem um título claro, devolve o texto inteiro."""
    for m in TITULO_REFERENCIAS.finditer(texto):
        if m.start() > len(texto) * 0.5:
            return texto[:m.start()].rstrip() + "\n"
    return texto
