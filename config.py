"""Configurações da SophIA, guardadas em dados/config.json."""
from __future__ import annotations

import copy
import json
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parent
DADOS = BASE / "dados"
ARTIGOS = DADOS / "artigos"
ARQUIVO = DADOS / "config.json"

# Atalhos: "entrada" pode ser  key:<KeyboardEvent.code>,  mouse:<botão>  (1 meio, 3 voltar, 4 avançar)
# ou  media:<ação da Media Session>  (play, pause, nexttrack, previoustrack), que é o que
# os botões de fones Bluetooth e as teclas de mídia enviam.
ATALHOS_PADRAO = [
    {"acao": "principal", "entrada": "key:Space"},
    {"acao": "principal", "entrada": "media:play"},
    {"acao": "principal", "entrada": "media:pause"},
    {"acao": "principal", "entrada": "mouse:4"},
    {"acao": "perguntar", "entrada": "media:nexttrack"},
    {"acao": "ideia", "entrada": "key:KeyI"},
    {"acao": "pausar", "entrada": "key:KeyP"},
    {"acao": "cancelar", "entrada": "key:Escape"},
    {"acao": "voltar", "entrada": "key:ArrowLeft"},
    {"acao": "voltar", "entrada": "media:previoustrack"},
    {"acao": "voltar", "entrada": "mouse:3"},
    {"acao": "avancar", "entrada": "key:ArrowRight"},
    {"acao": "repetir", "entrada": "key:KeyR"},
    {"acao": "marcar", "entrada": "key:KeyM"},
]

PADRAO = {
    "tts": {
        "provedor": "edge",                    # edge | elevenlabs
        "edge_voz": "pt-BR-FranciscaNeural",
        "edge_voz_tutor": "pt-BR-AntonioNeural",
        "edge_velocidade": "-8%",
        "eleven_chave": "",
        "eleven_voz": "",
        "eleven_voz_tutor": "",
        "eleven_modelo": "eleven_multilingual_v2",
        "eleven_velocidade": 0.92,
        "eleven_estabilidade": 0.6,
        # vozes do Edge por idioma do conteúdo: {"en": {"leitor": "...", "tutor": "..."}};
        # idioma sem escolha usa as vozes padrão de idiomas.py
        "edge_vozes": {},
    },
    "stt": {
        "provedor": "local",                   # local | elevenlabs
        "whisper_modelo": "small",
        "eleven_modelo": "scribe_v1",
    },
    "llm": {
        # Para cada tarefa: provedor (claude | codex | gemini | openai), modelo e esforço.
        # Vazio = padrão do provedor.
        "tarefas": {
            "preparo": {"provedor": "gemini", "modelo": "", "esforco": ""},
            "tutor": {"provedor": "gemini", "modelo": "", "esforco": ""},
            "notas": {"provedor": "gemini", "modelo": "", "esforco": ""},
            "grafo": {"provedor": "gemini", "modelo": "", "esforco": ""},
        },
        "anthropic_chave": "",                 # chave da API Anthropic (console.anthropic.com)
        "gemini_chave": "",                    # chave do Google AI Studio
        "openai_chave": "",                    # chave da API da OpenAI (vazia para servidor local)
        "openai_url": "https://api.openai.com/v1",   # ou http://127.0.0.1:1234/v1 (LM Studio)
        "palavras_resposta": 120,
        "modo_leitura": "palestra",            # palestra | fiel
        "idioma_conteudo": "pt-BR",            # idioma padrão do roteiro e das respostas (idiomas.py)
    },
    "interface": {"idioma": ""},           # pt | en | es; vazio = o do navegador
    "configurado": False,                  # vira True quando a pessoa salva as configurações
    "notas": {"pasta": "cofre"},
    "player": {
        "velocidade": 1.0,
        "pausa_trechos_ms": 450,
        "pausa_secoes_ms": 1300,
        "sons": True,
        "auto_continuar": False,
        "microfone": "",
    },
    "atalhos": ATALHOS_PADRAO,
}

_lock = threading.Lock()


def _mesclar(base: dict, novo: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (novo or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _mesclar(out[k], v)
        else:
            out[k] = v
    return out


def carregar() -> dict:
    with _lock:
        cfg = copy.deepcopy(PADRAO)
        if ARQUIVO.exists():
            cfg = _mesclar(PADRAO, json.loads(ARQUIVO.read_text(encoding="utf-8")))
        if not cfg.get("atalhos"):          # lista vazia = restaurar o padrão
            cfg["atalhos"] = copy.deepcopy(ATALHOS_PADRAO)
        # migração da versão anterior (modelo_tutor / modelo_preparo)
        llm = cfg["llm"]
        for antigo, tarefas in (("modelo_tutor", ["tutor"]), ("modelo_preparo", ["preparo", "notas"])):
            if antigo in llm:
                valor = llm.pop(antigo)
                for t in tarefas:
                    if valor and llm["tarefas"][t]["provedor"] == "claude":
                        llm["tarefas"][t]["modelo"] = valor
        # vozes de antes do suporte a idiomas: eram as do português do Brasil
        tts = cfg["tts"]
        if not tts.get("edge_vozes"):
            tts["edge_vozes"] = {"pt-BR": {"leitor": tts["edge_voz"], "tutor": tts["edge_voz_tutor"]}}
        pt = tts["edge_vozes"].get("pt-BR") or {}    # edge_voz segue a escolha do português
        tts["edge_voz"] = pt.get("leitor") or tts["edge_voz"]
        tts["edge_voz_tutor"] = pt.get("tutor") or tts["edge_voz_tutor"]
        return cfg


def salvar(novo: dict) -> dict:
    cfg = _mesclar(carregar(), novo)
    with _lock:
        DADOS.mkdir(parents=True, exist_ok=True)
        ARQUIVO.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return carregar()


def publico(cfg: dict) -> dict:
    """Config para o navegador: as chaves nunca saem inteiras do servidor."""
    c = copy.deepcopy(cfg)
    chave = c["tts"].get("eleven_chave", "")
    c["tts"]["eleven_chave"] = ""
    c["tts"]["eleven_chave_definida"] = bool(chave)
    c["tts"]["eleven_chave_final"] = chave[-4:] if chave else ""
    for nome in ("anthropic_chave", "gemini_chave", "openai_chave"):
        k = c["llm"].get(nome, "")
        c["llm"][nome] = ""
        c["llm"][nome + "_final"] = k[-4:] if k else ""
    return c


def perfil() -> str:
    p = BASE / "perfil.md"            # o seu (fica fora do git)
    if not p.exists():
        p = BASE / "perfil.exemplo.md"
    return p.read_text(encoding="utf-8").strip() if p.exists() else ""


def pasta_notas(cfg: dict) -> Path:
    p = Path(cfg["notas"]["pasta"])
    return p if p.is_absolute() else BASE / p
