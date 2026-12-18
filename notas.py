"""Camada de conhecimento: resumo do artigo + notas de conceitos ligadas (grafo do Obsidian)."""
from __future__ import annotations

import re
from datetime import datetime

import artigos
import config
import grafo
import idiomas
import llm


def nome_nota(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|#^\[\]]', "", s).strip()
    return s[:100] or "Sem título"


def historico(aid: str, com_trecho: bool = False, limite: int | None = None) -> str:
    segs = artigos.roteiro(aid)["segmentos"]
    evs = artigos.sessao(aid)["eventos"]
    evs = evs[-limite:] if limite else evs
    blocos = []
    for e in evs:
        trecho = segs[e["seg"]]["texto"][:400] if 0 <= e["seg"] < len(segs) else ""
        if e["tipo"] == "marcador":
            b = f"[MARCOU UM TRECHO como importante]{(' Nota: ' + e['texto']) if e.get('texto') else ''}"
        else:
            rot = "PERGUNTA" if e["tipo"] == "pergunta" else "IDEIA"
            b = f"{rot}: {e['texto']}\nTUTOR: {e.get('resposta', '')}"
        if com_trecho:
            b = f'(no trecho: "{trecho}")\n{b}'
        blocos.append(b)
    return "\n\n".join(blocos) or "(nenhuma)"


def gerar(aid: str) -> dict:
    cfg = config.carregar()
    rt = artigos.roteiro(aid)
    m = artigos.meta(aid)
    d = artigos.pasta(aid)
    cofre = config.pasta_notas(cfg)
    dir_conc, dir_art = cofre / "Conceitos", cofre / "Artigos"
    dir_conc.mkdir(parents=True, exist_ok=True)
    dir_art.mkdir(parents=True, exist_ok=True)
    existentes = sorted(p.stem for p in dir_conc.glob("*.md"))
    titulo = rt["titulo"] or m["titulo"]
    nome_art = nome_nota(titulo)
    texto = "\n".join(s["texto"] for s in rt["segmentos"] if s["tipo"] != "intro")

    prompt = f"""Perfil de aprendizagem da pessoa (escreva do jeito que essa pessoa aprende):
{config.perfil() or '(não informado)'}

ARTIGO: {titulo}
AUTORES: {rt.get('autores', '')}

CONTEÚDO DO ARTIGO (versão adaptada para áudio):
{texto[:150000]}

O QUE A PESSOA FEZ DURANTE A ESCUTA (perguntas, ideias e trechos marcados):
{historico(aid, com_trecho=True)}

GRAFO DO QUE A PESSOA FOI APRENDENDO (conceitos e ligações tirados das perguntas; use como base \
para os conceitos e links das notas):
{grafo.texto(aid) or '(vazio)'}

NOTAS DE CONCEITO QUE JÁ EXISTEM NO COFRE (reutilize exatamente estes nomes quando for o mesmo conceito):
{', '.join(existentes) or '(nenhuma)'}

Gere a saída EXATAMENTE neste formato:

<<<RESUMO>>>
(nota do artigo em Markdown, sem frontmatter e sem título H1, com as seções:)
## Em uma frase
## Resumo
(escrito para esta pessoa, seguindo o perfil e em linguagem neutra quanto a gênero; dê mais espaço ao que foi perguntado, marcou ou
achou difícil, e use essas perguntas como fio condutor)
## O que eu perguntei e aprendi
(cada pergunta em uma linha, seguida do aprendizado destilado em 1 a 3 frases)
## Minhas ideias
(as ideias elaboradas na escuta, refinadas, com o que falta para sustentá-las; omita se não houver)
## Trechos que marquei
(por que cada trecho marcado importa; omita se não houver)
## Mapa de conceitos
(bloco ```mermaid com `flowchart LR`, nós com ids simples A, B, C e rótulos entre aspas,
arestas com rótulo descrevendo a relação)
## Pontos para revisar
(lacunas ou confusões que as perguntas revelam)
## Teste-se
(3 a 5 perguntas abertas para tentar explicar com as próprias palavras)
## Flashcards
(5 a 10 linhas no formato  pergunta::resposta  , focadas nas dúvidas que surgiram)

Use [[Nome do Conceito]] sempre que citar um conceito que tenha nota.

<<<CONCEITO: Nome do Conceito>>>
(de 4 a 12 conceitos centrais. Para cada um: definição em 1 ou 2 frases; o que foi aprendido
sobre ele neste artigo; relações com outros conceitos usando [[links]]. Sem título H1.)

<<<FIM>>>"""
    uso: dict = {}
    try:
        idioma = idiomas.nome(artigos.idioma_de(artigos.meta(aid)))
        saida = llm.gerar("notas", prompt, llm.prompt(llm.SISTEMA_NOTAS, idioma), cfg=cfg, cwd=d,
                          timeout=900, max_tokens=32000, uso=uso)
    finally:
        artigos.registrar_uso(aid, "notas", uso)
    (d / "saida_notas.md").write_text(saida, encoding="utf-8")

    resumo, conceitos = None, []
    marcas = list(re.finditer(r"^<<<(RESUMO|FIM|CONCEITO:\s*(.+?))>>>\s*$", saida, re.M))
    for i, mk in enumerate(marcas):
        fim = marcas[i + 1].start() if i + 1 < len(marcas) else len(saida)
        corpo = saida[mk.end():fim].strip()
        if mk.group(1) == "RESUMO":
            resumo = corpo
        elif mk.group(2):
            conceitos.append((nome_nota(mk.group(2)), corpo))
    if resumo is None:
        resumo = saida

    hoje = datetime.now().strftime("%Y-%m-%d")
    fonte = str(m.get("fonte", "")).replace('"', "'")
    arq_resumo = dir_art / f"{nome_art}.md"
    arq_resumo.write_text(
        f'---\nfonte: "{fonte}"\nautores: "{rt.get("autores", "").replace(chr(34), chr(39))}"\n'
        f"data: {hoje}\ntipo: artigo\ntags: [audioartigo]\n---\n# {titulo}\n\n{resumo}\n",
        encoding="utf-8")

    cab = f"## De [[{nome_art}]] ({hoje})"
    for nome, corpo in conceitos:
        p = dir_conc / f"{nome}.md"
        secao = f"{cab}\n\n{corpo}\n"
        if p.exists():
            atual = p.read_text(encoding="utf-8")
            padrao = re.compile(rf"^## De \[\[{re.escape(nome_art)}\]\].*?(?=^## De \[\[|\Z)",
                                re.M | re.S)
            novo = (padrao.sub(lambda _: secao + "\n", atual, count=1) if padrao.search(atual)
                    else atual.rstrip() + "\n\n" + secao)
            p.write_text(novo, encoding="utf-8")
        else:
            p.write_text(f"---\ntipo: conceito\n---\n# {nome}\n\n{secao}", encoding="utf-8")

    return {"resumo": str(arq_resumo), "conceitos": [n for n, _ in conceitos],
            "pasta": str(cofre), "gerado": hoje, "markdown": resumo}
