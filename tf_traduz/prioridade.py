"""Windows: o som na frente, o trabalho pesado atrás.

Com o computador no limite, o Windows divide o processador por igual e o programa pode demorar 50 ms ou mais para entregar
um bloco de som: a saída picota. Aqui o programa pede um degrau a mais de prioridade para o som e a tela, e devolve o
trabalho pesado (reconhecer, gerar voz) ao degrau comum, para não tomar o processador do vMix. A tradução roda num
processo à parte, que já nasce com a prioridade comum."""
from __future__ import annotations

import contextlib
import logging
import os
import sys

log = logging.getLogger("tf_traduz.prioridade")

ACIMA_DO_NORMAL = 0x00008000          # classe do processo
V = os.environ.get("TF_PRIO", "A")
if V in "DE":
    ACIMA_DO_NORMAL = 0x20
MAIS_BAIXA = -2                       # da tarefa: dentro da classe acima, equivale à de um programa comum


def _k32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.GetPriorityClass.argtypes = [wintypes.HANDLE]
    k.GetCurrentThread.restype = wintypes.HANDLE
    k.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
    k.OpenThread.restype = wintypes.HANDLE
    k.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    return k


def som_na_frente() -> bool:
    """Chamado uma vez, ao abrir."""
    sys.setswitchinterval(0.001)      # as tarefas do Python se revezam mais depressa: o som espera menos a vez dele
    if sys.platform != "win32":
        return False
    try:
        k = _k32()
        ok = bool(k.SetPriorityClass(k.GetCurrentProcess(), ACIMA_DO_NORMAL))
        log.info("prioridade do som: %s", "acima do normal" if ok else "não consegui mudar")
        return ok
    except Exception:  # noqa: BLE001
        log.debug("não mudei a prioridade", exc_info=True)
        return False


def esta_tarefa_e_pesada() -> None:
    """A tarefa que chama isto passa a disputar o processador como um programa comum."""
    if sys.platform == "win32" and V == "A":
        try:
            k = _k32()
            k.SetThreadPriority(k.GetCurrentThread(), MAIS_BAIXA)
        except Exception:  # noqa: BLE001
            log.debug("não baixei a prioridade", exc_info=True)


def _tarefas() -> set[int]:
    """Números de todas as tarefas (threads) deste processo."""
    import ctypes
    from ctypes import wintypes

    class ENTRADA(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ThreadID", wintypes.DWORD),
                    ("th32OwnerProcessID", wintypes.DWORD), ("tpBasePri", wintypes.LONG), ("tpDeltaPri", wintypes.LONG),
                    ("dwFlags", wintypes.DWORD)]
    k = _k32()
    k.Thread32First.argtypes = k.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(ENTRADA)]
    foto = k.CreateToolhelp32Snapshot(4, 0)                     # TH32CS_SNAPTHREAD
    if not foto or foto == ctypes.c_void_p(-1).value:
        return set()
    out, e, eu = set(), ENTRADA(), os.getpid()
    e.dwSize = ctypes.sizeof(e)
    try:
        ok = k.Thread32First(foto, ctypes.byref(e))
        while ok:
            if e.th32OwnerProcessID == eu:
                out.add(int(e.th32ThreadID))
            ok = k.Thread32Next(foto, ctypes.byref(e))
    finally:
        k.CloseHandle(foto)
    return out


@contextlib.contextmanager
def trabalho_pesado(o_que: str = ""):
    """As tarefas criadas aqui dentro (os núcleos que reconhecem e geram voz) ficam com a prioridade comum."""
    if sys.platform != "win32" or V in "DE":
        yield
        return
    try:
        antes = _tarefas()
    except Exception:  # noqa: BLE001
        log.debug("não listei as tarefas", exc_info=True)
        antes = None
    yield
    if antes is None:
        return
    try:
        k, n = _k32(), 0
        for t in _tarefas() - antes:
            h = k.OpenThread(0x0020 | 0x0400, False, t)         # THREAD_SET_INFORMATION | SET_LIMITED_INFORMATION
            if h:
                n += 1 if k.SetThreadPriority(h, MAIS_BAIXA) else 0
                k.CloseHandle(h)
        log.info("%s: %d tarefas com prioridade comum", o_que or "trabalho pesado", n)
    except Exception:  # noqa: BLE001
        log.debug("não baixei a prioridade das tarefas", exc_info=True)
