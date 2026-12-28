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


class Info(ctypes.Structure):
    _fields_ = [("versao", ctypes.c_ulong), ("o_que", ctypes.c_ulong), ("ligada", ctypes.c_ulong)]


i = Info(1, 0, 0)
k.GetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
ok = k.GetProcessInformation(k.GetCurrentProcess(), 4, ctypes.byref(i), ctypes.sizeof(i))
print("economia de energia: leu", ok, "controla", hex(i.o_que), "ligada", hex(i.ligada), flush=True)


def carrega(nome, f):
    def vai():
        with prioridade.trabalho_pesado(nome):
            f()
    t = threading.Thread(target=vai, name="carrega")
    t.start()
    abre()                                   # abre a saída no meio da carga, na tarefa principal, como a tela faz
    t.join(200)
    time.sleep(0.5)
    mostra(nome)


carrega("reconhecimento", lambda: Stt(md / STT_DIR, num_threads=4))
tts = Tts(md, num_threads=3)
carrega("vozes", tts.load_supertonic)
carrega("voz do mandarim", tts.load_kokoro)
for o in saidas:
    o.stop()
print("fim", flush=True)
