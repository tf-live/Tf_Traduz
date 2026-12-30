"""Peças de mentira para testar a lógica sem modelos: a "fala" é um tom cujo tom-base diz o idioma
e um segundo tom diz se a voz é feminina."""
from __future__ import annotations

import numpy as np

from .dsp import SR
from .gender import Voz
from .stt import Ouvida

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
    onde, nome, ms_prova = "gpu", "", 0.0

    def __init__(self):
        self.calls: list[str] = []

    def alive(self) -> bool:
        return True

    def stop(self) -> None:
        pass

    def _probs(self, x16: np.ndarray, candidates) -> dict[str, float]:
        e = {c: (_energia(x16, 16000, TOM[c]) if c in TOM else 0.0) + 1e-3 for c in (candidates or TOM.keys())}
        tot = sum(e.values())
        return {c: v / tot for c, v in e.items()}

    @staticmethod
    def _apoio(p, antes, n) -> dict[str, float]:
        """Som e memória discordam: o de verdade escreve o trecho nos dois idiomas, e o errado convence pouco."""
        if not antes or n < 1.4 * 16000:
            return {}
        esperado, ouvido = max(antes, key=antes.get), max(p, key=p.get)
        return {} if esperado == ouvido else {esperado: -6.0, ouvido: -1.0}

    def identify(self, x16, candidates, antes=None, vale=1.0):
        self.calls.append("lid")
        p = self._probs(np.asarray(x16, np.float32), candidates)
        return Ouvida(max(p, key=p.get), "", p, self._apoio(p, antes, len(x16)))

    def transcribe(self, x16, candidates=None, antes=None, vale=1.0, contexto="", lang=""):
        self.calls.append("final")
        x16 = np.asarray(x16, np.float32)
        p = self._probs(x16, candidates)
        code = lang or max(p, key=p.get)
        if float(np.max(np.abs(x16), initial=0.0)) < 0.01:
            return Ouvida(code, "", p)
        return Ouvida(code, f"frase em {code} de {len(x16) / 16000:.1f}s.", p, self._apoio(p, antes, len(x16)))


class FakeGender:
    """Duas pessoas: o homem (sem o tom agudo) e a mulher (com ele)."""

    def _fem(self, x16) -> bool:
        x16 = np.asarray(x16, np.float32)
        return _energia(x16, 16000, TOM_FEM) > 0.2 * max(_energia(x16, 16000, f) for f in TOM.values())

    def assinatura(self, x16):
        return np.array([0.0, 1.0] if self._fem(x16) else [1.0, 0.0], np.float32)

    def ouve(self, x16, ass=None):
        fem = self._fem(x16)
        return Voz(4.0 if fem else -4.0, 210.0 if fem else 120.0, self.assinatura(x16) if ass is None else ass)

    def detect(self, x16):
        v = self.ouve(x16)
        return ("F" if v.placar > 0 else "M"), v.placar, v.f0
