"""Tabela de idiomas: reconhecimento (Whisper), tradução (TranslateGemma) e voz (Supertonic/Kokoro)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Lang:
    code: str       # código interno, igual ao do Whisper
    nome: str       # nome em português, para a tela
    sigla: str      # PT, EN...
    mt_name: str    # nome em inglês que vai no pedido de tradução
    mt_code: str    # código que vai no pedido de tradução
    tts: str        # "supertonic", "kokoro" ou "" (sem voz: só entrada)
    tts_lang: str   # código do idioma na voz
    testado: bool   # voz conferida nos testes automáticos

    @property
    def nome_longo(self) -> str:
        return {"zh": "Chinês (Mandarim)", "pt": "Português (Brasil)"}.get(self.code, self.nome)


_L = [
    # Português é o do Brasil: a tradução é pedida como pt-BR e a voz foi medida com sotaque brasileiro
    # (docs/MEDICOES.md). Na entrada, o reconhecimento entende qualquer sotaque.
    Lang("pt", "Português", "PT", "Portuguese", "pt-BR", "supertonic", "pt", True),
    Lang("en", "Inglês", "EN", "English", "en", "supertonic", "en", True),
    Lang("es", "Espanhol", "ES", "Spanish", "es", "supertonic", "es", True),
    Lang("zh", "Chinês", "ZH", "Chinese", "zh-Hans", "kokoro", "zh", True),
    Lang("fr", "Francês", "FR", "French", "fr", "supertonic", "fr", False),
    Lang("it", "Italiano", "IT", "Italian", "it", "supertonic", "it", False),
    Lang("de", "Alemão", "DE", "German", "de", "supertonic", "de", False),
    Lang("ja", "Japonês", "JA", "Japanese", "ja", "supertonic", "ja", False),
    Lang("ko", "Coreano", "KO", "Korean", "ko", "supertonic", "ko", False),
    Lang("ru", "Russo", "RU", "Russian", "ru", "supertonic", "ru", False),
    Lang("ar", "Árabe", "AR", "Arabic", "ar", "supertonic", "ar", False),
    Lang("hi", "Hindi", "HI", "Hindi", "hi", "supertonic", "hi", False),
    Lang("nl", "Holandês", "NL", "Dutch", "nl", "supertonic", "nl", False),
]

LANGS: dict[str, Lang] = {l.code: l for l in _L}
ORDEM = [l.code for l in _L]

# Vozes prontas. Supertonic: 10 vozes que falam todos os idiomas dele. Kokoro: vozes do mandarim.
SUPERTONIC_VOZES = {
    "F": [("F1", 0), ("F2", 1), ("F3", 2), ("F4", 3), ("F5", 4)],
    "M": [("M1", 5), ("M2", 6), ("M3", 7), ("M4", 8), ("M5", 9)],
}
KOKORO_ZH_VOZES = {
    # Fora da lista por medição (27/12/2026): Xiaoni (entendida só pela metade) e Yunxia (tom de 296 Hz, não soa masculina).
    "F": [("Xiaoxiao", 47), ("Xiaobei", 45), ("Xiaoyi", 48)],
    "M": [("Yunjian", 49), ("Yunyang", 52), ("Yunxi", 50)],
}
# Padrões escolhidos pela medição de clareza (docs/MEDICOES.md).
VOZ_PADRAO = {
    "supertonic": {"M": 5, "F": 0},
    "kokoro": {"M": 49, "F": 47},
}
# Em português, M4 e F3: são tão claras quanto as outras e têm o sotaque mais brasileiro. As vozes M1 e F1 falam
# o "s" final quase sempre como "x" ("trêx", "depoix"), jeito de Portugal (medido em docs/MEDICOES.md).
VOZ_PADRAO_IDIOMA = {"pt": {"M": 8, "F": 2}}


def vozes(lang_code: str) -> dict[str, list[tuple[str, int]]]:
    lang = LANGS.get(lang_code)
    if not lang:
        return {"M": [], "F": []}
    return KOKORO_ZH_VOZES if lang.tts == "kokoro" else SUPERTONIC_VOZES


def voz_padrao(lang_code: str, genero: str) -> int:
    lang = LANGS[lang_code]
    return VOZ_PADRAO_IDIOMA.get(lang_code, VOZ_PADRAO[lang.tts])[genero]


def nome(code: str | None) -> str:
    if not code:
        return "—"
    lang = LANGS.get(code)
    return lang.nome if lang else code.upper()


def letras_por_segundo(code: str) -> float:
    """Quantas letras a voz deste idioma diz por segundo em velocidade normal (medido; para prever quanto a frase dura)."""
    return {"zh": 5.6, "ja": 8.5, "ko": 9.0, "en": 17.0, "hi": 13.0, "ar": 12.0, "ru": 14.5}.get(code, 15.5)
