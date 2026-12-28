"""Que idioma está sendo falado.

O reconhecimento dá um palpite por trecho, e palpite de trecho curto erra. Se cada palpite valesse na hora, os canais
ficariam trocando entre original e tradução. Aqui cada palpite é uma prova, com peso conforme a certeza e o tamanho do
trecho. A mudança só acontece quando as provas pesam mais que a chance de tudo ter continuado igual: uma prova forte muda na
primeira frase, uma fraca precisa de outra que confirme."""
from __future__ import annotations

import math
import threading
from collections import OrderedDict
from typing import Optional

GUARDA = 16                 # trechos cujas provas ainda podem ser trocadas (a escuta do começo dá lugar à da frase inteira)


class Rastro:
    """Acompanha um estado (o idioma) ao longo dos trechos de fala."""

    def __init__(self):
        self._base: dict[str, float] = {}            # chances depois do último trecho já esquecido
        self._trechos: "OrderedDict[int, list]" = OrderedDict()      # trecho -> [chance de continuar igual, prova]
        self._ultimo_fora = -1
        self._lock = threading.Lock()

    def zera(self) -> None:
        with self._lock:
            self._base = {}
            self._trechos.clear()
            self._ultimo_fora = -1

    @staticmethod
    def _passa(p: dict[str, float], fica: float, estados: list[str]) -> dict[str, float]:
        k = len(estados)
        if k == 1:
            return {estados[0]: 1.0}
        tot = sum(p.get(e, 0.0) for e in estados)
        if tot <= 0:
            return {e: 1.0 / k for e in estados}
        return {e: fica * p.get(e, 0.0) / tot + (1 - fica) * (1 - p.get(e, 0.0) / tot) / (k - 1) for e in estados}

    @staticmethod
    def _pesa(p: dict[str, float], prova: dict[str, float]) -> dict[str, float]:
        if not prova:
            return p
        alto = max(prova.get(e, 0.0) for e in p)
        q = {e: v * math.exp(max(-60.0, prova.get(e, 0.0) - alto)) for e, v in p.items()}
        tot = sum(q.values())
        return {e: v / tot for e, v in q.items()} if tot > 0 else p

    def trecho(self, sid: int, fica: float) -> None:
        """Começou um trecho. fica = chance de o estado ser o mesmo do trecho anterior."""
        with self._lock:
            if sid <= self._ultimo_fora or sid in self._trechos:
                return
            self._trechos[sid] = [float(fica), {}]
            while len(self._trechos) > GUARDA:
                velho, (f, prova) = self._trechos.popitem(last=False)
                estados = sorted(set(self._base) | set(prova))
                if estados:
                    self._base = self._pesa(self._passa(self._base, f, estados), prova)
                self._ultimo_fora = velho

    def fica(self, sid: int, chance: float) -> None:
        """Soube-se mais sobre este trecho (quem fala, por exemplo): acerta a chance de ele continuar igual ao anterior."""
        with self._lock:
            if sid in self._trechos:
                self._trechos[sid][0] = float(chance)

    def prova(self, sid: int, pesos: dict[str, float]) -> None:
        """O que a escuta deste trecho diz: logaritmo da chance de cada estado. Substitui a prova anterior do trecho."""
        with self._lock:
            if sid in self._trechos:
                self._trechos[sid][1] = dict(pesos)

    def chances(self, sid: int, estados: list[str], com_prova: bool = True) -> dict[str, float]:
        """Chance de cada estado no trecho sid, com tudo o que se sabe até ele. com_prova=False: antes de ouvi-lo."""
        with self._lock:
            p = dict(self._base)
            for s, (fica, prova) in self._trechos.items():
                if s > sid:
                    break
                p = self._passa(p, fica, estados)
                if s < sid or com_prova:
                    p = self._pesa(p, prova)
            return p if p and set(p) == set(estados) else self._passa(p, 1.0, estados)

    def sabe(self) -> bool:
        """Já houve alguma prova desde a partida?"""
        with self._lock:
            return bool(self._base) or any(prova for _, prova in self._trechos.values())


def continua(pausa_s: float, colado: bool = False, mesma: Optional[bool] = None) -> float:
    """Chance de o idioma ser o mesmo do trecho anterior. mesma = é a mesma pessoa falando? (None = não se sabe)

    Uma pessoa quase nunca muda de idioma no meio da fala; quem muda o idioma de um evento é outra pessoa."""
    if mesma:
        return 0.9995          # "...da Sporting Shooters Association of Australia" soa como inglês, e a pessoa segue em português
    if mesma is False:
        return 0.88
    if colado:
        return 0.995
    return 0.98 if pausa_s < 0.6 else 0.95 if pausa_s < 2.0 else 0.90 if pausa_s < 8.0 else 0.80


def peso_do_trecho(dur_s: float) -> float:
    """Quanto vale o som de um trecho deste tamanho na escolha do idioma (0 a 1)."""
    return max(0.15, min(1.0, 0.1 + 0.4 * dur_s))


def prova_do_idioma(probs: dict[str, float], dur_s: float, apoio: Optional[dict[str, float]] = None) -> dict[str, float]:
    """A prova de um trecho: a chance de cada idioma pelo som e, quando houve dúvida, quanto o texto em cada um convence."""
    e = peso_do_trecho(dur_s)
    fundo = min(apoio.values()) if apoio else 0.0
    return {l: e * math.log(max(1e-5, p)) + (apoio.get(l, fundo) if apoio else 0.0) for l, p in probs.items()}
