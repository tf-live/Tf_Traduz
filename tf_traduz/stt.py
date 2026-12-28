"""Reconhecimento de fala e do idioma falado (Whisper turbo, via sherpa-onnx, no processador)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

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


@dataclass
class Ouvida:
    """O que o reconhecimento entendeu de um trecho."""
    lang: str
    texto: str = ""
    probs: dict[str, float] = field(default_factory=dict)     # chance de cada idioma possível, só pelo som
    apoio: dict[str, float] = field(default_factory=dict)     # na dúvida entre dois: quanto o texto escrito em cada um convence
    mudo: float = 0.0                                         # chance de não haver fala
    certeza: float = 0.0                                      # quanto o texto é seguro (0 = certo; abaixo de -1, chute)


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


def limpa_texto(texto: str, dur_s: float) -> str:
    """O texto pronto para traduzir, ou vazio se for invenção do reconhecimento."""
    t = tira_repeticao(_limpa(texto), dur_s)
    return "" if parece_alucinacao(t, dur_s) else t


class Stt:
    """O reconhecimento antigo, no processador (sherpa-onnx). Fica de reserva para quem ainda não tem o novo (ouvido.py)."""

    def __init__(self, model_dir: str | Path, num_threads: int = 4, prefix: str = "turbo"):
        import sherpa_onnx
        d = Path(model_dir)
        enc = d / f"{prefix}-encoder.int8.onnx"
        dec = d / f"{prefix}-decoder.int8.onnx"
        tok = d / f"{prefix}-tokens.txt"
        for f in (enc, dec, tok):
            if not f.exists():
                raise FileNotFoundError(f"Modelo de reconhecimento incompleto: falta {f}")
        self.onde, self.nome, self.ms_prova = "cpu", "", 0.0
        self.rec = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(enc), decoder=str(dec), tokens=str(tok), language="", task="transcribe",
            num_threads=int(num_threads), tail_paddings=TAIL_PADDINGS)

    def alive(self) -> bool:
        return True

    def stop(self) -> None:
        pass

    @staticmethod
    def _lang(raw: str) -> str:
        return (raw or "").strip().strip("<|>").lower()

    @staticmethod
    def _palpite(lang: str, candidates: list[str]) -> dict[str, float]:
        """Este motor não diz a certeza: um palpite só, de confiança média."""
        if lang not in candidates or len(candidates) < 2:
            return {c: 1.0 / max(1, len(candidates)) for c in candidates}
        return {c: 0.97 if c == lang else 0.03 / (len(candidates) - 1) for c in candidates}

    def identify(self, x16: np.ndarray, candidates: list[str], antes: Optional[dict[str, float]] = None,
                 vale: float = 1.0) -> Ouvida:
        """Só o idioma (rápido). Usado no começo do trecho, para decidir quem recebe o original."""
        s = self.rec.create_stream()
        if candidates:
            s.set_option("language_candidates", ",".join(candidates))
        s.set_option("max_tokens_per_second", "1")
        s.accept_waveform(16000, np.asarray(x16, dtype=np.float32))
        self.rec.decode_stream(s)
        l = self._lang(s.result.lang)
        return Ouvida(l, "", self._palpite(l, candidates))

    def transcribe(self, x16: np.ndarray, candidates: Optional[list[str]] = None, antes: Optional[dict[str, float]] = None,
                   vale: float = 1.0, contexto: str = "", lang: str = "") -> Ouvida:
        """Idioma e texto. Este motor escolhe o idioma só pelo som; quem chama junta com o que já sabia (antes) e, se
        discordar, pede de novo com lang."""
        x16 = np.asarray(x16, dtype=np.float32)
        s = self.rec.create_stream()
        if lang:
            s.set_option("language", lang)
        elif candidates:
            s.set_option("language_candidates", ",".join(candidates))
        s.accept_waveform(16000, x16)
        self.rec.decode_stream(s)
        r = s.result
        achou = self._lang(r.lang) or lang
        return Ouvida(achou, limpa_texto(r.text, len(x16) / 16000.0), self._palpite(achou, candidates or [achou]))
