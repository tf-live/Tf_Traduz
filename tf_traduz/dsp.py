"""Processamento de sinal: reamostragem, tom da voz (F0), níveis, limitador e acabamento da fala gerada."""
from __future__ import annotations

import numpy as np
import soxr

SR = 48000      # taxa interna do programa (mono, float32)
SR_ANA = 16000  # taxa das análises (detector de fala, reconhecimento)


def resample(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if sr_in == sr_out or len(x) == 0:
        return x
    return soxr.resample(x, sr_in, sr_out, quality="HQ").astype(np.float32, copy=False)


class StreamResampler:
    """Reamostrador contínuo (para blocos que chegam em tempo real). Com canais=2, blocos (n, 2)."""

    def __init__(self, sr_in: int, sr_out: int, canais: int = 1):
        self.sr_in, self.sr_out = int(sr_in), int(sr_out)
        self._rs = None if sr_in == sr_out else soxr.ResampleStream(sr_in, sr_out, canais, dtype="float32", quality="HQ")

    def process(self, x: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=np.float32)
        if self._rs is None:
            return x
        return self._rs.resample_chunk(x, last=False)


def db(x: float) -> float:
    return 20.0 * float(np.log10(max(float(x), 1e-9)))


def from_db(v: float) -> float:
    return float(10.0 ** (v / 20.0))


def peak(x: np.ndarray) -> float:
    return float(np.max(np.abs(x))) if len(x) else 0.0


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if len(x) else 0.0


def soft_limit(x: np.ndarray, ceiling: float = 0.89) -> np.ndarray:
    """Limitador suave: abaixo de 70% do teto não mexe; acima, curva em vez de cortar reto."""
    knee = 0.7 * ceiling
    ax = np.abs(x)
    if not len(x) or float(ax.max()) <= knee:
        return x
    over = ax > knee
    y = x.copy()
    span = ceiling - knee
    y[over] = np.sign(x[over]) * (knee + span * np.tanh((ax[over] - knee) / span))
    return y


def fade(x: np.ndarray, sr: int = SR, ms_in: float = 8.0, ms_out: float = 12.0) -> np.ndarray:
    x = x.copy()
    n_in = min(len(x) // 2, int(sr * ms_in / 1000))
    n_out = min(len(x) // 2, int(sr * ms_out / 1000))
    if n_in > 0:
        x[:n_in] *= np.linspace(0.0, 1.0, n_in, dtype=np.float32)
    if n_out > 0:
        x[-n_out:] *= np.linspace(1.0, 0.0, n_out, dtype=np.float32)
    return x


def trim_silence(x: np.ndarray, sr: int, thr_db: float = -42.0, pad_ms: float = 40.0) -> np.ndarray:
    """Tira o silêncio do começo e do fim da fala gerada (a voz Supertonic traz ~0,6 s de cada lado)."""
    if not len(x):
        return x
    win = max(1, int(sr * 0.01))
    n = len(x) // win
    if n < 3:
        return x
    env = np.sqrt(np.mean(np.square(x[: n * win].reshape(n, win)), axis=1))
    thr = from_db(thr_db) * max(float(env.max()), 1e-6)
    idx = np.flatnonzero(env > thr)
    if not len(idx):
        return x
    pad = int(sr * pad_ms / 1000)
    a = max(0, idx[0] * win - pad)
    b = min(len(x), (idx[-1] + 1) * win + pad)
    return x[a:b]


def speech_level(x: np.ndarray, sr: int) -> float:
    """Nível RMS só dos trechos com fala (ignora pausas), para igualar volumes."""
    win = max(1, int(sr * 0.02))
    n = len(x) // win
    if n < 2:
        return rms(x)
    env = np.sqrt(np.mean(np.square(x[: n * win].reshape(n, win), dtype=np.float64), axis=1))
    top = float(env.max())
    if top <= 1e-7:
        return 0.0
    act = env[env > 0.1 * top]
    return float(np.sqrt(np.mean(np.square(act)))) if len(act) else 0.0


def aperta_pausas(x: np.ndarray, sr: int, maximo_s: float = 0.09) -> np.ndarray:
    """Encurta as pausas do meio da fala gerada (as das vírgulas) até o máximo dado. O corte é dentro do silêncio."""
    n = max(1, int(0.01 * sr))
    m = len(x) // n
    if m < 30:
        return x
    r = np.sqrt(np.mean(x[: m * n].reshape(m, n).astype(np.float64) ** 2, axis=1))
    calado = r < max(1e-4, 0.04 * float(np.percentile(r, 95)))
    k = max(2, int(round(maximo_s / 0.01)))
    partes, ini, j = [], 0, 0
    while j < m:
        if not calado[j]:
            j += 1
            continue
        f = j
        while f < m and calado[f]:
            f += 1
        if f - j > k and j > 0 and f < m:        # pausa comprida no meio: ficam só o começo e o fim dela
            partes.append(x[ini: (j + k // 2) * n])
            ini = (f - (k - k // 2)) * n
        j = f
    if not partes:
        return x
    out = partes[0]
    for p in partes[1:] + [x[ini:]]:
        c = min(n // 2, len(out), len(p))
        rampa = np.linspace(0.0, 1.0, c, dtype=np.float32)
        out = np.concatenate([out[: len(out) - c], out[len(out) - c:] * (1.0 - rampa) + p[:c] * rampa, p[c:]])
    return out


def finish_tts(x: np.ndarray, sr: int, target_rms: float, aperta: bool = False) -> np.ndarray:
    """Acabamento da fala gerada: corta silêncio, leva a 48 kHz, iguala o volume e põe fades."""
    x = trim_silence(np.asarray(x, dtype=np.float32), sr)
    if aperta:
        x = aperta_pausas(x, sr)
    x = resample(x, sr, SR)
    lvl = speech_level(x, SR)
    if lvl > 1e-6:
        gain = target_rms / lvl
        pk = peak(x) * gain
        if pk > 0.89:  # pico até -1 dBFS
            gain *= 0.89 / pk
        x = x * np.float32(gain)
    return fade(x.astype(np.float32, copy=False))


# ---------------------------------------------------------------- tom da voz (F0)

def f0_track(x: np.ndarray, sr: int = SR_ANA, fmin: float = 65.0, fmax: float = 400.0,
             frame_ms: float = 40.0, hop_ms: float = 10.0) -> tuple[np.ndarray, float]:
    """Tom fundamental por quadro com voz. Autocorrelação com guarda contra erro de oitava.

    Devolve (f0 em Hz dos quadros com voz, fração de quadros com voz).
    """
    x = np.asarray(x, dtype=np.float32)
    n = int(sr * frame_ms / 1000)
    hop = int(sr * hop_ms / 1000)
    if len(x) < n + hop:
        return np.zeros(0, np.float32), 0.0
    nfr = 1 + (len(x) - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(nfr)[:, None]
    fr = x[idx]
    fr = fr - fr.mean(axis=1, keepdims=True)
    level = np.sqrt(np.mean(fr * fr, axis=1) + 1e-12)
    win = np.hanning(n).astype(np.float32)
    nfft = 1 << int(np.ceil(np.log2(2 * n)))
    spec = np.fft.rfft(fr * win, nfft, axis=1)
    ac = np.fft.irfft(spec.real ** 2 + spec.imag ** 2, nfft, axis=1)[:, :n]
    wac = np.fft.irfft(np.abs(np.fft.rfft(win, nfft)) ** 2, nfft)[:n]
    ac = ac / (wac[None, :] + 1e-9)
    ac = ac / (ac[:, :1] + 1e-12)
    lo = int(sr / fmax)
    hi = min(int(sr / fmin), n - 1)
    seg = ac[:, lo:hi]
    pk = seg.max(axis=1)
    strong = seg >= (0.88 * pk[:, None])
    first = strong.argmax(axis=1)
    lag = np.empty(nfr, dtype=np.int64)
    width = seg.shape[1]
    for i in range(nfr):
        j = int(first[i])
        s = seg[i]
        while j + 1 < width and s[j + 1] > s[j]:
            j += 1
        lag[i] = j + lo
    thr = max(0.004, 0.08 * float(np.percentile(level, 95)))
    voiced = (pk > 0.55) & (level > thr)
    f0 = (sr / lag[voiced]).astype(np.float32)
    return f0, float(voiced.mean())


def median_f0(x: np.ndarray, sr: int = SR_ANA) -> tuple[float, int]:
    f0, _ = f0_track(x, sr)
    if len(f0) < 12:
        return 0.0, len(f0)
    return float(np.median(f0)), len(f0)
