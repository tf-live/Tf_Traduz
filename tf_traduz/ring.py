"""Memória circular do áudio original (48 kHz mono), endereçada por posição absoluta de amostra."""
from __future__ import annotations

import threading

import numpy as np


class Ring:
    def __init__(self, seconds: float = 120.0, sr: int = 48000):
        self.sr = sr
        self.n = int(seconds * sr)
        self._buf = np.zeros(self.n, dtype=np.float32)
        self._w = 0  # posição absoluta da próxima amostra a gravar
        self._lock = threading.Lock()

    @property
    def write_pos(self) -> int:
        return self._w

    def write(self, x: np.ndarray) -> int:
        x = np.asarray(x, dtype=np.float32)
        k = len(x)
        if k == 0:
            return self._w
        if k >= self.n:
            x = x[-self.n:]
            skip = k - self.n
        else:
            skip = 0
        with self._lock:
            start = (self._w + skip) % self.n
            m = len(x)
            first = min(m, self.n - start)
            self._buf[start:start + first] = x[:first]
            if first < m:
                self._buf[: m - first] = x[first:]
            self._w += k
            return self._w

    def read(self, pos: int, k: int) -> np.ndarray:
        """Lê k amostras a partir da posição absoluta pos. Fora do que existe, devolve zeros."""
        out = np.zeros(k, dtype=np.float32)
        if k <= 0:
            return out
        with self._lock:
            w = self._w
            lo = max(pos, w - self.n, 0)
            hi = min(pos + k, w)
            if hi <= lo:
                return out
            m = hi - lo
            start = lo % self.n
            first = min(m, self.n - start)
            dst = lo - pos
            out[dst:dst + first] = self._buf[start:start + first]
            if first < m:
                out[dst + first:dst + m] = self._buf[: m - first]
        return out
