# SophIA

Ouça artigos científicos como uma palestra tranquila e interrompa a qualquer momento para
perguntar a um tutor. Enquanto você pergunta, a SophIA monta um grafo do que você foi
entendendo; no fim, gera notas para o Obsidian (resumo no seu estilo, conceitos ligados,
perguntas para se testar e flashcards).

*Listen to scientific papers as a calm lecture, interrupt by voice to ask a tutor, watch a live
graph of what you learned and export Obsidian notes. Interface in Brazilian Portuguese; papers in
any language are read in pt-BR.*

![O player: o trecho atual em destaque, controles e a conversa com o tutor](docs/prints/player-escuro.png)

- Importa PDF, TXT, MD ou o link de uma página. A IA reescreve o artigo como roteiro falado:
  tira referências e rodapés, descreve figuras, lê equações por extenso, traduz para pt-BR.
- Voz grátis (Microsoft Edge) ou ElevenLabs. Sua fala é transcrita no seu computador (Whisper)
  ou pelo ElevenLabs Scribe.
- O tutor conhece o artigo inteiro: pode resumir, adiantar a conclusão ou aprofundar um trecho.
- Controle por teclado, mouse ou botões do fone Bluetooth.
- Tudo roda no seu computador; o navegador é só a tela.

| Grafo do que você aprendeu | Tema claro |
|---|---|
| ![Grafo ao vivo com um conceito selecionado](docs/prints/grafo.png) | ![Player no tema claro](docs/prints/player-claro.png) |

![Biblioteca e importação de artigos](docs/prints/biblioteca.png)

*Os prints usam um artigo de demonstração fictício.*

O manual completo, com todas as funções, está em [`docs/SophIA-manual.pdf`](docs/SophIA-manual.pdf).

## Instalação (Windows)

1. Instale o [Python 3.12](https://www.python.org/downloads/) (marque "Add python.exe to PATH").
2. Baixe este repositório (Code → Download ZIP, ou `git clone`).
3. Na pasta do projeto, clique com o botão direito em `instalar.ps1` → **Executar com
   PowerShell**. Ele cria o ambiente, instala as dependências e põe o atalho **SophIA** na área
   de trabalho.
4. Abra pelo atalho. No primeiro uso, a SophIA pede para escolher a IA (veja abaixo).

Em macOS ou Linux funciona pelo terminal, sem o atalho:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Use Chrome ou Edge: são os navegadores que repassam os botões do fone para a página.

## Escolher a IA

Em **Configurações → IA e notas**, cada tarefa (preparo do roteiro, tutor, notas, grafo) pode
usar um provedor, um modelo e um nível de esforço. O botão **Testar** confere a conexão.

| Provedor | Custo | Como conectar |
|---|---|---|
| **Gemini** (padrão) | tem nível grátis | crie uma chave em [aistudio.google.com](https://aistudio.google.com) → Get API key |
| **Modelo local** | grátis, nada sai do PC | [LM Studio](https://lmstudio.ai) (`http://127.0.0.1:1234/v1`) ou [Ollama](https://ollama.com) (`http://127.0.0.1:11434/v1`), em "OpenAI API / local" |
| **Claude (chave API)** | por uso | chave em [console.anthropic.com](https://console.anthropic.com) |
| **OpenAI API** | por uso | chave em [platform.openai.com](https://platform.openai.com) |
| **ChatGPT (Codex)** | sua assinatura Plus/Pro | `npm install -g @openai/codex`, depois `codex` → Sign in with ChatGPT |
| **Claude Code (assinatura)** | sua assinatura Pro/Max | Claude Code instalado e logado; veja o aviso abaixo |

**Sem assinatura nenhuma:** Gemini grátis + voz do Edge + Whisper local deixa tudo funcionando
sem pagar. No nível grátis do Gemini, o Google pode usar o conteúdo enviado para melhorar os
modelos; para artigos sensíveis, prefira um modelo local.

### Termos de uso

A SophIA só usa os caminhos oficiais de cada empresa e nunca lê, guarda ou repassa logins.

- **Gemini:** só por chave do AI Studio. O Google proíbe usar o login da assinatura (Google AI
  Pro, Gemini CLI) em ferramentas de terceiros.
- **ChatGPT (Codex):** usa o Codex CLI oficial com o login que você mesmo faz nele.
- **Claude Code (assinatura):** executa o Claude Code oficial já logado na sua conta. A
  Anthropic não permite que programas de terceiros ofereçam o login da assinatura sem aprovação;
  o caminho oficial é a chave de API. Se usar este modo, é por sua conta e risco, só para uso
  pessoal.

Cada pessoa usa as próprias contas e chaves. As chaves ficam só em `dados/config.json`, no seu
computador.

## Personalizar

- `perfil.exemplo.md` descreve como você aprende e orienta o tutor e as notas. Copie para
  `perfil.md` e edite (o seu fica fora do git).
- Em Configurações: vozes, ritmo, pausas, microfone, botões, tamanho das respostas e a pasta do
  seu cofre do Obsidian.

## Arquivos

```
app.py        servidor local (FastAPI) e rotas
artigos.py    importação, preparo do roteiro, sessão
llm.py        provedores de IA e prompts
voz.py        Edge, ElevenLabs e Whisper
grafo.py      grafo ao vivo do que você aprendeu
notas.py      notas para o Obsidian
config.py     configurações (dados/config.json)
static/       interface
docs/         manual
dados/        seus artigos, áudios, conversas e chaves (não vai para o git)
cofre/        notas geradas (não vai para o git)
```

## Licença

[MIT](LICENSE).
