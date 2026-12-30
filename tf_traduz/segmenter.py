"""Corta o áudio original em trechos de fala.

Usa o detector de fala Silero (via sherpa-onnx) quadro a quadro e aplica a lógica de pausas:
- começa o trecho quando há fala, com um pequeno recuo para não comer o início da palavra;
- fecha na pausa. Trecho curto pede uma pausa de verdade (padrão 0,40 s); quanto mais ele cresce, menor a pausa que basta:
  a tradução só começa quando o trecho fecha, e trecho comprido é atraso para quem ouve;
- quem fala sem pausa nenhuma é cortado no limite duro: numa pausa curtinha, se houve uma no último segundo; senão, no ponto mais
  baixo dele, que pode cair no meio de uma palavra (quem conserta o texto é a emenda.py).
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
    min_silence: float = 0.40    # pausa que fecha um trecho curto (s)
    preroll: float = 0.30        # recuo antes do início detectado (s)
    hang: float = 0.12           # sobra depois do fim da fala (s)
    min_speech: float = 0.30     # trecho menor que isso é ruído, descarta (s)
    medio: float = 1.6           # daqui em diante basta uma pausa menor (s)
    longo: float = 2.8           # daqui em diante, uma respirada curta (s)
    demais: float = 4.0          # e daqui em diante, qualquer micro pausa (s)
    hard_max: float = 5.0        # limite duro: corta de qualquer jeito (s)
    busca: float = 1.4           # onde procurar o ponto mais baixo, para trás do limite duro (s)
    depois: float = 0.3          # e quanto de fala tem de sobrar depois do corte: com ela o motor confere a última palavra (s)
    calado: float = 0.003        # volume de uma pausa, comparado ao da fala: 25 dB abaixo
    vad_min: float = 0.10        # histerese interna do detector (s)

    def pausa(self, dur_s: float) -> float:
        """Que silêncio fecha um trecho deste tamanho (s). Abaixo de 0,15 s já se confunde com o som mudo de um P ou de um T
        no meio da palavra: só vale quando o trecho está ficando comprido demais."""
        m = self.min_silence
        if dur_s < self.medio:
            return m
        return max(self.vad_min, 0.55 * m if dur_s < self.longo else 0.4 * m if dur_s < self.demais else 0.0)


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
        self._niveis: list[float] = []     # volume de cada passo do trecho aberto, para achar onde cortar
        self.pausa_antes = 99.0            # silêncio antes do trecho que acabou de abrir (s)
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
            self._niveis.append(float(np.dot(new, new)))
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
            del self._niveis[:-64]
            if b:
                # o detector só confirma depois de vad_min de fala: recua isso mais o preroll
                fala = start - int(c.vad_min * SR)
                self.pausa_antes = max(0.0, (fala - self._last_speech_end) / SR) if self._next_id > 1 else 99.0
                onset = max(fala - int(c.preroll * SR), self._last_end, 0)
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
        need = max(0, int((c.pausa(dur / SR) - c.vad_min) * SR))
        if not b and self._sil >= need:
            self._close(min(end, self._last_speech_end + int(c.hang * SR)), forced=False)
        elif dur >= int(c.hard_max * SR) and not (self._calou() and dur < int((c.hard_max + 0.2) * SR)):
            corte = self._ponto_baixo(end)
            self._close(corte, forced=True)
            self.pausa_antes = 0.0
            self._open(corte, contiguous=True)      # a fala continua: abre o próximo trecho colado neste
            self._last_speech_end = max(self._last_speech_end, corte)

    def _volume_de_pausa(self) -> float:
        return self.cfg.calado * float(np.percentile(self._niveis, 80))

    def _calou(self) -> bool:
        """A pessoa acabou de se calar? O detector leva um instante para confirmar a pausa: vale esperar por ela."""
        return max(self._niveis[-2:]) < self._volume_de_pausa()

    def _ponto_baixo(self, end: int) -> int:
        """Onde cortar uma fala corrida, olhando para trás do limite duro."""
        k = min(len(self._niveis) - 1, int(self.cfg.busca * SR) // HOP)
        if k < 3:
            return end
        v = np.asarray(self._niveis[-k:], dtype=np.float64)
        v = np.convolve(v, (0.25, 0.5, 0.25), "same")[:-1]
        i = int(np.argmin(v))
        if v[i] > self._volume_de_pausa():              # não houve pausa: tem de sobrar fala depois do corte
            i = int(np.argmin(v[:-max(1, int(self.cfg.depois * SR) // HOP)]))
        return end - (k - i) * HOP + HOP // 2

    def _open(self, onset: int, contiguous: bool) -> None:
        self.open_id = self._next_id
        self._next_id += 1
        self.open_onset = onset
        self._niveis = self._niveis[-max(1, (self.pos - onset) // HOP):]
        self.on_start(self.open_id, onset, contiguous)

    def _close(self, end: int, forced: bool) -> None:
        sid = self.open_id
        self.open_id = None
        end = max(end, self.open_onset + 1)
        self._last_end = end
        self.on_end(sid, end, forced)
