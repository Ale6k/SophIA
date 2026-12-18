"""Grafo do que a pessoa aprendeu, montado aos poucos a partir das perguntas e respostas.

Cada pergunta (ou ideia) respondida pelo tutor vira alguns conceitos e ligações. Os conceitos
se repetem entre perguntas: o mesmo nome reforça o nó em vez de criar outro. Fica em
grafo.json, na pasta do artigo.
"""
from __future__ import annotations

import json
import re
import threading

import artigos
import config
import idiomas
import llm

SISTEMA_GRAFO = """Você extrai, de uma troca entre uma pessoa estudando um artigo e um tutor, \
os conceitos que essa pessoa passou a entender e como eles se ligam. Responda só com JSON válido, \
sem texto antes ou depois e sem cercas de código."""

_rodando: set[str] = set()
_trava = threading.Lock()


def _arquivo(aid: str):
    return artigos.pasta(aid) / "grafo.json"


def ler(aid: str) -> dict:
    g = artigos.ler_json(_arquivo(aid), None) or {}
    g.setdefault("nos", {})
    g.setdefault("arestas", [])
    g.setdefault("processados", [])
    return g


def _chave(nome: str) -> str:
    return re.sub(r"\s+", " ", nome.strip().lower())


def _pendentes(aid: str, g: dict) -> list[dict]:
    feitos = set(g["processados"])
    return [e for e in artigos.sessao(aid)["eventos"]
            if e.get("tipo") in ("pergunta", "ideia") and e.get("resposta") and e["n"] not in feitos]


def estado(aid: str) -> dict:
    g = ler(aid)
    return {"nos": g["nos"], "arestas": g["arestas"], "pendentes": len(_pendentes(aid, g)),
            "atualizando": aid in _rodando}


def _json(texto: str) -> dict:
    texto = texto.strip()
    texto = re.sub(r"^```(?:json)?|```$", "", texto, flags=re.M).strip()
    i, j = texto.find("{"), texto.rfind("}")
    return json.loads(texto[i:j + 1])


def _processar(aid: str, ev: dict, g: dict, cfg: dict) -> None:
    existentes = ", ".join(n["rotulo"] for n in g["nos"].values()) or "(nenhum ainda)"
    rt = artigos.roteiro(aid)
    prompt = f"""Artigo: {rt.get('titulo', '')}

Conceitos que já estão no grafo desta pessoa: {existentes}

{'Pergunta' if ev['tipo'] == 'pergunta' else 'Ideia'} da pessoa: {ev['texto']}
Resposta do tutor: {ev['resposta']}

Liste de 1 a 5 conceitos que esta troca ensinou ou esclareceu, e as ligações entre eles \
(e com conceitos que já existem). Se um conceito já existe na lista, use exatamente o mesmo nome. \
Nomes curtos (1 a 4 palavras), em {{idioma}}. "resumo": uma frase sobre o que a pessoa entendeu \
desse conceito nesta troca. "rel": verbo curto (ex.: "causa", "depende de", "é parte de").

Formato:
{{"conceitos": [{{"nome": "...", "resumo": "..."}}],
 "ligacoes": [{{"de": "...", "para": "...", "rel": "..."}}]}}"""
    prompt = llm.prompt(prompt, idiomas.nome(artigos.idioma_de(artigos.meta(aid))))
    uso: dict = {}
    try:
        saida = llm.gerar("grafo", prompt, SISTEMA_GRAFO, cfg=cfg, cwd=artigos.pasta(aid),
                          timeout=180, uso=uso)
    finally:
        artigos.registrar_uso(aid, "grafo", uso)
    dados = _json(saida)
    por_chave = {_chave(n["rotulo"]): k for k, n in g["nos"].items()}

    def no(nome: str) -> str:
        k = _chave(nome)
        if k not in por_chave:
            nid = f"c{len(g['nos']) + 1}"
            g["nos"][nid] = {"rotulo": nome.strip(), "eventos": [], "resumos": []}
            por_chave[k] = nid
        return por_chave[k]

    for c in dados.get("conceitos", [])[:6]:
        if not str(c.get("nome", "")).strip():
            continue
        nid = no(c["nome"])
        n = g["nos"][nid]
        if ev["n"] not in n["eventos"]:
            n["eventos"].append(ev["n"])
        if c.get("resumo"):
            n["resumos"].append({"n": ev["n"], "texto": c["resumo"]})
    for l in dados.get("ligacoes", [])[:8]:
        if not (str(l.get("de", "")).strip() and str(l.get("para", "")).strip()):
            continue
        a, b = no(l["de"]), no(l["para"])
        if a == b:
            continue
        if not any({x["a"], x["b"]} == {a, b} for x in g["arestas"]):
            g["arestas"].append({"a": a, "b": b, "rel": str(l.get("rel", ""))[:40], "n": ev["n"]})
    g["processados"].append(ev["n"])


def atualizar(aid: str) -> None:
    """Processa, em segundo plano, as trocas que ainda não entraram no grafo."""
    with _trava:
        if aid in _rodando:
            return
        _rodando.add(aid)

    def tarefa():
        try:
            cfg = config.carregar()
            while True:
                g = ler(aid)
                pend = _pendentes(aid, g)
                if not pend:
                    break
                try:
                    _processar(aid, pend[0], g, cfg)
                except Exception as e:      # uma troca que falhar não trava as outras
                    g["processados"].append(pend[0]["n"])
                    g.setdefault("erros", []).append({"n": pend[0]["n"], "erro": str(e)[:300]})
                artigos.gravar_json(_arquivo(aid), g)
        finally:
            _rodando.discard(aid)

    threading.Thread(target=tarefa, daemon=True).start()


def texto(aid: str) -> str:
    """O grafo em texto, para as notas finais."""
    g = ler(aid)
    if not g["nos"]:
        return ""
    nomes = {k: n["rotulo"] for k, n in g["nos"].items()}
    linhas = [f"- {n['rotulo']}: " + " ".join(r["texto"] for r in n["resumos"][-2:])
              for n in g["nos"].values()]
    linhas += [f"- {nomes[a['a']]} --{a['rel']}--> {nomes[a['b']]}" for a in g["arestas"]]
    return "\n".join(linhas)
