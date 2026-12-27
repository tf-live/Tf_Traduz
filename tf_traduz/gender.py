"""Voz masculina ou feminina? Junta duas medidas:

1. o tom da voz (F0): homem costuma ficar em 85-155 Hz, mulher em 165-255 Hz;
2. um classificador de sons (CED, treinado no AudioSet) que tem as classes
   "fala masculina" e "fala feminina" — ajuda nas vozes de tom intermediário.

A resposta é um placar de -1,5 (homem) a +1,5 (mulher). Perto de zero = dúvida:
nesse caso o programa mantém a voz que já vinha usando para aquele palestrante.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Optional

import numpy as np

from .dsp import median_f0

F0_MEIO = 165.0
IDX_MASC, IDX_FEM, IDX_FALA, IDX_MUSICA = 1, 2, 0, 137


class GenderDetector:
    def __init__(self, tagger_dir: Optional[str | Path] = None):
        self._tagger = None
        if tagger_dir:
            d = Path(tagger_dir)
            model = d / "model.int8.onnx"
            labels = d / "class_labels_indices.csv"
            if model.exists() and labels.exists():
                import sherpa_onnx
                cfg = sherpa_onnx.AudioTaggingConfig(
                    model=sherpa_onnx.AudioTaggingModelConfig(ced=str(model), num_threads=1),
                    labels=str(labels), top_k=527)
                self._tagger = sherpa_onnx.AudioTagging(cfg)

    def _tag(self, x16: np.ndarray) -> Optional[tuple[float, float]]:
        if self._tagger is None or len(x16) < 8000:
            return None
        s = self._tagger.create_stream()
        s.accept_waveform(16000, x16[: 16000 * 6])
        probs = {e.index: e.prob for e in self._tagger.compute(s, 527)}
        return float(probs.get(IDX_MASC, 0.0)), float(probs.get(IDX_FEM, 0.0))

    def detect(self, x16: np.ndarray) -> tuple[Optional[str], float, float]:
        """Devolve (genero 'M'/'F'/None, placar, f0 mediano em Hz)."""
        x16 = np.asarray(x16, dtype=np.float32)
        f0, n = median_f0(x16)
        termos = []
        pesos = []
        if n >= 12 and f0 > 0:
            termos.append(max(-1.5, min(1.5, (f0 - F0_MEIO) / 40.0)))
            pesos.append(0.6)
        tag = self._tag(x16)
        if tag is not None:
            pm, pf = tag
            termos.append(max(-1.5, min(1.5, 0.5 * math.log((pf + 0.01) / (pm + 0.01)))))
            pesos.append(0.4)
        if not termos:
            return None, 0.0, f0
        placar = sum(t * p for t, p in zip(termos, pesos)) / sum(pesos)
        return ("F" if placar > 0 else "M"), float(placar), f0
