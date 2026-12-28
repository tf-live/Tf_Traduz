"""Só para esta investigação: olha de fora o programa enquanto o robô trabalha. uso: olho.py <saida.tsv>"""
import ctypes, sys, threading, time
import psutil
k = ctypes.WinDLL("kernel32")
k.GetCurrentProcess.restype = ctypes.c_void_p
k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
k.SetPriorityClass(k.GetCurrentProcess(), 0x8000)
sys.setswitchinterval(0.001)
arq = open(sys.argv[1], "w", encoding="utf-8")
trava = threading.Lock()


def diz(*x):
    with trava:
        t = time.time()
        arq.write(time.strftime("%H:%M:%S", time.localtime(t)) + f",{int(t % 1 * 1000):03d}\t" + "\t".join(map(str, x)) + "\n")
        arq.flush()


def sono():
    t0 = time.perf_counter()
    while True:
        time.sleep(0.01)
        t1 = time.perf_counter()
        if t1 - t0 > 0.06:
            diz("FORA-PAROU", f"{(t1 - t0) * 1000:.0f} ms")
        t0 = time.perf_counter()


threading.Thread(target=sono, daemon=True).start()
antes, faltas, cpu, disco = {}, {}, {}, None
fim = time.time() + 900
while time.time() < fim:
    t0 = time.perf_counter()
    linha = [f"livre={psutil.virtual_memory().available / 2**30:.1f}GB", f"cpu={psutil.cpu_percent():.0f}%"]
    d = psutil.disk_io_counters()
    if disco:
        linha.append(f"disco={(d.read_bytes - disco.read_bytes) / 2**20:.0f}MB")
    disco = d
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        n = p.info["name"] or ""
        c = " ".join(p.info["cmdline"] or [])
        quem = "tradutor" if "llama-server" in n else "robo" if "--robo" in c else "gravador" if "--gravar-cabo" in c else \
            "defender" if n.startswith("MsMpEng") else ""
        try:
            if quem:
                m = p.memory_info()
                f = getattr(m, "num_page_faults", 0)
                ct = p.cpu_times()
                tot = ct.user + ct.system
                linha.append(f"{quem}: prio={p.nice()} cpu+={(tot - cpu.get(p.pid, tot)) * 1000:.0f}ms falhas+={f - faltas.get(p.pid, f)} "
                             f"ram={m.rss / 2**30:.2f} privada={getattr(m, 'private', 0) / 2**30:.2f}")
                cpu[p.pid], faltas[p.pid] = tot, f
                if quem == "robo":
                    ts = {t.id: t.user_time + t.system_time for t in p.threads()}
                    gasto = sorted(((v - antes.get(i, v), i) for i, v in ts.items()), reverse=True)[:7]
                    linha.append("tarefas " + " ".join(f"{i}:{g * 1000:.0f}" for g, i in gasto if g > 0))
                    antes = ts
            elif n not in ("System Idle Process", "") and p.pid != psutil.Process().pid:
                ct = p.cpu_times()
                tot = ct.user + ct.system
                g = tot - cpu.get(p.pid, tot)
                cpu[p.pid] = tot
                if g > 0.05:
                    linha.append(f"[{n} prio={p.nice()} +{g * 1000:.0f}ms]")
        except (psutil.Error, OSError) as e:
            linha.append(f"{quem or n}:{type(e).__name__}")
    linha.append(f"olhar={(time.perf_counter() - t0) * 1000:.0f}ms")
    diz(*linha)
    time.sleep(max(0.05, 0.4 - (time.perf_counter() - t0)))
