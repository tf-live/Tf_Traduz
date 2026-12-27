"""Entradas e saídas de áudio (PortAudio, via sounddevice).

No Windows o programa usa WASAPI em modo compartilhado, que é o que o Virtual Audio Cable (VAC)
recomenda para compatibilidade: vários programas podem tocar e gravar no mesmo cabo, e o Windows
converte o formato se for preciso. Cada dispositivo é aberto na taxa em que o Windows o configurou;
o programa converte de/para 48 kHz por conta própria (com qualidade melhor que a conversão do cabo).
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

from .dsp import SR, StreamResampler, resample

log = logging.getLogger("tf_traduz.audio")

_sd = None


def sd(asio: bool = False):
    """Carrega o sounddevice só quando precisa (e liga o ASIO antes, se pedido)."""
    global _sd
    if _sd is None:
        if asio:
            os.environ["SD_ENABLE_ASIO"] = "1"
        import sounddevice
        _sd = sounddevice
    return _sd


@dataclass
class Dev:
    index: int
    name: str
    api: str
    n_in: int
    n_out: int
    sr: int

    @property
    def is_vac(self) -> bool:
        n = self.name.lower()
        return "virtual audio cable" in n or "virtual cable" in n

    @property
    def label(self) -> str:
        return self.name if self.api in ("Windows WASAPI", "") else f"{self.name} [{self.api.replace('Windows ', '')}]"


def list_devices(kind: str) -> list[Dev]:
    """Dispositivos de 'input' ou 'output'. No Windows: WASAPI (e ASIO, se ligado)."""
    try:
        s = sd()
        apis = s.query_hostapis()
        devs = s.query_devices()
    except Exception:  # noqa: BLE001
        log.exception("não consegui listar os dispositivos de áudio")
        return []
    out: list[Dev] = []
    for i, d in enumerate(devs):
        api = apis[d["hostapi"]]["name"] if d["hostapi"] < len(apis) else ""
        if sys.platform == "win32" and api not in ("Windows WASAPI", "ASIO"):
            continue
        n_in, n_out = int(d["max_input_channels"]), int(d["max_output_channels"])
        if (kind == "input" and n_in < 1) or (kind == "output" and n_out < 1):
            continue
        out.append(Dev(i, str(d["name"]), api, n_in, n_out, int(round(d["default_samplerate"] or SR))))
    return out


def refresh() -> None:
    """Reenumera os dispositivos (depois de plugar/criar um cabo novo)."""
    try:
        s = sd()
        s._terminate()
        s._initialize()
    except Exception:  # noqa: BLE001
        log.exception("falha ao reenumerar dispositivos")


def find(label: str, kind: str) -> Optional[Dev]:
    if not label:
        return None
    devs = list_devices(kind)
    for d in devs:
        if d.label == label:
            return d
    for d in devs:
        if d.name == label:
            return d
    return None


def parse_channels(sel: str, n_avail: int) -> list[int]:
    """'LR' -> [0,1]; '1' -> [0]; '3-4' ou '3+4' -> [2,3]. Canais que não existem são ignorados."""
    sel = (sel or "LR").strip().upper()
    if sel in ("LR", "L+R", "ESTÉREO", "ESTEREO"):
        idx = [0, 1]
    else:
        idx = []
        for part in sel.replace("-", "+").split("+"):
            part = part.strip()
            if part.isdigit():
                idx.append(int(part) - 1)
    idx = [i for i in idx if 0 <= i < n_avail]
    return idx or [0]


class InputStream:
    """Entrada do Original: entrega blocos mono a 48 kHz."""

    def __init__(self, dev: Dev, ch_sel: str, on_block: Callable[[np.ndarray], None]):
        self.dev = dev
        self.on_block = on_block
        self.nch = max(1, dev.n_in)
        self.sel = parse_channels(ch_sel, self.nch)
        self.rs = StreamResampler(dev.sr, SR)
        self.stream = None
        self.overflows = 0
        self.errors = 0

    def _cb(self, indata, frames, t, status) -> None:
        if status and status.input_overflow:
            self.overflows += 1
        try:
            x = indata[:, self.sel]
            mono = x[:, 0] if x.shape[1] == 1 else x.mean(axis=1)
            self.on_block(self.rs.process(np.ascontiguousarray(mono, dtype=np.float32)))
        except Exception:  # noqa: BLE001  (um erro aqui não pode derrubar a entrada)
            self.errors += 1
            if self.errors <= 3:
                log.exception("erro na entrada %s", self.dev.name)

    def start(self) -> None:
        s = sd()
        self.stream = s.InputStream(device=self.dev.index, samplerate=self.dev.sr, channels=self.nch,
                                    dtype="float32", latency="high", callback=self._cb)
        self.stream.start()

    def stop(self) -> None:
        st, self.stream = self.stream, None
        if st is not None:
            try:
                st.stop()
                st.close()
            except Exception:  # noqa: BLE001
                log.exception("erro ao fechar a entrada")

    def active(self) -> bool:
        return bool(self.stream is not None and self.stream.active)


class OutputStream:
    """Saída de um canal de idioma: puxa o áudio do canal (48 kHz) e entrega na taxa do dispositivo."""

    def __init__(self, dev: Dev, ch_sel: str, render: Callable[[int], np.ndarray]):
        self.dev = dev
        self.render = render
        self.nch = max(1, dev.n_out)
        self.sel = parse_channels(ch_sel, self.nch)
        self.rs = StreamResampler(SR, dev.sr)
        self._fifo = np.zeros(0, dtype=np.float32)
        self.stream = None
        self.underflows = 0
        self.errors = 0

    def _cb(self, outdata, frames, t, status) -> None:
        if status and status.output_underflow:
            self.underflows += 1
        try:
            while len(self._fifo) < frames:
                blk = self.rs.process(self.render(480))
                self._fifo = np.concatenate([self._fifo, blk])
            mono = self._fifo[:frames]
            self._fifo = self._fifo[frames:]
            outdata.fill(0.0)
            for c in self.sel:
                outdata[:, c] = mono
        except Exception:  # noqa: BLE001
            outdata.fill(0.0)
            self.errors += 1
            if self.errors <= 3:
                log.exception("erro na saída %s", self.dev.name)

    def start(self) -> None:
        s = sd()
        self.stream = s.OutputStream(device=self.dev.index, samplerate=self.dev.sr, channels=self.nch,
                                     dtype="float32", latency="high", callback=self._cb)
        self.stream.start()

    def stop(self) -> None:
        st, self.stream = self.stream, None
        if st is not None:
            try:
                st.stop()
                st.close()
            except Exception:  # noqa: BLE001
                log.exception("erro ao fechar a saída")

    def active(self) -> bool:
        return bool(self.stream is not None and self.stream.active)


class NullOutput(threading.Thread):
    """Canal sem dispositivo: consome o áudio no ritmo do relógio, para a fila não crescer
    e para as luzes e medidores continuarem funcionando."""

    def __init__(self, render: Callable[[int], np.ndarray]):
        super().__init__(daemon=True, name="saida-nula")
        self.render = render
        self._halt = threading.Event()

    def run(self) -> None:
        t0 = time.perf_counter()
        n = 0
        while not self._halt.is_set():
            try:
                self.render(960)
            except Exception:  # noqa: BLE001
                log.exception("erro na saída nula")
            n += 960
            wait = t0 + n / SR - time.perf_counter()
            if wait > 0:
                self._halt.wait(wait)
            elif wait < -1.0:          # ficou muito para trás: realinha
                t0 = time.perf_counter()
                n = 0

    def stop(self) -> None:
        self._halt.set()

    def active(self) -> bool:
        return self.is_alive()


def load_audio_file(path: str) -> np.ndarray:
    """Lê WAV/FLAC/OGG/MP3 e devolve mono 48 kHz."""
    import soundfile as sf
    x, sr = sf.read(path, dtype="float32", always_2d=True)
    return resample(np.ascontiguousarray(x.mean(axis=1)), int(sr), SR)


class FileSource(threading.Thread):
    """Modo teste: toca um arquivo como se fosse a entrada do Original, no ritmo do relógio."""

    def __init__(self, x48: np.ndarray, on_block: Callable[[np.ndarray], None], loop: bool = False,
                 on_done: Optional[Callable[[], None]] = None):
        super().__init__(daemon=True, name="arquivo-teste")
        self.x = x48
        self.on_block = on_block
        self.loop = loop
        self.on_done = on_done
        self._halt = threading.Event()
        self.pos = 0

    def run(self) -> None:
        t0 = time.perf_counter()
        sent = 0
        blk = 960
        tail = int(8 * SR)             # depois do arquivo, 8 s de silêncio para a tradução terminar
        total = len(self.x) + tail
        while not self._halt.is_set():
            if self.pos >= total:
                if not self.loop:
                    break
                self.pos = 0
            b = self.x[self.pos:self.pos + blk]
            if len(b) < blk:
                b = np.concatenate([b, np.zeros(blk - len(b), np.float32)])
            self.on_block(b)
            self.pos += blk
            sent += blk
            wait = t0 + sent / SR - time.perf_counter()
            if wait > 0:
                self._halt.wait(wait)
        if self.on_done and not self._halt.is_set():
            self.on_done()

    def stop(self) -> None:
        self._halt.set()

    def active(self) -> bool:
        return self.is_alive()
