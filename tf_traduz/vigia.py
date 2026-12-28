"""Vigia de travadas: anota no registro quando o programa inteiro ficou parado tempo bastante para o som sofrer.

Uma tarefa acorda a cada 20 ms. Se ela mesma demorou para acordar, ninguém no programa andou, nem o som. No registro fica
quanto durou e o que cada tarefa estava fazendo, que é o que aponta o culpado."""
from __future__ import annotations

import logging
import sys
import threading
import time
import traceback
from pathlib import Path

log = logging.getLogger("tf_traduz.vigia")


class Vigia(threading.Thread):
    def __init__(self, limite_s: float = 0.10, passo_s: float = 0.02, max_por_min: int = 6):
        super().__init__(name="vigia", daemon=True)
        self.limite_s, self.passo_s, self.max_por_min = limite_s, passo_s, max_por_min
        self.travas: list[tuple[float, float]] = []       # (quando, quanto durou)
        self._halt = threading.Event()

    def _onde(self) -> str:
        nomes = {t.ident: f"{t.name}/{t.native_id}" for t in threading.enumerate()}
        out = ["tarefas: " + " ".join(sorted(nomes.values()))]
        for ident, fr in sys._current_frames().items():
            if ident == threading.get_ident():
                continue
            f = traceback.extract_stack(fr, limit=3)
            out.append(f"{nomes.get(ident, '?')}: " + " < ".join(f"{Path(x.filename).name}:{x.lineno} {x.name}" for x in reversed(f)))
        return " | ".join(out)

    def run(self) -> None:
        t0 = time.perf_counter()
        while not self._halt.is_set():
            time.sleep(self.passo_s)
            t1 = time.perf_counter()
            d = t1 - t0 - self.passo_s
            if d > self.limite_s:
                self.travas.append((time.time(), d))
                del self.travas[:-500]
                if sum(1 for q, _ in self.travas if time.time() - q < 60) <= self.max_por_min:
                    log.warning("o programa ficou parado por %.0f ms · %s", d * 1000, self._onde())
            t0 = time.perf_counter()

    def para(self) -> None:
        self._halt.set()

    def pior_ms(self) -> float:
        return max((d for _, d in self.travas), default=0.0) * 1000
