"""Laboratório: a mesma frase escrita (FLEURS/FLORES, tradução profissional) por tradutores abertos diferentes, nos dois sentidos
que saem de um idioma. Vale trocar o tradutor do programa?
uso: so_modelos.py <apelido> <repositório no Hugging Face, ou "programa"> <trecho do nome do arquivo> <gemma|chat> <pt|en|es> <frases>"""
import json, subprocess, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, ".")
from tf_traduz import mt

apelido, repo, trecho, formato, src, quantas = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], int(sys.argv[6])
CFG = {"pt": "pt_br", "en": "en_us", "es": "es_419"}
NOME = {"pt": "Brazilian Portuguese", "en": "English", "es": "Spanish"}
base = "https://huggingface.co/datasets/google/fleurs/resolve/main/data"
textos = {}
for l, c in CFG.items():
    textos[l] = {}
    for q in urllib.request.urlopen(f"{base}/{c}/dev.tsv", timeout=120).read().decode("utf-8").splitlines():
        c_ = q.split("\t")
        textos[l].setdefault(c_[0], c_[2])
ids = sorted((i for i in textos[src] if all(i in textos[l] for l in CFG) and 8 <= len(textos[src][i].split()) <= 45), key=int)
ids = ids[:: max(1, len(ids) // quantas)][:quantas]
raiz = Path.home() / "tf-modelos"
if repo == "programa":
    gguf = next(raiz.rglob(mt.MODEL_FILE))
else:
    info = json.load(urllib.request.urlopen(f"https://huggingface.co/api/models/{repo}", timeout=60))
    arqs = [s["rfilename"] for s in info["siblings"] if s["rfilename"].endswith(".gguf") and trecho.lower() in s["rfilename"].lower() and "mmproj" not in s["rfilename"]]
    print(repo, "licença:", (info.get("cardData") or {}).get("license"), "· arquivos:", arqs, flush=True)
    gguf = Path(arqs[0]).name
    subprocess.run(["curl", "-sSL", "--retry", "5", "-o", gguf, f"https://huggingface.co/{repo}/resolve/main/{arqs[0]}"], check=True)
    gguf = Path(gguf).resolve()
print(f"{gguf.name}: {gguf.stat().st_size / 1e9:.2f} GB · {len(ids)} frases de {src}", flush=True)
tr = mt.LlamaTranslator(next(raiz.rglob("llama-server")), gguf, Path("tradutor.log").resolve(), parallel=1, device="cpu")
tr.start(900)


def traduz(texto: str, tgt: str) -> str:
    if formato == "gemma":
        return tr.continua(texto, "", src, tgt, timeout=1800)
    corpo = {"messages": [{"role": "user", "content": f"Translate the following segment into {NOME[tgt]}, without additional explanation.\n\n{texto}"}],
             "temperature": 0.0, "max_tokens": 400}
    r = urllib.request.Request(f"http://127.0.0.1:{tr.port}/v1/chat/completions", data=json.dumps(corpo).encode(), headers={"Content-Type": "application/json"})
    return " ".join(json.loads(urllib.request.urlopen(r, timeout=1800).read())["choices"][0]["message"]["content"].split())


res, t0 = [], time.time()
for k, i in enumerate(ids):
    for tgt in (l for l in CFG if l != src):
        t1 = time.time()
        s = traduz(textos[src][i], tgt)
        res.append({"id": int(i), "src": src, "tgt": tgt, "fonte": textos[src][i], "ref": textos[tgt][i], "ouro": s, "s": round(time.time() - t1, 2)})
        if k < 4 or k % 20 == 0:
            print(f"{k + 1:3} {time.time() - t0:5.0f} s {src}→{tgt}\n   {textos[src][i]}\n   {apelido}: {s}", flush=True)
tr.stop()
print(f"{apelido}: {len(res)} traduções, {sum(r['s'] for r in res) / len(res):.1f} s cada no processador", flush=True)
Path("lab-saida").mkdir(exist_ok=True)
json.dump(res, open(f"lab-saida/modelo-{apelido}-{src}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
