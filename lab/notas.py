"""Laboratório: dá nota a cada tradução contra a tradução profissional (chrF++ e COMET-22) e monta a tabela."""
import glob, json, sys
from collections import defaultdict
from sacrebleu.metrics import BLEU, CHRF

sis = defaultdict(dict)          # sistema -> id -> (en, ref, hip)
extra = defaultdict(list)
for f in sorted(glob.glob("lab-saida/politica-*.json")):
    for r in json.load(open(f, encoding="utf-8")):
        for k in ("ouro", "inteiro", "atual", "frase", "mascara2", "mascara3", "segura3"):
            sis["TG4 " + k][r["id"]] = (r["en"], r["pt"], r.get(k, ""))
            if k + "_adiado" in r and r["n_pedacos"] > 1:
                extra["TG4 " + k].append((r[k + "_adiado"], r[k + "_pedidos"] / r["n_pedacos"]))
        extra["pedacos"].append(r["n_pedacos"])
for f in sorted(glob.glob("lab-saida/modelo-*.json")):
    nome = f.split("modelo-")[1][:-5]
    for r in json.load(open(f, encoding="utf-8")):
        sis[nome + " ouro"][r["id"]] = (r["en"], r["pt"], r["ouro"])
        extra[nome + " ouro"].append((r["s"], 0))
comet = None
try:
    from comet import download_model, load_from_checkpoint
    comet = load_from_checkpoint(download_model("Unbabel/wmt22-comet-da"))
except Exception as e:  # noqa: BLE001
    print("sem COMET:", e, flush=True)
n = extra["pedacos"]
linhas = [f"frases: {len(n)} · com mais de um pedaço: {sum(x > 1 for x in n)} · pedaços por frase: {sum(n) / max(1, len(n)):.2f}", "",
          "| sistema | frases | chrF++ | BLEU | COMET-22 | COMET só nas frases partidas | adiado | pedidos por pedaço |", "|---|---|---|---|---|---|---|---|"]
partidas = {r["id"] for f in glob.glob("lab-saida/politica-*.json") for r in json.load(open(f, encoding="utf-8")) if r["n_pedacos"] > 1}
for nome, d in sis.items():
    ids = sorted(d)
    hip, ref, src = [d[i][2] for i in ids], [d[i][1] for i in ids], [d[i][0] for i in ids]
    c = CHRF(word_order=2).corpus_score(hip, [ref]).score
    b = BLEU().corpus_score(hip, [ref]).score
    k = kp = float("nan")
    if comet is not None:
        notas = comet.predict([{"src": s, "mt": h, "ref": r} for s, h, r in zip(src, hip, ref)], batch_size=16, gpus=0, progress_bar=False).scores
        k = 100 * sum(notas) / len(notas)
        p = [x for i, x in zip(ids, notas) if i in partidas]
        kp = 100 * sum(p) / max(1, len(p))
    e = extra.get(nome, [])
    ad = f"{100 * sum(x for x, _ in e) / len(e):.0f}%" if e and "ouro" not in nome else (f"{sum(x for x, _ in e) / len(e):.1f} s/frase" if e else "")
    pe = f"{sum(y for _, y in e) / len(e):.2f}" if e and "ouro" not in nome else ""
    linhas.append(f"| {nome} | {len(ids)} | {c:.1f} | {b:.1f} | {k:.2f} | {kp:.2f} | {ad} | {pe} |")
    print(linhas[-1], flush=True)
open("lab-saida/notas.md", "w", encoding="utf-8").write("\n".join(linhas) + "\n")
print("\n".join(linhas))
