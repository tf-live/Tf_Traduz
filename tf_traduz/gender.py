"""Voz masculina ou feminina? E é a mesma pessoa de antes?

Duas escutas do mesmo trecho:
1. um classificador de sons (CED, treinado no AudioSet), que tem as classes "fala masculina" e "fala feminina";
2. a assinatura da voz (CAM++, treinado para reconhecer pessoas): 192 números que mudam pouco na mesma pessoa e muito de
   uma para outra. Dela também sai um palpite de homem ou mulher.

O placar é o logaritmo da chance: -3 quer dizer "20 para 1 que é homem"; perto de zero, dúvida. Os pesos foram aprendidos em
1.230 gravações de 13 idiomas (docs/MEDICOES.md). O tom da voz, que era a medida principal até a 0.1.6, ficou só para mostrar
na tela: errava 1 em cada 3 homens brasileiros, que falam mais agudo e com mais melodia que os de outros idiomas."""
from __future__ import annotations

import logging
import math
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


@dataclass
class Pessoa:
    n: int = 0
    soma: Optional[np.ndarray] = None          # assinaturas somadas, cada uma com o peso do tamanho do trecho
    placar: float = 0.0                        # palpites de homem ou mulher somados
    trechos: int = 0

    def semelhanca(self, a: Optional[np.ndarray]) -> float:
        if a is None or self.soma is None:
            return 0.0
        return float(a @ self.soma) / (float(np.linalg.norm(self.soma)) + 1e-9)

    @property
    def genero(self) -> str:
        return "F" if self.placar > 0 else "M"


def igual_acima_de(dur_s: float) -> float:
    """A partir de que semelhança é a mesma pessoa (medido: trecho curto parece menos com a própria pessoa)."""
    return min(0.50, 0.33 + 0.10 * max(0.0, dur_s - 1.2))


class QuemFala:
    """As pessoas desta conversa. O palpite de homem ou mulher de um trecho pode errar; aqui os palpites da mesma pessoa se
    somam, e a voz da tradução dela não fica trocando no meio da fala."""
    MAX = 16

    def __init__(self):
        self.zera()

    def zera(self) -> None:
        self.pessoas: list[Pessoa] = []
        self.atual: Optional[Pessoa] = None

    def reconhece(self, voz: Voz, dur_s: float) -> tuple[Optional[Pessoa], Optional[bool]]:
        """De quem é esta voz e se é a mesma pessoa do trecho anterior (None = não dá para dizer)."""
        if voz.assinatura is None or self.atual is None or self.atual.soma is None:
            return self.atual, None
        limite, com_a_atual = igual_acima_de(dur_s), self.atual.semelhanca(voz.assinatura)
        outra = max((p for p in self.pessoas if p is not self.atual), key=lambda p: p.semelhanca(voz.assinatura), default=None)
        com_outra = outra.semelhanca(voz.assinatura) if outra is not None else -1.0
        if com_a_atual >= limite and com_a_atual >= com_outra - 0.05:
            return self.atual, True
        if com_outra >= limite - 0.05 and com_outra > com_a_atual + 0.05:
            return outra, False
        if max(com_a_atual, com_outra) < limite - 0.12:
            return None, False                             # ninguém conhecido
        return (outra if com_outra > com_a_atual + 0.05 else self.atual), None

    def soma(self, voz: Voz, dur_s: float) -> Optional[Pessoa]:
        """Guarda este trecho e devolve de quem ele é."""
        p, certeza = self.reconhece(voz, dur_s)
        if p is not None and certeza is None and voz.assinatura is not None and abs(voz.placar) >= 2.5 \
                and abs(p.placar) >= 1.0 and (voz.placar > 0) != (p.placar > 0):
            # a assinatura deixou dúvida, mas a voz é claramente do outro tipo: não é quem parecia
            iguais = [q for q in self.pessoas if (q.placar > 0) == (voz.placar > 0)
                      and q.semelhanca(voz.assinatura) >= igual_acima_de(dur_s) - 0.15]
            p = max(iguais, key=lambda q: q.semelhanca(voz.assinatura), default=None)
        if p is None:
            if self.atual is not None and dur_s < 1.0 and abs(voz.placar) < 2.5:
                return self.atual                          # curto demais para apresentar alguém novo
            p = Pessoa(n=len(self.pessoas) + 1)
            self.pessoas.append(p)
            if len(self.pessoas) > self.MAX:
                self.pessoas.remove(min((q for q in self.pessoas if q is not p), key=lambda q: q.trechos))
        peso = max(0.2, min(1.0, dur_s / 3.0))
        if voz.assinatura is not None:
            p.soma = voz.assinatura * peso if p.soma is None else p.soma + voz.assinatura * peso
        if voz.vale:
            if voz.assinatura is None:                     # sem a assinatura não se sabe se mudou de pessoa: prova forte troca
                p.placar = voz.placar if abs(voz.placar) >= 2.5 else 0.8 * p.placar + 0.7 * voz.placar
            else:
                p.placar = max(-15.0, min(15.0, p.placar + 0.8 * peso * voz.placar))
        p.trechos += 1
        self.atual = p
        return p
