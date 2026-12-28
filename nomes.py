"""Só para esta investigação: nome, origem e prioridade de cada tarefa, com uma saída de som aberta durante a carga."""
import ctypes, logging, sys, threading, time
from ctypes import wintypes
from pathlib import Path
logging.basicConfig(level=logging.INFO, stream=sys.stdout)
from tf_traduz import audio_io, prioridade
from tf_traduz.engine import STT_DIR
from tf_traduz.stt import Stt
from tf_traduz.tts import Tts

prioridade.som_na_frente()
md = Path(sys.argv[1])
dev = next(d for d in audio_io.list_devices("output") if "CABLE" in d.name)
import numpy as np
saidas = []


def abre():
    time.sleep(0.4)
    o = audio_io.OutputStream(dev, "LR", lambda n: np.zeros((n, 2), np.float32), lados=2, folga_s=0.08)
    o.start()
    saidas.append(o)


k = prioridade._k32()
k.GetThreadPriority.argtypes = [wintypes.HANDLE]
nt = ctypes.WinDLL("ntdll")
nt.NtQueryInformationThread.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
k.GetModuleHandleExW.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
k.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_ulong]


def mostra(titulo):
    print("==", titulo)
    py = {t.native_id: t.name for t in threading.enumerate()}
    for t in sorted(prioridade._tarefas()):
        h = k.OpenThread(0x0040 | 0x0800, False, t)
        if not h:
            print(t, "sem acesso")
            continue
        a = ctypes.c_void_p()
        nt.NtQueryInformationThread(h, 9, ctypes.byref(a), 8, None)
        m, nome = ctypes.c_void_p(), ctypes.create_unicode_buffer(260)
        if k.GetModuleHandleExW(4 | 2, a, ctypes.byref(m)):
            k.GetModuleFileNameW(m, nome, 260)
        print(f"{t:6} prioridade {k.GetThreadPriority(h):4} nome {prioridade._nome(k, h)!r:28} origem {Path(nome.value).name:28} {py.get(t, '')}")
        k.CloseHandle(h)


threading.Thread(target=abre, name="abre-saida").start()
with prioridade.trabalho_pesado("reconhecimento"):
    stt = Stt(md / STT_DIR, num_threads=4)
while not saidas:
    time.sleep(0.05)
mostra("reconhecimento carregado, saída aberta no meio")
threading.Thread(target=abre, name="abre-saida").start()
tts = Tts(md, num_threads=3)
with prioridade.trabalho_pesado("vozes"):
    tts.load_supertonic()
time.sleep(1)
mostra("vozes")
for o in saidas:
    o.stop()
