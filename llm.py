"""Camada de IA: a SophIA pode usar Claude, ChatGPT (Codex), Gemini ou uma API compatível com
a da OpenAI (a própria OpenAI ou um modelo local no LM Studio / Ollama).

Como cada um fica dentro dos termos de uso:
- anthropic: API oficial da Anthropic com chave própria (console.anthropic.com). É o caminho
  recomendado para quem distribui ou usa a SophIA a partir do código público.
- claude: executa o Claude Code oficial (`claude -p`), sem modificação, com o login da própria
  pessoa, para uso pessoal. Não lê nem repassa tokens e não usa --bare.
- codex: executa o Codex CLI oficial da OpenAI (`codex exec`), com o login "Sign in with
  ChatGPT" feito pela própria pessoa. A OpenAI documenta esse modo para scripts.
- gemini: usa a API do Gemini com chave do Google AI Studio. NÃO usa o login do Gemini CLI ou
  da assinatura Google AI, que o Google proíbe em ferramentas de terceiros.
- openai: API com chave própria, ou servidor local (LM Studio, Ollama), sem custo de nuvem.
Em todos: no máximo 2 chamadas ao mesmo tempo, sem rodízio de contas.
"""
from __future__ import annotations

import base64
import io
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import httpx

_semaforo = threading.Semaphore(2)

PROVEDORES = {
    "anthropic": {"nome": "Claude (chave API)", "pdf": "anexo",
                  "esforcos": ["low", "medium", "high", "xhigh", "max"],
                  "modelos": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]},
    "claude": {"nome": "Claude Code (assinatura)", "pdf": "ferramenta",
               "esforcos": ["low", "medium", "high", "xhigh", "max"],
               "modelos": ["sonnet", "opus", "haiku"]},
    "codex": {"nome": "ChatGPT (Codex)", "pdf": "texto",
              "esforcos": ["minimal", "low", "medium", "high"], "modelos": []},
    "gemini": {"nome": "Gemini (chave API)", "pdf": "anexo",
               "esforcos": ["minimal", "low", "medium", "high"], "modelos": []},
    "openai": {"nome": "OpenAI API / local", "pdf": "texto",
               "esforcos": ["minimal", "low", "medium", "high"], "modelos": []},
}
NOMES = {"anthropic": "API Anthropic", "claude": "Claude Code", "codex": "Codex", "gemini": "Gemini", "openai": "API OpenAI"}


class ErroIA(RuntimeError):
    pass


ErroClaude = ErroIA      # nome antigo


def tarefa(cfg: dict, nome: str) -> dict:
    t = dict(cfg["llm"]["tarefas"].get(nome) or {})
    t.setdefault("provedor", "claude")
    if t["provedor"] not in PROVEDORES:
        t["provedor"] = "claude"
    return t


def modo_pdf(cfg: dict, nome: str) -> str:
    """Como o provedor da tarefa recebe um PDF: ferramenta (lê o arquivo), anexo ou texto."""
    return PROVEDORES[tarefa(cfg, nome)["provedor"]]["pdf"]


def gerar(nome: str, prompt: str, sistema: str, *, cfg: dict, cwd: Path, pdf: bytes | None = None,
          timeout: int = 600, max_tokens: int | None = None) -> str:
    """Executa uma tarefa (preparo, tutor, notas) com o provedor escolhido para ela."""
    t = tarefa(cfg, nome)
    p, modelo, esforco = t["provedor"], (t.get("modelo") or "").strip(), (t.get("esforco") or "").strip()
    with _semaforo:
        if p == "claude":
            return _claude(prompt, sistema, cwd=cwd, modelo=modelo, esforco=esforco,
                           ferramentas="Read" if pdf is not None else "", timeout=timeout,
                           max_tokens=max_tokens)
        if p == "anthropic":
            return _anthropic(prompt, sistema, cfg=cfg, modelo=modelo, esforco=esforco, pdf=pdf,
                              timeout=timeout, max_tokens=max_tokens)
        if p == "codex":
            return _codex(prompt, sistema, cwd=cwd, modelo=modelo, esforco=esforco, timeout=timeout)
        if p == "gemini":
            return _gemini(prompt, sistema, cfg=cfg, modelo=modelo, esforco=esforco, pdf=pdf,
                           timeout=timeout, max_tokens=max_tokens)
        return _openai(prompt, sistema, cfg=cfg, modelo=modelo, esforco=esforco, timeout=timeout,
                       max_tokens=max_tokens)


_filhos: set[subprocess.Popen] = set()
_filhos_lock = threading.Lock()


def _matar(p: subprocess.Popen) -> None:
    """Encerra o processo e tudo o que ele abriu (no Windows, a árvore inteira)."""
    if p.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        p.kill()


def ocupado() -> bool:
    with _filhos_lock:
        return any(p.poll() is None for p in _filhos)


def encerrar_filhos() -> None:
    """Chamado ao fechar a SophIA: não deixa nenhum claude/codex rodando sozinho."""
    with _filhos_lock:
        for p in list(_filhos):
            _matar(p)
        _filhos.clear()


def _rodar(cmd: list[str], entrada: str, cwd: Path, timeout: int, env=None, nome="") -> str:
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, encoding="utf-8", errors="replace", cwd=cwd, env=env,
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    except FileNotFoundError:
        raise ErroIA(f"Não encontrei o comando `{cmd[0]}`. Instale o {nome} e faça login.")
    with _filhos_lock:
        _filhos.add(p)
    try:
        out, err = p.communicate(entrada, timeout=timeout)
    except subprocess.TimeoutExpired:
        _matar(p)
        raise ErroIA(f"O {nome} demorou demais para responder.")
    finally:
        with _filhos_lock:
            _filhos.discard(p)
    if p.returncode != 0:
        raise ErroIA(f"{nome}: " + ((err or out).strip()[-600:] or "erro desconhecido"))
    return out


# ---------------------------------------------------------------- Claude Code
def comando_claude() -> str:
    return shutil.which("claude") or "claude"


def _claude(prompt, sistema, *, cwd, modelo, esforco, ferramentas, timeout, max_tokens) -> str:
    cmd = [comando_claude(), "-p", "--no-session-persistence", "--system-prompt", sistema,
           "--tools", ferramentas]
    if modelo:
        cmd += ["--model", modelo]
    if esforco:
        cmd += ["--effort", esforco]
    env = os.environ.copy()
    if max_tokens:
        env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(max_tokens)
    return _rodar(cmd, prompt, cwd, timeout, env, "Claude Code").strip()


def claude(prompt: str, sistema: str, *, cwd: Path, modelo: str = "", ferramentas: str = "",
           timeout: int = 600, max_tokens: int | None = None) -> str:
    with _semaforo:
        return _claude(prompt, sistema, cwd=cwd, modelo=modelo, esforco="", ferramentas=ferramentas,
                       timeout=timeout, max_tokens=max_tokens)


# ---------------------------------------------------------------- Codex CLI (ChatGPT)
def _codex(prompt, sistema, *, cwd, modelo, esforco, timeout) -> str:
    exe = shutil.which("codex") or "codex"
    with tempfile.TemporaryDirectory() as tmp:
        saida = Path(tmp) / "resposta.txt"
        cmd = [exe, "exec", "--skip-git-repo-check", "--sandbox", "read-only",
               "--output-last-message", str(saida)]
        if modelo:
            cmd += ["--model", modelo]
        if esforco:
            cmd += ["-c", f'model_reasoning_effort="{esforco}"']
        cmd.append("-")                       # o pedido vem pela entrada padrão
        texto = f"{sistema}\n\n---\n\n{prompt}\n\nResponda apenas com o texto pedido; não edite arquivos."
        out = _rodar(cmd, texto, cwd, timeout, None, "Codex CLI")
        return (saida.read_text(encoding="utf-8") if saida.exists() else out).strip()


# ---------------------------------------------------------------- Gemini API
GEMINI = "https://generativelanguage.googleapis.com/v1beta"


def _gemini(prompt, sistema, *, cfg, modelo, esforco, pdf, timeout, max_tokens) -> str:
    chave = cfg["llm"].get("gemini_chave")
    if not chave:
        raise ErroIA("Cole a chave do Google AI Studio em Configurações → IA.")
    modelo = modelo or "gemini-flash-latest"     # apelido do Google para o Flash mais recente
    partes = []
    if pdf is not None:
        partes.append({"inline_data": {"mime_type": "application/pdf",
                                       "data": base64.b64encode(pdf).decode()}})
    partes.append({"text": prompt})
    gc: dict = {}
    if max_tokens:
        gc["maxOutputTokens"] = max_tokens
    if esforco:
        gc["thinkingConfig"] = {"thinkingLevel": esforco}
    corpo = {"systemInstruction": {"parts": [{"text": sistema}]},
             "contents": [{"role": "user", "parts": partes}], "generationConfig": gc}
    try:
        r = httpx.post(f"{GEMINI}/models/{modelo.removeprefix('models/')}:generateContent",
                       headers={"x-goog-api-key": chave}, json=corpo, timeout=timeout)
    except httpx.HTTPError as e:
        raise ErroIA(f"Gemini: {e}")
    if r.status_code != 200:
        raise ErroIA(f"Gemini ({r.status_code}): {_erro_http(r)}")
    try:
        cand = r.json()["candidates"][0]
        texto = "".join(p.get("text", "") for p in cand["content"]["parts"] if not p.get("thought"))
    except (KeyError, IndexError):
        raise ErroIA("Gemini não devolveu texto (talvez bloqueio de segurança).")
    return texto.strip()


# ---------------------------------------------------------------- API compatível com OpenAI
def _openai(prompt, sistema, *, cfg, modelo, esforco, timeout, max_tokens) -> str:
    url = (cfg["llm"].get("openai_url") or "https://api.openai.com/v1").rstrip("/")
    chave = cfg["llm"].get("openai_chave") or ""
    if not modelo:
        raise ErroIA("Escolha o modelo da API OpenAI / servidor local em Configurações → IA.")
    corpo: dict = {"model": modelo,
                   "messages": [{"role": "system", "content": sistema},
                                {"role": "user", "content": prompt}]}
    if esforco:
        corpo["reasoning_effort"] = esforco
    if max_tokens and "api.openai.com" not in url:
        corpo["max_tokens"] = max_tokens
    try:
        r = httpx.post(f"{url}/chat/completions", json=corpo, timeout=timeout,
                       headers={"Authorization": f"Bearer {chave}"} if chave else {})
    except httpx.HTTPError as e:
        raise ErroIA(f"API OpenAI ({url}): {e}")
    if r.status_code != 200:
        raise ErroIA(f"API OpenAI ({r.status_code}): {_erro_http(r)}")
    try:
        return (r.json()["choices"][0]["message"]["content"] or "").strip()
    except (KeyError, IndexError):
        raise ErroIA("A API não devolveu texto.")


# modelos que aceitam o parâmetro de reserva (fallback) do servidor quando recusam um pedido
_COM_RESERVA = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5",
                "claude-sonnet-5-5")


def _anthropic(prompt, sistema, *, cfg, modelo, esforco, pdf, timeout, max_tokens) -> str:
    import anthropic

    chave = cfg["llm"].get("anthropic_chave")
    if not chave:
        raise ErroIA("Cole a chave da API Anthropic em Configurações → IA.")
    modelo = modelo or "claude-opus-5-5"
    conteudo: list = []
    if pdf:
        conteudo.append({"type": "document", "source": {
            "type": "base64", "media_type": "application/pdf",
            "data": base64.standard_b64encode(pdf).decode()}})
    conteudo.append({"type": "text", "text": prompt})
    args: dict = {"model": modelo, "max_tokens": max_tokens or 64000, "system": sistema,
                  "messages": [{"role": "user", "content": conteudo}]}
    if esforco:
        args["output_config"] = {"effort": esforco}
    cliente = anthropic.Anthropic(api_key=chave, timeout=timeout)
    try:
        if modelo in _COM_RESERVA:
            with cliente.beta.messages.stream(**args, betas=["server-side-fallback-2026-07-01"],
                                              fallbacks="default") as fluxo:
                msg = fluxo.get_final_message()
        else:
            with cliente.messages.stream(**args) as fluxo:
                msg = fluxo.get_final_message()
    except anthropic.AuthenticationError:
        raise ErroIA("API Anthropic: chave inválida.")
    except anthropic.NotFoundError:
        raise ErroIA(f"API Anthropic: modelo '{modelo}' não encontrado.")
    except anthropic.RateLimitError:
        raise ErroIA("API Anthropic: limite de uso atingido; tente de novo em instantes.")
    except anthropic.APIStatusError as e:
        raise ErroIA(f"API Anthropic ({e.status_code}): {e.message}")
    except anthropic.APIConnectionError as e:
        raise ErroIA(f"API Anthropic: sem conexão ({e}).")
    if msg.stop_reason == "refusal":
        raise ErroIA("O Claude recusou este pedido.")
    return "".join(b.text for b in msg.content if b.type == "text").strip()


def _erro_http(r: httpx.Response) -> str:
    try:
        j = r.json()
        e = j.get("error", j)
        return (e.get("message") if isinstance(e, dict) else str(e))[:400]
    except Exception:
        return r.text[:400]


# ---------------------------------------------------------------- listas de modelos
def listar_modelos(provedor: str, cfg: dict) -> list[str]:
    if provedor == "gemini":
        chave = cfg["llm"].get("gemini_chave")
        if not chave:
            raise ErroIA("Salve a chave do Gemini primeiro.")
        r = httpx.get(f"{GEMINI}/models", params={"pageSize": 200},
                      headers={"x-goog-api-key": chave}, timeout=20)
        if r.status_code != 200:
            raise ErroIA(f"Gemini ({r.status_code}): {_erro_http(r)}")
        return sorted(m["name"].removeprefix("models/") for m in r.json().get("models", [])
                      if "generateContent" in m.get("supportedGenerationMethods", []))
    if provedor == "anthropic":
        import anthropic

        chave = cfg["llm"].get("anthropic_chave")
        if not chave:
            raise ErroIA("Salve a chave da API Anthropic primeiro.")
        try:
            return sorted(m.id for m in anthropic.Anthropic(api_key=chave, timeout=20).models.list())
        except anthropic.APIError as e:
            raise ErroIA(f"API Anthropic: {e}")
    if provedor == "openai":
        url = (cfg["llm"].get("openai_url") or "https://api.openai.com/v1").rstrip("/")
        chave = cfg["llm"].get("openai_chave") or ""
        r = httpx.get(f"{url}/models", timeout=20,
                      headers={"Authorization": f"Bearer {chave}"} if chave else {})
        if r.status_code != 200:
            raise ErroIA(f"API ({r.status_code}): {_erro_http(r)}")
        return sorted(m["id"] for m in r.json().get("data", []))
    return list(PROVEDORES.get(provedor, {}).get("modelos", []))


def disponivel(provedor: str, cfg: dict) -> str:
    """Texto curto dizendo se o provedor parece pronto para uso."""
    if provedor == "claude":
        return "ok" if shutil.which("claude") else "Claude Code não encontrado"
    if provedor == "codex":
        return "ok" if shutil.which("codex") else "Codex CLI não instalado (npm i -g @openai/codex)"
    if provedor == "gemini":
        return "ok" if cfg["llm"].get("gemini_chave") else "falta a chave"
    if provedor == "anthropic":
        return "ok" if cfg["llm"].get("anthropic_chave") else "falta a chave"
    return "ok"


# ---------------------------------------------------------------- PDF por lote
def paginas_pdf(caminho: Path, de: int, ate: int) -> bytes:
    """Um PDF só com as páginas de..ate (para enviar como anexo)."""
    from pypdf import PdfReader, PdfWriter

    leitor, escritor = PdfReader(str(caminho)), PdfWriter()
    for i in range(de - 1, ate):
        escritor.add_page(leitor.pages[i])
    buf = io.BytesIO()
    escritor.write(buf)
    return buf.getvalue()


def texto_pdf(caminho: Path, de: int, ate: int) -> str:
    from pypdf import PdfReader

    leitor = PdfReader(str(caminho))
    return "\n\n".join(f"[página {i + 1}]\n{leitor.pages[i].extract_text() or ''}"
                       for i in range(de - 1, ate))


# ---------------------------------------------------------------- prompts
SISTEMA_PREPARO = """Você é roteirista: adapta artigos científicos para serem OUVIDOS, como uma \
palestra calma em português do Brasil. Quem ouve não vê o texto, as figuras nem as equações. \
Responda somente no formato de linhas pedido, sem markdown e sem comentários."""

MODOS = {
    "fiel": "Preserve todo o conteúdo e a ordem do autor; apenas adapte para a escuta. Não resuma.",
    "palestra": ("Reconte como uma palestra: preserve todas as ideias, argumentos, dados e "
                 "conclusões, na ordem do autor, mas com linguagem oral, frases mais curtas e "
                 "transições naturais (por exemplo: 'agora o autor muda de foco para...'). "
                 "Pode condensar repetições, nunca omitir ideias."),
}

REGRAS_PREPARO = """Regras:
- NÃO leia: cabeçalhos e rodapés, números de página, nome do periódico, DOI, licenças, e-mails, \
afiliações, textos do modelo da editora, agradecimentos, financiamento, conflitos de interesse, \
declarações de dados e a lista de referências.
- Citações como "(Silva, 2020)" ou "[12]": omita; se o autor citado importar para a ideia, diga \
"como mostrou Silva".
- Figuras, tabelas e gráficos: em vez de ler a legenda, OLHE a imagem e explique para quem só \
ouve: o que ela mostra, a tendência ou o achado principal e um quadro mental ou analogia que \
ajude a imaginar. Comece com "Na figura 1..." ou "Na tabela 2...".
- Equações: diga em palavras o que elas significam, sem ditar símbolos.
- Escreva números, siglas e símbolos como se falam ("p menor que zero vírgula zero cinco"). \
Explique cada sigla na primeira vez.
- Parágrafos de até 120 palavras, ritmo calmo e fluido.
- Se a parte anterior terminou no meio de uma frase ou ideia, continue sem repetir."""

FORMATO_PREPARO = """Formato da saída: uma linha por item, cada linha começando por um destes rótulos:
{cabecalho}SECAO: nome da seção, quando uma nova seção começar
FALA: um parágrafo a ser lido
FIGURA: a explicação falada de uma figura, tabela ou equação
FIM_DO_CONTEUDO   (sozinha, se nestas páginas o texto principal terminar e começarem \
referências ou anexos; escreva antes tudo o que vem antes disso)"""

CABECALHO_PRIMEIRA = """TITULO: título do artigo
AUTORES: autores, em uma linha
GLOSSARIO: termo | explicação em uma frase   (de 5 a 10 linhas: os conceitos-chave que quem \
ouve precisa conhecer para acompanhar o artigo)
"""

SISTEMA_TUTOR = """Você é um tutor que acompanha alguém ouvindo um artigo científico em \
áudio, como numa palestra. A escuta foi pausada para perguntar, tirar uma dúvida ou elaborar uma ideia em \
voz alta (a fala foi transcrita automaticamente e pode ter pequenos erros). Sua resposta será \
lida por voz sintética: escreva em português do Brasil, em texto corrido, sem markdown, sem \
listas, sem emojis e sem URLs. Seja claro, caloroso e direto. Fale diretamente com quem ouve, tratando por "você", e use \
linguagem neutra quanto a gênero (sem adjetivos ou particípios que marquem gênero ao se referir a essa pessoa). Explique conceitos com um exemplo \
ou analogia concreta. Conecte ao trecho do artigo quando ajudar; quando for além do artigo, use \
seu conhecimento e deixe isso claro. Se a fala for uma ideia em elaboração, diga o que se sustenta, \
o que falta e proponha uma pergunta que leve a ideia adiante. Se houver pedido para aprofundar, pode \
se estender.
Você recebe o artigo inteiro, não só o que já foi ouvido. Use-o livremente: se a pergunta for \
sobre o artigo como um todo (do que ele trata, a conclusão, um resumo geral, o que vem depois), \
responda com base no texto completo e avise quando estiver adiantando algo que ainda não foi \
ouvido ("mais adiante, o autor mostra que..."). Para dúvidas sobre o trecho atual, foque nele."""

SISTEMA_NOTAS = """Você transforma uma sessão de estudo (um artigo ouvido, mais as perguntas, \
ideias e marcações da pessoa) em notas Markdown para o Obsidian. Escreva em português do Brasil. \
Siga exatamente o formato de saída pedido, sem nenhum texto fora dos marcadores."""
