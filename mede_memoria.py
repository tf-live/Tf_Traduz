"""Só para esta investigação: quanta memória o servidor de tradução usa, e se ela cresce a cada frase."""
import sys, time
from pathlib import Path
from tf_traduz import mt, models
velho = sys.argv[1] == "antes"
raiz = Path.home() / "tf-modelos"
P = mt.subprocess.Popen


def popen(cmd, **kw):
    if velho:
        cmd = list(cmd)
        cmd[cmd.index("-c") + 1] = "4096"
        for op in ("--cache-ram", "--load-mode", "-ub"):
            i = cmd.index(op)
            del cmd[i:i + 2]
    print("comando:", " ".join(cmd[3:]), flush=True)
    return P(cmd, **kw)


mt.subprocess.Popen = popen
exe = next(raiz.rglob("llama-server"))
modelo = next(raiz.rglob(mt.MODEL_FILE))
tr = mt.LlamaTranslator(exe, modelo, Path(f"tradutor-{sys.argv[1]}.log"), parallel=2, device="cpu")
t0 = time.time()
tr.start(300)
print(f"no ar em {time.time() - t0:.1f} s", flush=True)
sujeitos = ["The director", "Our team", "This school", "The new hospital", "My neighbour", "The orchestra", "A small company", "The museum"]
acoes = ["will open the doors at", "sent the final report on day", "bought new cameras for room", "celebrates the anniversary number"]


def mem():
    v = dict(x.split(":", 1) for x in Path(f"/proc/{tr.proc.pid}/status").read_text().splitlines())
    return " ".join(f"{k}={int(v[k].split()[0]) / 1024:.0f}MB" for k in ("VmRSS", "RssAnon", "RssFile"))


print("0 frases:", mem(), flush=True)
n = 0
t0 = time.time()
for a in acoes:
    for s in sujeitos:
        for alvo in ("pt", "es"):
            r = tr.translate(f"{s} {a} {n + 3}.", "en", alvo, timeout=120)
            n += 1
            if n % 16 == 0:
                print(f"{n} frases, {(time.time() - t0) / n:.1f} s cada:", mem(), "|", r, flush=True)
tr.stop()
