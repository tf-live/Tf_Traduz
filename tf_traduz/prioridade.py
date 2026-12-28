"""Windows: o som na frente, o trabalho pesado atrás.

Com o computador no limite, o Windows divide o processador por igual e o programa pode demorar 50 ms ou mais para entregar
um bloco de som: a saída picota. Aqui o programa pede um degrau a mais de prioridade para o som e a tela, e devolve o
trabalho pesado (os núcleos que reconhecem e geram voz) ao degrau comum, para não tomar o processador do vMix. A tradução
roda num processo à parte: na placa de vídeo, com a prioridade comum; no processador, um degrau abaixo.

As tarefas do próprio Python não podem ser rebaixadas: só uma anda por vez, e se justo ela ficar esperando o processador,
todas as outras param junto, inclusive o som (medido: paradas de até 3 segundos)."""
from __future__ import annotations

import contextlib
import logging
import os
import sys

log = logging.getLogger("tf_traduz.prioridade")

ACIMA_DO_NORMAL = 0x00008000          # classe do processo
MAIS_BAIXA = -2                       # da tarefa: dentro da classe acima, equivale à de um programa comum


def _k32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.GetPriorityClass.argtypes = [wintypes.HANDLE]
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
        log.info("prioridade do som: %s · sem economia de energia: %s", "acima do normal" if ok else "não consegui mudar",
                 "sim" if _sem_economia(k) else "não consegui mudar")
        return ok
    except Exception:  # noqa: BLE001
        log.debug("não mudei a prioridade", exc_info=True)
        return False


def _sem_economia(k) -> bool:
    """No evento a janela da frente é a do vMix. O Windows 11 poupa energia nos programas que estão atrás ou minimizados:
    processador mais lento e relógio menos preciso. Aqui o programa pede para ficar de fora disso."""
    import ctypes

    class Economia(ctypes.Structure):
        _fields_ = [("versao", ctypes.c_ulong), ("o_que", ctypes.c_ulong), ("ligada", ctypes.c_ulong)]
    k.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
    for o_que in (0x1 | 0x4, 0x1):               # velocidade e relógio; o Windows 10 só conhece a velocidade
        e = Economia(1, o_que, 0)
        if k.SetProcessInformation(k.GetCurrentProcess(), 4, ctypes.byref(e), ctypes.sizeof(e)):    # ProcessPowerThrottling
            return True
    return False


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


def _nome(k, h) -> str:
    """O nome que a tarefa recebeu de quem a criou (Windows 10 em diante)."""
    import ctypes
    try:
        f = k.GetThreadDescription
    except AttributeError:
        return ""
    f.restype, f.argtypes = ctypes.c_long, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    k.LocalFree.argtypes = [ctypes.c_void_p]
    p = ctypes.c_void_p()
    if f(h, ctypes.byref(p)) < 0 or not p.value:
        return ""
    try:
        return ctypes.wstring_at(p.value)
    finally:
        k.LocalFree(p)


def _e_nucleo(nome: str) -> bool:
    """É uma tarefa do ONNX Runtime, que faz as contas do reconhecimento e das vozes? ("session-3-intra-op-1")"""
    return any(x in nome for x in ("intra-op", "inter-op", "onnxruntime"))


@contextlib.contextmanager
def trabalho_pesado(o_que: str = ""):
    """Os núcleos criados aqui dentro (reconhecimento e vozes) ficam com a prioridade comum.

    Escolhe pelo nome, e não por "o que nasceu agora": uma saída de som pode ser aberta bem na hora em que uma voz está
    carregando (idioma adicionado no ar), e rebaixar a tarefa dela faria justamente o som picotar."""
    yield
    if sys.platform != "win32":
        return
    try:
        k, n = _k32(), 0
        for t in _tarefas():
            h = k.OpenThread(0x0020 | 0x0400 | 0x0800, False, t)      # mudar a prioridade e ler o nome
            if h:
                if _e_nucleo(_nome(k, h)):
                    n += 1 if k.SetThreadPriority(h, MAIS_BAIXA) else 0
                k.CloseHandle(h)
        log.info("%s: %d núcleos com prioridade comum", o_que or "trabalho pesado", n)
    except Exception:  # noqa: BLE001
        log.debug("não baixei a prioridade dos núcleos", exc_info=True)
