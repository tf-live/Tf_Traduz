"""Peças de mentira para testar a lógica sem modelos: a "fala" é um tom cujo tom-base diz o idioma
e um segundo tom diz se a voz é feminina."""
from __future__ import annotations

import numpy as np

from .dsp import SR

TOM = {"pt": 300.0, "en": 500.0, "es": 700.0, "zh": 900.0}
TOM_FEM = 1500.0


def fala(lang: str, dur_s: float, fem: bool = False, amp: float = 0.2, sr: int = SR) -> np.ndarray:
    t = np.arange(int(dur_s * sr)) / sr
    x = amp * np.sin(2 * np.pi * TOM[lang] * t)
    if fem:
        x = x + 0.5 * amp * np.sin(2 * np.pi * TOM_FEM * t)
    return x.astype(np.float32)


def silencio(dur_s: float, sr: int = SR) -> np.ndarray:
    return np.zeros(int(dur_s * sr), dtype=np.float32)


def tom_dominante(x: np.ndarray, sr: int) -> float:
    if len(x) < 256:
        return 0.0
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return float(np.fft.rfftfreq(len(x), 1 / sr)[int(np.argmax(spec))])


def _energia(x: np.ndarray, sr: int, f: float) -> float:
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    freqs = np.fft.rfftfreq(len(x), 1 / sr)
    return float(spec[(freqs > f - 40) & (freqs < f + 40)].max(initial=0.0))


def vad_energia(frame: np.ndarray) -> bool:
    return float(np.sqrt(np.mean(frame * frame))) > 0.01


class FakeStt:
    def __init__(self):
        self.calls: list[str] = []

    def _lang(self, x16: np.ndarray, candidates) -> str:
        best, e_best = "", 0.0
        for code in (candidates or TOM.keys()):
            e = _energia(x16, 16000, TOM[code]) if code in TOM else 0.0
            if e > e_best:
                best, e_best = code, e
        return best

    def identify(self, x16, candidates):
        self.calls.append("lid")
        return self._lang(np.asarray(x16, np.float32), candidates)

    def transcribe(self, x16, candidates=None, lang=None):
        self.calls.append("final")
        x16 = np.asarray(x16, np.float32)
        code = lang or self._lang(x16, candidates)
        if float(np.max(np.abs(x16), initial=0.0)) < 0.01 or not code:
            return code, ""
        return code, f"frase em {code} de {len(x16) / 16000:.1f}s"


class FakeGender:
    def detect(self, x16):
        x16 = np.asarray(x16, np.float32)
        base = max(_energia(x16, 16000, f) for f in TOM.values())
        fem = _energia(x16, 16000, TOM_FEM) > 0.2 * base
        return ("F" if fem else "M"), (1.0 if fem else -1.0), (210.0 if fem else 120.0)
