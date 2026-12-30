"""Laboratório: a frase certa, traduzida por outro tradutor aberto, nos dois sentidos que saem de um idioma.
uso: pares_modelos.py <apelido> <repositório no Hugging Face> <trecho do nome do arquivo> <pt|en|es> <máximo de frases>"""
import glob, json, subprocess, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, ".")
from tf_traduz import mt

apelido, repo, trecho, src, maximo = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
NOME = {"pt": "Brazilian Portuguese", "en": "English", "es": "Spanish"}
frases = sorted((u for f in sorted(glob.glob(f"lab-saida/ouvido-{src}-*.json")) for u in json.load(open(f, encoding="utf-8"))), key=lambda u: u["id"])[:maximo]
info = json.load(urllib.request.urlopen(f"https://huggingface.co/api/models/{repo}", timeout=60))
arqs = [s["rfilename"] for s in info["siblings"] if s["rfilename"].endswith(".gguf") and trecho.lower() in s["rfilename"].lower() and "mmproj" not in s["rfilename"]]
print(repo, "licença:", (info.get("cardData") or {}).get("license"), "· arquivos:", arqs, flush=True)
if not arqs:
    raise SystemExit("não achei o arquivo: " + ", ".join(s["rfilename"] for s in info["siblings"]))
gguf = Path(arqs[0]).name
subprocess.run(["curl", "-sSL", "--retry", "5", "-o", gguf, f"https://huggingface.co/{repo}/resolve/main/{arqs[0]}"], check=True)
print(f"{gguf}: {Path(gguf).stat().st_size / 1e9:.2f} GB", flush=True)
raiz = Path.home() / "tf-modelos"
tr = mt.LlamaTranslator(next(raiz.rglob("llama-server")), Path(gguf), Path("tradutor.log"), parallel=1, device="cpu")
tr.start(900)


def traduz(texto: str, tgt: str) -> str:
    corpo = {"messages": [{"role": "user", "content": f"Translate the following segment into {NOME[tgt]}, without additional explanation.\n\n{texto}"}],
             "temperature": 0.0, "max_tokens": 400}
    r = urllib.request.Request(f"http://127.0.0.1:{tr.port}/v1/chat/completions", data=json.dumps(corpo).encode(), headers={"Content-Type": "application/json"})
    return " ".join(json.loads(urllib.request.urlopen(r, timeout=1800).read())["choices"][0]["message"]["content"].split())


res, t0 = [], time.time()
for i, u in enumerate(frases):
    for tgt in (l for l in NOME if l != src):
        t1 = time.time()
        s = traduz(u["textos"][src], tgt)
        res.append({"id": u["id"], "src": src, "tgt": tgt, "fonte": u["textos"][src], "ref": u["textos"][tgt], "ouro": s, "s": round(time.time() - t1, 2)})
        if i < 6 or i % 20 == 0:
            print(f"{i + 1:3} {time.time() - t0:5.0f} s {src}→{tgt}\n   {u['textos'][src]}\n   {apelido}: {s}", flush=True)
tr.stop()
print(f"{apelido}: {len(res)} traduções, {sum(r['s'] for r in res) / len(res):.1f} s cada no processador", flush=True)
json.dump(res, open(f"lab-saida/modelo-{apelido}-{src}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
