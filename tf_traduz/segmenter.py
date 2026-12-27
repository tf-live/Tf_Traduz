"""Corta o áudio original em trechos de fala (um trecho por frase/pausa).

Usa o detector de fala Silero (via sherpa-onnx) quadro a quadro e aplica a lógica de pausas:
- começa o trecho quando há fala, com um pequeno recuo para não comer o início da palavra;
- fecha na pausa (padrão 0,40 s);
- trecho longo: depois do limite "macio" fecha na primeira micro pausa; no limite "duro" corta ali mesmo.
Todas as posições são amostras absolutas a 16 kHz.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

SR = 16000
HOP = 512          # passo do detector (32 ms)


@dataclass
class SegCfg:
    threshold: float = 0.5
    min_silence: float = 0.40    # pausa que fecha um trecho (s)
    preroll: float = 0.22        # recuo antes do início detectado (s)
    hang: float = 0.12           # sobra depois do fim da fala (s)
    min_speech: float = 0.30     # trecho menor que isso é ruído, descarta (s)
    soft_max: float = 7.0        # depois disso, fecha na primeira micro pausa (s)
    hard_max: float = 12.0       # depois disso, corta de qualquer jeito (s)
    vad_min: float = 0.10        # histerese interna do detector (s)


class Segmenter:
    """Alimente com blocos de 16 kHz; avisa início e fim de cada trecho de fala."""

    def __init__(self, vad_model_path: str, cfg: Optional[SegCfg] = None,
                 on_start: Optional[Callable[[int, int, bool], None]] = None,
                 on_end: Optional[Callable[[int, int, bool], None]] = None,
                 frame_fn: Optional[Callable[[np.ndarray], bool]] = None):
        self.cfg = cfg or SegCfg()
        self.on_start = on_start or (lambda sid, onset, contiguous: None)
        self.on_end = on_end or (lambda sid, end, forced: None)
        if frame_fn is not None:           # para testes: detector falso
            self._is_speech = frame_fn
            self._ctx = 0
            self._vad = None
        else:
            import sherpa_onnx
            c = self.cfg
            self._vad = sherpa_onnx.VadModel.create(sherpa_onnx.VadModelConfig(
                silero_vad=sherpa_onnx.SileroVadModelConfig(
                    model=vad_model_path, threshold=c.threshold, min_silence_duration=c.vad_min,
                    min_speech_duration=c.vad_min, window_size=HOP),
                sample_rate=SR, num_threads=1))
            self._ctx = max(0, int(self._vad.window_size()) - HOP)   # v5: 64 amostras de contexto
            self._is_speech = self._vad.is_speech
        self.reset()

    def reset(self) -> None:
        self.pos = 0                       # amostras já analisadas
        self._tail = np.zeros(self._ctx, dtype=np.float32)
        self._pending = np.zeros(0, dtype=np.float32)
        self._next_id = 1
        self.open_id: Optional[int] = None
        self.open_onset = 0
        self._last_speech_end = 0
        self._sil = 0
        self._last_end = 0
        self.speech_now = False
        if self._vad is not None:
            self._vad.reset()

    # ------------------------------------------------------------------ entrada
    def feed(self, x16: np.ndarray) -> None:
        x = np.asarray(x16, dtype=np.float32)
        if len(self._pending):
            x = np.concatenate([self._pending, x])
        n = (len(x) // HOP) * HOP
        for i in range(0, n, HOP):
            new = x[i:i + HOP]
            frame = np.concatenate([self._tail, new]) if self._ctx else new
            b = bool(self._is_speech(frame))
            if self._ctx:
                self._tail = new[-self._ctx:].copy()
            self._step(b)
        self._pending = x[n:].copy()

    def flush(self) -> None:
        """Fecha o trecho aberto (fim do arquivo ou parada)."""
        if self.open_id is not None:
            self._close(min(self.pos, self._last_speech_end + int(self.cfg.hang * SR)), forced=False)

    # ------------------------------------------------------------------ lógica
    def _step(self, b: bool) -> None:
        c = self.cfg
        start = self.pos
        self.pos += HOP
        end = self.pos
        self.speech_now = b
        if self.open_id is None:
            if b:
                # o detector só confirma depois de vad_min de fala: recua isso mais o preroll
                onset = start - int((c.vad_min + c.preroll) * SR)
                onset = max(onset, self._last_end, 0)
                self._open(onset, contiguous=False)
                self._last_speech_end = end
                self._sil = 0
            return
        if b:
            self._last_speech_end = end
            self._sil = 0
        else:
            self._sil += HOP
        dur = end - self.open_onset
        # o "False" do detector já significa vad_min de silêncio
        need = max(0, int((c.min_silence - c.vad_min) * SR))
        if not b and self._sil >= need:
            self._close(min(end, self._last_speech_end + int(c.hang * SR)), forced=False)
        elif not b and dur >= int(c.soft_max * SR):
            self._close(min(end, self._last_speech_end + int(c.hang * SR)), forced=False)
        elif dur >= int(c.hard_max * SR):
            self._close(end, forced=True)
            if b:   # a fala continua: abre o próximo trecho colado neste
                self._open(end, contiguous=True)
                self._last_speech_end = end
                self._sil = 0

    def _open(self, onset: int, contiguous: bool) -> None:
        self.open_id = self._next_id
        self._next_id += 1
        self.open_onset = onset
        self.on_start(self.open_id, onset, contiguous)

    def _close(self, end: int, forced: bool) -> None:
        sid = self.open_id
        self.open_id = None
        end = max(end, self.open_onset + 1)
        self._last_end = end
        self.on_end(sid, end, forced)
