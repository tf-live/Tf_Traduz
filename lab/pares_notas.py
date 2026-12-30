"""Laboratório: nota de cada tradução contra a tradução profissional (chrF++ e COMET-22), por sentido."""
import glob, json
from collections import defaultdict
from sacrebleu.metrics import CHRF

sis = defaultdict(dict)          # (sentido, sistema) -> id -> (fonte, ref, hip, partida)
guardou, denovo = defaultdict(list), defaultdict(list)
for f in sorted(glob.glob("lab-saida/politica-*.json")):
    for r in json.load(open(f, encoding="utf-8")):
        for k in ("ouro", "inteiro", "atual", "motor", "junto", "frase"):
            sis[(f"{r['src']}→{r['tgt']}", "TG4 " + k)][r["id"]] = (r["fonte"], r["ref"], r.get(k, ""), r["n_pedacos"] > 1)
        if r["n_pedacos"] > 1:
            guardou[f"{r['src']}→{r['tgt']}"].append(r["junto_guardou"])
            denovo[f"{r['src']}→{r['tgt']}"].append(r["ouvidas_de_novo"] / max(1, r["n_pedacos"] - 1))
for f in sorted(glob.glob("lab-saida/modelo-*.json")):
    nome = f.split("modelo-")[1].rsplit("-", 1)[0]
    for r in json.load(open(f, encoding="utf-8")):
        sis[(f"{r['src']}→{r['tgt']}", nome + " ouro")][r["id"]] = (r["fonte"], r["ref"], r["ouro"], False)
comet = None
try:
    from comet import download_model, load_from_checkpoint
    comet = load_from_checkpoint(download_model("Unbabel/wmt22-comet-da"))
except Exception as e:  # noqa: BLE001
    print("sem COMET:", e, flush=True)
linhas = ["| sentido | sistema | frases | chrF++ | COMET-22 | partidas | chrF++ nas partidas | COMET nas partidas |", "|---|---|---|---|---|---|---|---|"]
for (sentido, nome), d in sorted(sis.items()):
    ids = sorted(d)
    src, ref, hip, part = ([d[i][k] for i in ids] for k in range(4))
    c = CHRF(word_order=2).corpus_score(hip, [ref]).score
    hp, rp = [h for h, p in zip(hip, part) if p], [r for r, p in zip(ref, part) if p]
    cp = CHRF(word_order=2).corpus_score(hp, [rp]).score if hp else float("nan")
    k = kp = float("nan")
    if comet is not None:
        notas = comet.predict([{"src": s, "mt": h, "ref": r} for s, h, r in zip(src, hip, ref)], batch_size=16, gpus=0, progress_bar=False).scores
        k = 100 * sum(notas) / len(notas)
        p = [x for x, q in zip(notas, part) if q]
        kp = 100 * sum(p) / len(p) if p else float("nan")
    linhas.append(f"| {sentido} | {nome} | {len(ids)} | {c:.1f} | {k:.2f} | {sum(part)} | {cp:.1f} | {kp:.2f} |")
    print(linhas[-1], flush=True)
linhas += ["", "pedaços em que o motor guardou o fim: " + " · ".join(f"{s} {100 * sum(v) / len(v):.0f}%" for s, v in sorted(guardou.items())),
           "", "pedaços de continuação em que a frase inteira ouvida de novo valeu: " + " · ".join(f"{s} {100 * sum(v) / len(v):.0f}%" for s, v in sorted(denovo.items()))]
open("lab-saida/notas.md", "w", encoding="utf-8").write("\n".join(linhas) + "\n")
print("\n".join(linhas))
