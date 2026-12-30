"""Passa um áudio pelo motor sem placa de som (testes, prova de escuta por arquivo e conferência no CI)."""
from __future__ import annotations

import time
from typing import Optional

import numpy as np

from .dsp import SR
from .engine import Engine

BLOCK = 960  # 20 ms


def run_offline(engine: Engine, x48: np.ndarray, tail_s: float = 12.0, realtime: bool = False,
                max_tail_s: float = 240.0, on_block=None, ritmo: float = 1.0) -> tuple[dict[str, np.ndarray], list[dict]]:
    """Alimenta o motor com x48 e grava a saída de cada canal.

    realtime=False: relógio virtual — o processamento conta como instantâneo (bom para conferir a lógica).
    realtime=True : no ritmo do relógio de verdade — mostra o atraso real desta máquina.
    ritmo         : segundos de áudio por segundo de relógio. 0,2 = câmera lenta: um computador 5 vezes mais lento que o do
                    evento passa pela mesma situação que ele (os tempos de ouvir, traduzir e falar também esticam 5 vezes).
    Devolve ({canal: áudio 48 kHz}, linha do tempo com o estado de cada canal a cada 100 ms).
    """
    engine.relogio = ritmo if realtime else 0.001       # no relógio virtual, trabalhar não custa tempo
    outs: dict[str, list[np.ndarray]] = {ch.cid: [] for ch in engine.channels}
    timeline: list[dict] = []
    x48 = np.asarray(x48, dtype=np.float32)
    n_in = len(x48)
    pos = 0
    t0 = time.time()
    flushed = False
    extra = 0

    def step(block: np.ndarray) -> None:
        nonlocal pos
        engine.feed(block)
        if not realtime:
            engine.wait_idle(600.0)
        for ch in engine.channels:
            outs[ch.cid].append(ch.render(len(block)))
        pos += len(block)
        if (pos // BLOCK) % 5 == 0:
            snap = engine.snapshot()
            timeline.append({"t": pos / SR, "lang": snap["lang"], "gender": snap["gender"],
                             "modes": {c["id"]: c["mode"] for c in snap["channels"]}})
        if on_block:
            on_block(pos / SR)
        if realtime:
            wait = t0 + pos / SR / ritmo - time.time()
            if wait > 0:
                time.sleep(wait)

    for i in range(0, n_in, BLOCK):
        b = x48[i:i + BLOCK]
        if len(b) < BLOCK:
            b = np.concatenate([b, np.zeros(BLOCK - len(b), np.float32)])
        step(b)
    silence = np.zeros(BLOCK, np.float32)
    while extra < int(max_tail_s * SR):
        if not flushed and extra >= int(1.0 * SR):
            engine.flush()
            flushed = True
        step(silence)
        extra += BLOCK
        if extra >= int(tail_s * SR) and flushed:
            busy = not all(ch.ocioso() for ch in engine.channels)
            if not busy and engine.wait_idle(0.0 if realtime else 600.0):
                break
    return {cid: np.concatenate(v) if v else np.zeros(0, np.float32) for cid, v in outs.items()}, timeline
