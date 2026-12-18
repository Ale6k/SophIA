"""Idiomas da SophIA.

Há dois idiomas independentes:
- o da interface (pt, en, es): textos da tela, traduzidos no navegador (static/i18n.js);
- o do conteúdo, por artigo: o idioma em que a IA escreve o roteiro (traduzindo o artigo, se
  ele estiver em outro idioma), responde às perguntas, faz as notas e o grafo, e em que a voz
  fala e a transcrição escuta. Pode ser qualquer um desta tabela.
"""
import copy

# codigo: identificador guardado no artigo e na config. "nome" vai nos prompts (que são em
# português); "nativo" é o que aparece na tela. "stt": código ISO 639-1 para a transcrição.
# "leitor"/"tutor": vozes padrão do Edge, conferidas na lista do serviço (dez/2026).
IDIOMAS = {
    "pt-BR": {"nome": "português do Brasil", "nativo": "Português (Brasil)", "stt": "pt",
              "leitor": "pt-BR-FranciscaNeural", "tutor": "pt-BR-AntonioNeural"},
    "pt-PT": {"nome": "português de Portugal", "nativo": "Português (Portugal)", "stt": "pt",
              "leitor": "pt-PT-RaquelNeural", "tutor": "pt-PT-DuarteNeural"},
    "en": {"nome": "inglês", "nativo": "English", "stt": "en",
           "leitor": "en-US-AvaMultilingualNeural", "tutor": "en-US-AndrewMultilingualNeural"},
    "es": {"nome": "espanhol (neutro, latino-americano)", "nativo": "Español (Latinoamérica)", "stt": "es",
           "leitor": "es-MX-DaliaNeural", "tutor": "es-MX-JorgeNeural"},
    "es-ES": {"nome": "espanhol da Espanha", "nativo": "Español (España)", "stt": "es",
              "leitor": "es-ES-ElviraNeural", "tutor": "es-ES-AlvaroNeural"},
    "fr": {"nome": "francês", "nativo": "Français", "stt": "fr",
           "leitor": "fr-FR-YvetteNeural", "tutor": "fr-FR-YvesNeural"},
    "de": {"nome": "alemão", "nativo": "Deutsch", "stt": "de",
           "leitor": "de-DE-TanjaNeural", "tutor": "de-DE-ChristophNeural"},
    "it": {"nome": "italiano", "nativo": "Italiano", "stt": "it",
           "leitor": "it-IT-IsabellaNeural", "tutor": "it-IT-DiegoNeural"},
    "ca": {"nome": "catalão", "nativo": "Català", "stt": "ca",
           "leitor": "ca-ES-JoanaNeural", "tutor": "ca-ES-EnricNeural"},
    "nl": {"nome": "holandês", "nativo": "Nederlands", "stt": "nl",
           "leitor": "nl-NL-FennaNeural", "tutor": "nl-NL-MaartenNeural"},
    "sv": {"nome": "sueco", "nativo": "Svenska", "stt": "sv",
           "leitor": "sv-SE-SofieNeural", "tutor": "sv-SE-MattiasNeural"},
    "da": {"nome": "dinamarquês", "nativo": "Dansk", "stt": "da",
           "leitor": "da-DK-ChristelNeural", "tutor": "da-DK-JeppeNeural"},
    "nb": {"nome": "norueguês", "nativo": "Norsk", "stt": "no",
           "leitor": "nb-NO-PernilleNeural", "tutor": "nb-NO-FinnNeural"},
    "fi": {"nome": "finlandês", "nativo": "Suomi", "stt": "fi",
           "leitor": "fi-FI-NooraNeural", "tutor": "fi-FI-HarriNeural"},
    "pl": {"nome": "polonês", "nativo": "Polski", "stt": "pl",
           "leitor": "pl-PL-ZofiaNeural", "tutor": "pl-PL-MarekNeural"},
    "cs": {"nome": "tcheco", "nativo": "Čeština", "stt": "cs",
           "leitor": "cs-CZ-VlastaNeural", "tutor": "cs-CZ-AntoninNeural"},
    "ro": {"nome": "romeno", "nativo": "Română", "stt": "ro",
           "leitor": "ro-RO-AlinaNeural", "tutor": "ro-RO-EmilNeural"},
    "hu": {"nome": "húngaro", "nativo": "Magyar", "stt": "hu",
           "leitor": "hu-HU-NoemiNeural", "tutor": "hu-HU-TamasNeural"},
    "el": {"nome": "grego", "nativo": "Ελληνικά", "stt": "el",
           "leitor": "el-GR-AthinaNeural", "tutor": "el-GR-NestorasNeural"},
    "ru": {"nome": "russo", "nativo": "Русский", "stt": "ru",
           "leitor": "ru-RU-SvetlanaNeural", "tutor": "ru-RU-DmitryNeural"},
    "uk": {"nome": "ucraniano", "nativo": "Українська", "stt": "uk",
           "leitor": "uk-UA-PolinaNeural", "tutor": "uk-UA-OstapNeural"},
    "tr": {"nome": "turco", "nativo": "Türkçe", "stt": "tr",
           "leitor": "tr-TR-EmelNeural", "tutor": "tr-TR-AhmetNeural"},
    "ar": {"nome": "árabe", "nativo": "العربية", "stt": "ar",
           "leitor": "ar-SA-ZariyahNeural", "tutor": "ar-SA-HamedNeural"},
    "he": {"nome": "hebraico", "nativo": "עברית", "stt": "he",
           "leitor": "he-IL-HilaNeural", "tutor": "he-IL-AvriNeural"},
    "hi": {"nome": "hindi", "nativo": "हिन्दी", "stt": "hi",
           "leitor": "hi-IN-SwaraNeural", "tutor": "hi-IN-MadhurNeural"},
    "zh": {"nome": "chinês mandarim (simplificado)", "nativo": "中文 (简体)", "stt": "zh",
           "leitor": "zh-CN-XiaoxiaoNeural", "tutor": "zh-CN-YunxiNeural"},
    "ja": {"nome": "japonês", "nativo": "日本語", "stt": "ja",
           "leitor": "ja-JP-NanamiNeural", "tutor": "ja-JP-KeitaNeural"},
    "ko": {"nome": "coreano", "nativo": "한국어", "stt": "ko",
           "leitor": "ko-KR-SunHiNeural", "tutor": "ko-KR-InJoonNeural"},
    "id": {"nome": "indonésio", "nativo": "Bahasa Indonesia", "stt": "id",
           "leitor": "id-ID-GadisNeural", "tutor": "id-ID-ArdiNeural"},
    "vi": {"nome": "vietnamita", "nativo": "Tiếng Việt", "stt": "vi",
           "leitor": "vi-VN-HoaiMyNeural", "tutor": "vi-VN-NamMinhNeural"},
    "th": {"nome": "tailandês", "nativo": "ไทย", "stt": "th",
           "leitor": "th-TH-PremwadeeNeural", "tutor": "th-TH-NiwatNeural"},
}
PADRAO = "pt-BR"

# Frases fixas faladas na abertura do roteiro. Nos outros idiomas, a própria IA escreve a
# abertura (rótulo ABERTURA no primeiro lote), para não haver frase fixa em idioma errado.
_ABERTURA = {
    "pt": ("Vamos ouvir o artigo: {titulo}.", "De {autores}.",
           "Alguns conceitos que vão aparecer: {termos}. "
           "Se algum não estiver claro, é só me interromper e perguntar."),
    "en": ("Let's listen to the article: {titulo}.", "By {autores}.",
           "Some concepts that will come up: {termos}. "
           "If any of them isn't clear, just interrupt me and ask."),
    "es": ("Vamos a escuchar el artículo: {titulo}.", "De {autores}.",
           "Algunos conceptos que van a aparecer: {termos}. "
           "Si alguno no queda claro, solo tienes que interrumpirme y preguntar."),
}
_CAPITULO_ABERTURA = {"pt": "Abertura", "en": "Introduction", "es": "Introducción"}

_AMOSTRA = {
    "pt": "Olá. Vamos estudar este artigo juntos, com calma. Quando quiser, é só me interromper e perguntar.",
    "en": "Hello. Let's study this article together, calmly. Whenever you like, just interrupt me and ask.",
    "es": "Hola. Vamos a estudiar este artículo juntos, con calma. Cuando quieras, interrúmpeme y pregunta.",
    "fr": "Bonjour. Étudions cet article ensemble, tranquillement. Quand tu veux, interromps-moi et pose ta question.",
    "de": "Hallo. Lass uns diesen Artikel in Ruhe gemeinsam lesen. Unterbrich mich jederzeit und frag nach.",
    "it": "Ciao. Studiamo insieme questo articolo, con calma. Quando vuoi, interrompimi e fai una domanda.",
    "ca": "Hola. Estudiem junts aquest article, amb calma. Quan vulguis, interromp-me i pregunta.",
    "nl": "Hallo. Laten we dit artikel rustig samen bestuderen. Onderbreek me gerust als je een vraag hebt.",
    "ru": "Здравствуйте. Давайте спокойно изучим эту статью вместе. Перебивайте меня, когда захотите спросить.",
    "zh": "你好。我们一起慢慢学习这篇文章。有问题随时打断我提问。",
    "ja": "こんにちは。この論文を一緒にゆっくり学びましょう。いつでも質問してください。",
}


def valido(codigo: str | None) -> str:
    return codigo if codigo in IDIOMAS else PADRAO


def info(codigo: str | None) -> dict:
    return IDIOMAS[valido(codigo)]


def nome(codigo: str | None) -> str:
    """Nome do idioma para usar nos prompts ("inglês", "português do Brasil"...)."""
    return info(codigo)["nome"]


def _base(codigo: str | None) -> str:
    return valido(codigo).split("-")[0]


def tem_abertura_fixa(codigo: str | None) -> bool:
    return _base(codigo) in _ABERTURA


def abertura(codigo: str | None, titulo: str, autores: str, termos: str) -> str:
    """A fala de abertura nos idiomas com frase pronta; "" nos demais (aí vem da IA)."""
    frases = _ABERTURA.get(_base(codigo))
    if not frases:
        return ""
    partes = [frases[0].format(titulo=titulo)]
    if autores:
        partes.append(frases[1].format(autores=autores.rstrip(". ")))
    if termos:
        partes.append(frases[2].format(termos=termos))
    return " ".join(partes)


def capitulo_abertura(codigo: str | None) -> str:
    return _CAPITULO_ABERTURA.get(_base(codigo), "Intro")


def amostra(codigo: str | None) -> str:
    return _AMOSTRA.get(_base(codigo), _AMOSTRA["en"])


def lista() -> list[dict]:
    return [{"codigo": k, "nativo": v["nativo"], "nome": v["nome"]} for k, v in IDIOMAS.items()]


def prefixo_vozes(codigo: str | None) -> str:
    """Prefixo do Locale das vozes do Edge: "pt-BR" → "pt-BR"; "en" → "en-"."""
    c = valido(codigo)
    return c if "-" in c else c + "-"


def vozes_edge(cfg: dict, codigo: str | None) -> dict:
    """Vozes do Edge escolhidas para o idioma (ou as padrão dele)."""
    c = valido(codigo)
    escolha = (cfg["tts"].get("edge_vozes") or {}).get(c) or {}
    return {"leitor": escolha.get("leitor") or IDIOMAS[c]["leitor"],
            "tutor": escolha.get("tutor") or IDIOMAS[c]["tutor"]}


def cfg_para(cfg: dict, codigo: str | None) -> dict:
    """Cópia da config com a voz e a transcrição ajustadas ao idioma do artigo. A chave do
    cache de áudio vem da voz, então trocar o idioma nunca reaproveita áudio de outro."""
    c = copy.deepcopy(cfg)
    v = vozes_edge(cfg, codigo)
    c["tts"]["edge_voz"], c["tts"]["edge_voz_tutor"] = v["leitor"], v["tutor"]
    c["stt"]["idioma"] = info(codigo)["stt"]
    return c
