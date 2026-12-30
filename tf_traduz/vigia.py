"""Vigia de travadas: anota no registro quando o programa inteiro ficou parado tempo bastante para o som sofrer.

Uma tarefa acorda a cada 20 ms. Se ela mesma demorou para acordar, ninguém no programa andou, nem o som. No registro fica
quanto durou, quanta memória sobrava e o que cada tarefa estava fazendo, que é o que aponta o culpado."""
from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Optional

log = logging.getLogger("tf_traduz.vigia")

POUCA_GB = 0.7            # daqui para baixo o Windows usa o disco como memória, e tudo para por instantes, até outros programas
BASTA_GB = 1.2            # o aviso só some quando volta a sobrar isto, para não ficar piscando


def placa_de_video() -> Optional[tuple[float, float, int]]:
    """(memória em uso e memória total, em GB; ocupação, em %) da placa NVIDIA, lidas do nvidia-smi que vem com o driver.
    None se não há placa NVIDIA ou não deu para saber. Leva uma fração de segundo: nunca chamar de onde o som passa."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "--query-gpu=memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=4, creationflags=0x08000000 if sys.platform == "win32" else 0)
        usada, total, ocupada = (float(v) for v in r.stdout.strip().splitlines()[0].split(","))
        return usada / 1024, total / 1024, int(ocupada)
    except Exception:  # noqa: BLE001
        return None


def memoria_gb() -> tuple[float, float]:
    """(livre, total) da memória do computador, em GB. (0, 0) se não deu para saber."""
    try:
        if sys.platform == "win32":
            import ctypes

            class Estado(ctypes.Structure):
                _fields_ = [("tamanho", ctypes.c_ulong), ("uso", ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in ("total", "livre", "pag_total", "pag_livre", "virt_total", "virt_livre", "ext")]
            e = Estado()
            e.tamanho = ctypes.sizeof(e)
            if not ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(e)):
                return 0.0, 0.0
            return e.livre / 2**30, e.total / 2**30
        v = dict(x.split(":", 1) for x in Path("/proc/meminfo").read_text().splitlines())
        return int(v["MemAvailable"].split()[0]) / 2**20, int(v["MemTotal"].split()[0]) / 2**20
    except Exception:  # noqa: BLE001
        log.debug("não li a memória", exc_info=True)
        return 0.0, 0.0


class Vigia(threading.Thread):
    def __init__(self, limite_s: float = 0.10, passo_s: float = 0.02, max_por_min: int = 6):
        super().__init__(name="vigia", daemon=True)
        self.limite_s, self.passo_s, self.max_por_min = limite_s, passo_s, max_por_min
        self.travas: list[tuple[float, float]] = []       # (quando, quanto durou)
        self._halt = threading.Event()

    def _onde(self) -> str:
        nomes = {t.ident: t.name for t in threading.enumerate()}
        out = []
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
                    log.warning("o programa ficou parado por %.0f ms · memória livre: %.1f GB · %s", d * 1000, memoria_gb()[0],
                                self._onde())
            t0 = time.perf_counter()

    def para(self) -> None:
        self._halt.set()

    def pior_ms(self) -> float:
        return max((d for _, d in self.travas), default=0.0) * 1000
