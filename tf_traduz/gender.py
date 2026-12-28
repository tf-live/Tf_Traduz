"""Voz masculina ou feminina? E é a mesma pessoa de antes?

Duas escutas do mesmo trecho:
1. um classificador de sons (CED, treinado no AudioSet), que tem as classes "fala masculina" e "fala feminina";
2. a assinatura da voz (CAM++, treinado para reconhecer pessoas): 192 números que mudam pouco na mesma pessoa e muito de
   uma para outra. Dela também sai um palpite de homem ou mulher.

O placar é o logaritmo da chance: -3 quer dizer "20 para 1 que é homem"; perto de zero, dúvida. Os pesos foram aprendidos em
1.230 gravações de 13 idiomas e em 63 vozes geradas (docs/MEDICOES.md). O tom da voz, que era a medida principal até a
0.1.6, ficou só para mostrar na tela: errava 1 em cada 3 homens brasileiros, que falam mais agudo e com mais melodia que os de outros idiomas."""
from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from .dsp import median_f0
from .paths import resource_path

log = logging.getLogger("tf_traduz.gender")

ASSINATURA = "voz/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
PESOS = "packaging/voz_genero.npz"
F0_MEIO = 165.0
IDX_MASC, IDX_FEM = 1, 2


@dataclass
class Voz:
    """O que se ouviu da voz num trecho."""
    placar: float = 0.0                        # negativo = homem, positivo = mulher
    f0: float = 0.0
    assinatura: Optional[np.ndarray] = None    # de tamanho 1; None = trecho curto demais ou modelo não instalado
    vale: bool = True                          # houve voz para medir?


class GenderDetector:
    def __init__(self, tagger_dir: Optional[str | Path] = None, assinatura: Optional[str | Path] = None):
        self._tagger = self._quem = None
        d = Path(tagger_dir) if tagger_dir else None
        if d and (d / "model.int8.onnx").exists() and (d / "class_labels_indices.csv").exists():
            import sherpa_onnx
            self._tagger = sherpa_onnx.AudioTagging(sherpa_onnx.AudioTaggingConfig(
                model=sherpa_onnx.AudioTaggingModelConfig(ced=str(d / "model.int8.onnx"), num_threads=1),
                labels=str(d / "class_labels_indices.csv"), top_k=527))
        if assinatura and Path(assinatura).exists():
            import sherpa_onnx
            p = np.load(resource_path(PESOS))
            self._w, self._b, self._ced = p["w"], float(p["b"]), float(p["ced"])
            self._quem = sherpa_onnx.SpeakerEmbeddingExtractor(
                sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(assinatura), num_threads=1))

    def _sons(self, x16: np.ndarray) -> Optional[float]:
        if self._tagger is None or len(x16) < 8000:
            return None
        s = self._tagger.create_stream()
        s.accept_waveform(16000, x16[: 16000 * 6])
        p = {e.index: e.prob for e in self._tagger.compute(s, 527)}
        return max(-1.5, min(1.5, 0.5 * math.log((p.get(IDX_FEM, 0.0) + 0.01) / (p.get(IDX_MASC, 0.0) + 0.01))))

    def assinatura(self, x16: np.ndarray) -> Optional[np.ndarray]:
        if self._quem is None or len(x16) < 11200:            # menos de 0,7 s não identifica ninguém
            return None
        s = self._quem.create_stream()
        s.accept_waveform(16000, x16)
        s.input_finished()
        v = np.asarray(self._quem.compute(s), dtype=np.float32)
        n = float(np.linalg.norm(v))
        return v / n if n > 0 else None

    def ouve(self, x16: np.ndarray, ass: Optional[np.ndarray] = None) -> Voz:
        """ass = a assinatura deste trecho, se já foi calculada."""
        x16 = np.asarray(x16, dtype=np.float32)
        f0, n = median_f0(x16)
        sons, ass = self._sons(x16), self.assinatura(x16) if ass is None else ass
        if sons is not None and ass is not None:
            return Voz(float(ass @ self._w) + self._b + self._ced * sons, f0, ass)
        tom = max(-1.5, min(1.5, (f0 - F0_MEIO) / 40.0)) if n >= 12 and f0 > 0 else None
        if sons is not None:
            return Voz(2.5 * sons + 0.3 * (tom or 0.0), f0, ass)
        return Voz(1.5 * tom, f0, ass) if tom is not None else Voz(0.0, f0, ass, vale=False)

    def detect(self, x16: np.ndarray) -> tuple[Optional[str], float, float]:
        """Um trecho só, sem memória: (genero 'M'/'F'/None, placar, tom em Hz)."""
        v = self.ouve(x16)
        return (None if not v.vale else "F" if v.placar > 0 else "M"), v.placar, v.f0


def chance_de_ser(semelhanca: float, dur_s: float) -> float:
    """Chance de duas assinaturas serem da mesma pessoa. dur_s = a duração do menor dos dois trechos.

    Medido em 2.310 trechos de gente de verdade: a mesma pessoa dá semelhança de 0,56 com 1 s de voz e 0,89 com 3 s; pessoas
    diferentes dão 0,1, e 1 em cada 100 passa de 0,33 a 0,39."""
    meio = 0.34 + 0.055 * (min(3.0, max(1.0, dur_s)) - 1.0)
    return 1.0 / (1.0 + math.exp(-(semelhanca - meio) / 0.03))


@dataclass
class Pessoa:
    n: int = 0
    soma: Optional[np.ndarray] = None          # assinaturas somadas, cada uma com o peso do tamanho do trecho
    placar: float = 0.0                        # palpites de homem ou mulher somados
    trechos: int = 0
    dur: float = 0.0                           # segundos de voz já guardados

    def semelhanca(self, a: Optional[np.ndarray]) -> float:
        if a is None or self.soma is None:
            return 0.0
        return float(a @ self.soma) / (float(np.linalg.norm(self.soma)) + 1e-9)

    def chance(self, a: Optional[np.ndarray], dur_s: float) -> float:
        """Chance de a voz deste trecho ser desta pessoa."""
        return chance_de_ser(self.semelhanca(a), min(dur_s, self.dur))

    @property
    def genero(self) -> str:
        return "F" if self.placar > 0 else "M"


class QuemFala:
    """As pessoas desta conversa. O palpite de homem ou mulher de um trecho pode errar; aqui os palpites da mesma pessoa se
    somam, e a voz da tradução dela não fica trocando no meio da fala."""
    MAX = 16

    def __init__(self):
        self._lock = threading.RLock()
        self.zera()

    def zera(self) -> None:
        with self._lock:
            self.pessoas: list[Pessoa] = []
            self.atual: Optional[Pessoa] = None
            self.certeza = 0.0                             # de ser mesmo a `atual` no último trecho guardado
            self._n = 0

    def reconhece(self, voz: Voz, dur_s: float) -> tuple[Optional[Pessoa], float, Optional[float]]:
        """(de quem é esta voz, chance de ser mesmo essa pessoa, chance de ser quem falou o trecho anterior).

        Ninguém conhecido: (None, 0, chance). Sem como comparar: (a pessoa de antes, 0, None)."""
        with self._lock:
            return self._reconhece(voz, dur_s)

    def _reconhece(self, voz: Voz, dur_s: float) -> tuple[Optional[Pessoa], float, Optional[float]]:
        if voz.assinatura is None or self.atual is None or self.atual.soma is None:
            return self.atual, 0.0, None
        mesma = self.atual.chance(voz.assinatura, dur_s)
        outra = max((p for p in self.pessoas if p is not self.atual), key=lambda p: p.semelhanca(voz.assinatura), default=None)
        p, chance = self.atual, mesma
        if outra is not None and outra.semelhanca(voz.assinatura) > self.atual.semelhanca(voz.assinatura) + 0.05:
            p, chance = outra, outra.chance(voz.assinatura, dur_s)
            mesma = min(mesma, 1.0 - chance)
        return (p, chance, mesma) if chance >= 0.1 else (None, 0.0, mesma)

    def soma(self, voz: Voz, dur_s: float) -> Optional[Pessoa]:
        """Guarda este trecho e devolve de quem ele é."""
        with self._lock:
            return self._soma(voz, dur_s)

    def _soma(self, voz: Voz, dur_s: float) -> Optional[Pessoa]:
        p, chance, _ = self._reconhece(voz, dur_s)
        duvida = voz.assinatura is not None and p is not None and p.soma is not None and chance < 0.5
        if duvida and abs(voz.placar) >= 2.5 and abs(p.placar) >= 1.0 and (voz.placar > 0) != (p.placar > 0):
            # a assinatura deixou dúvida, mas a voz é claramente do outro tipo: não é quem parecia
            iguais = [q for q in self.pessoas if (q.placar > 0) == (voz.placar > 0)
                      and q.chance(voz.assinatura, dur_s) >= 0.1]
            p = max(iguais, key=lambda q: q.semelhanca(voz.assinatura), default=None)
        if p is None:
            if self.atual is not None and dur_s < 1.0 and abs(voz.placar) < 2.5:
                self.certeza = 0.0
                return self.atual                          # curto demais para apresentar alguém novo
            chance = 1.0
            self._n += 1
            p = Pessoa(n=self._n)
            self.pessoas.append(p)
            if len(self.pessoas) > self.MAX:
                self.pessoas.remove(min((q for q in self.pessoas if q is not p), key=lambda q: q.trechos))
        elif duvida:
            self.atual, self.certeza = p, chance           # não mistura no retrato dela uma voz que pode ser de outro
            return p
        peso = max(0.2, min(1.0, dur_s / 3.0))
        if voz.assinatura is not None:
            p.soma = voz.assinatura * peso if p.soma is None else p.soma + voz.assinatura * peso
            p.dur += dur_s
        if voz.vale:
            if voz.assinatura is None:                     # sem a assinatura não se sabe se mudou de pessoa: prova forte troca
                p.placar = voz.placar if abs(voz.placar) >= 2.5 else 0.8 * p.placar + 0.7 * voz.placar
            else:
                p.placar = max(-15.0, min(15.0, p.placar + 0.8 * peso * voz.placar))
        p.trechos += 1
        self.atual, self.certeza = p, chance
        return p
