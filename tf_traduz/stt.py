"""Reconhecimento de fala e do idioma falado (Whisper turbo, via sherpa-onnx, no processador)."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

# Frases que o Whisper inventa em trechos sem fala (ruído, música, aplauso).
_ALUCINACOES = [
    "legendas pela comunidade amara.org", "legendas pela comunidade", "obrigado por assistir",
    "thanks for watching", "thank you for watching", "subtitles by the amara.org community",
    "subtítulos realizados por la comunidad de amara.org", "gracias por ver el video",
    "字幕由amara.org社区提供", "请不吝点赞", "amara.org", "sous-titres réalisés par la communauté d'amara.org",
    "www.", "http",
]

# Silêncio que o Whisper recebe depois da fala. -1 = padrão da biblioteca (10 s). Medido em 27/12/2026:
# com 3 s ele às vezes não "fecha" a frase e repete o texto; com o padrão isso não aconteceu.
TAIL_PADDINGS = -1


def _limpa(texto: str) -> str:
    t = re.sub(r"\s+", " ", texto or "").strip()
    t = t.strip("-–— ")
    return t


def tira_repeticao(texto: str, dur_s: float) -> str:
    """O Whisper às vezes não fecha a frase e escreve de novo o começo dela ("Vamos começar com os números. Vamos
    começar"). Só corta quando as duas coisas acontecem juntas: a última frase repete a anterior (inteira ou o
    começo) E há texto demais para o tempo de áudio. Quem repete de verdade ("Muito bem. Muito bem.") não é cortado."""
    limite = 9.0 if re.search(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", texto) else 20.0      # letras por segundo
    norm = lambda f: re.sub(r"[^\w ]", "", f.lower()).strip()      # noqa: E731
    frases = [f.strip() for f in re.findall(r"[^.!?。！？]+[.!?。！？]*", texto) if f.strip()]
    while len(frases) >= 2 and dur_s > 0 and len(" ".join(frases)) / dur_s > limite:
        ult, ant = norm(frases[-1]), norm(frases[-2])
        if not ult or not ant.startswith(ult):
            break
        frases.pop()
        texto = " ".join(frases)
    return texto


def parece_alucinacao(texto: str, dur_s: float) -> bool:
    t = texto.lower().strip()
    if not t:
        return True
    if any(a in t for a in _ALUCINACOES):
        return True
    if not re.search(r"\w", t):          # só pontuação ou símbolos
        return True
    palavras = t.split()
    # repetição em laço: "bom dia a todos bom dia a todos bom dia..."
    if len(palavras) >= 9:
        tri = [" ".join(palavras[i:i + 3]) for i in range(len(palavras) - 2)]
        if len(set(tri)) < 0.5 * len(tri):
            return True
    # texto demais para pouco áudio
    if dur_s > 0 and len(t) / dur_s > 45:
        return True
    return False


class Stt:
    def __init__(self, model_dir: str | Path, num_threads: int = 4, prefix: str = "turbo"):
        import sherpa_onnx
        d = Path(model_dir)
        enc = d / f"{prefix}-encoder.int8.onnx"
        dec = d / f"{prefix}-decoder.int8.onnx"
        tok = d / f"{prefix}-tokens.txt"
        for f in (enc, dec, tok):
            if not f.exists():
                raise FileNotFoundError(f"Modelo de reconhecimento incompleto: falta {f}")
        self.rec = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(enc), decoder=str(dec), tokens=str(tok), language="", task="transcribe",
            num_threads=int(num_threads), tail_paddings=TAIL_PADDINGS)

    @staticmethod
    def _lang(raw: str) -> str:
        return (raw or "").strip().strip("<|>").lower()

    def identify(self, x16: np.ndarray, candidates: list[str]) -> str:
        """Só o idioma (rápido). Usado no começo do trecho, para decidir quem recebe o original."""
        s = self.rec.create_stream()
        if candidates:
            s.set_option("language_candidates", ",".join(candidates))
        s.set_option("max_tokens_per_second", "1")
        s.accept_waveform(16000, np.asarray(x16, dtype=np.float32))
        self.rec.decode_stream(s)
        return self._lang(s.result.lang)

    def transcribe(self, x16: np.ndarray, candidates: list[str] | None = None,
                   lang: str | None = None) -> tuple[str, str]:
        """Devolve (idioma, texto). Com candidates, escolhe o idioma entre eles numa passada só."""
        x16 = np.asarray(x16, dtype=np.float32)
        s = self.rec.create_stream()
        if lang:
            s.set_option("language", lang)
        elif candidates:
            s.set_option("language_candidates", ",".join(candidates))
        s.accept_waveform(16000, x16)
        self.rec.decode_stream(s)
        r = s.result
        texto = tira_repeticao(_limpa(r.text), len(x16) / 16000.0)
        if parece_alucinacao(texto, len(x16) / 16000.0):
            texto = ""
        return self._lang(r.lang) or (lang or ""), texto
