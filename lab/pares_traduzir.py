"""Laboratório: os mesmos pedaços de fala, traduzidos como a 0.2.2 fazia, como o motor novo faz e esperando a frase inteira.
uso: pares_traduzir.py <ouvido-src-N.json>"""
import json, re, sys, time
from pathlib import Path
sys.path.insert(0, ".")
from tf_traduz import mt
from tf_traduz.engine import Engine, EngineCfg, Segment, _Linha

arq = Path(sys.argv[1])
dados = json.load(open(arq, encoding="utf-8"))
raiz = Path.home() / "tf-modelos"
tr = mt.LlamaTranslator(next(raiz.rglob("llama-server")), next(raiz.rglob(mt.MODEL_FILE)), Path("tradutor.log"), parallel=1, device="cpu")
tr.start(600)
eng = Engine(EngineCfg(), None, translator=tr)
eng.relogio = 0.001                      # aqui o tempo de traduzir não conta: vale a política de um computador com placa
passos = []
junta = lambda p: " ".join(x.strip() for x in p if x and x.strip())      # noqa: E731


def seg_de(p, src, junto):
    s = Segment(id=p["id"], onset16=p["ini"], contiguous=p["colado"], pausa=p["pausa"])
    s.lang, s.text, s.quem, s.cortado, s.end16, s.de = src, p["texto"], p["quem"], p["cortado"], p["fim"], p["de"]
    s.junto, s.emendou = (p["junto"], p["emendou"]) if junto else ("", False)
    return s


def atual(ps, src, tgt):
    """Como a 0.2.2: cada pedaço é traduzido uma vez, continuando a frase, e dito inteiro."""
    origem = dito = ""
    sai, ult, quem = [], -1, 0
    for p in ps:
        if (p["id"] != ult + 1 or not dito or p["pausa"] >= 0.7 or (p["quem"] != quem and not p["colado"]) or len(origem) > 260
                or (p["pausa"] >= 0.25 and re.search(r"[.!?…。！？]\s*$", origem))):
            origem = dito = ""
        s = tr.translate(p["texto"], src, tgt, timeout=900, antes=(origem, dito))
        origem, dito, ult, quem = f"{origem} {p['texto']}".strip(), f"{dito} {s}".strip(), p["id"], p["quem"]
        sai.append(s)
    return junta(sai), 0.0


def motor(ps, src, tgt, junto=False):
    """O motor novo: a frase é traduzida de novo a cada pedaço e só é dito o que não muda."""
    linha, sai, guardou = _Linha(tgt), [], 0
    for p in ps:
        seg = seg_de(p, src, junto)
        if linha.nova(seg):
            sai.append(linha.guarda); linha.recomeca()
            linha.de, linha.ini16 = seg.id, seg.onset16
        solta, guarda = eng._firme(seg, linha)
        sai.append(solta); guardou += bool(guarda)
        if junto:
            passos.append(f"      {'J' if seg.junto and seg.de == linha.de else 'p'}{'+' if seg.emendou else ' '} “{(seg.junto or seg.text)[-70:]}” ⇒ {solta or '—'}" + (f"  [guardou: {guarda}]" if guarda else ""))
    sai.append(linha.guarda); linha.fecha()
    return junta(sai), guardou / max(1, len(ps))


def junto(ps, src, tgt):
    """O motor novo com a frase ouvida de novo inteira a cada pedaço."""
    return motor(ps, src, tgt, True)


def frase(ps, src, tgt):
    """Espera a frase acabar: o teto de qualidade com estes pedaços, e o maior atraso."""
    sai, origem = [], ""
    for k, p in enumerate(ps):
        origem = f"{origem} {p['texto']}".strip()
        if k == len(ps) - 1 or (not p["cortado"] and re.search(r"[.!?…]\s*$", p["texto"])):
            sai.append(tr.continua(origem, "", src, tgt, timeout=900)); origem = ""
    return junta(sai), 0.0


res, t0 = [], time.time()
for i, u in enumerate(dados):
    src = u["src"]
    for tgt in (l for l in ("pt", "en", "es") if l != src):
        ps = [p for p in u["pedacos"] if p["alvo"] == tgt and p["idioma"] == src and p["texto"]]
        r = {"id": u["id"], "src": src, "tgt": tgt, "fonte": u["textos"][src], "ref": u["textos"][tgt], "n_pedacos": len(ps),
             "cortados": sum(p["cortado"] for p in ps), "ouro": tr.continua(u["textos"][src], "", src, tgt, timeout=900),
             "inteiro": tr.continua(u["inteiro"], "", src, tgt, timeout=900) if u["inteiro"] else "",
             "ouvidas_de_novo": sum(bool(p["junto"]) for p in ps)}
        if len(ps) <= 1:                     # um pedaço só: todas as políticas dão o mesmo
            r["atual"] = r["motor"] = r["junto"] = r["frase"] = tr.continua(ps[0]["texto"], "", src, tgt, timeout=900) if ps else ""
            r["motor_guardou"] = r["junto_guardou"] = 0.0
        else:
            for nome, f in (("atual", atual), ("motor", motor), ("junto", junto), ("frase", frase)):
                r[nome], r[nome + "_guardou"] = f(ps, src, tgt)
        res.append(r)
        if len(ps) > 1:
            print("\n".join(passos), flush=True)
        passos.clear()
        if len(ps) > 1:
            print(f"{i + 1:3} {time.time() - t0:5.0f} s · {src}→{tgt} · {len(ps)} pedaços ({r['cortados']} cortados)\n   dito:   {u['textos'][src]}\n   ouvido: "
                  f"{' | '.join(p['texto'] for p in ps)}\n   inteira: {ps[-1]['junto']}\n   " + "\n   ".join(f"{n:7}: {r[n]}" for n in ("ouro", "inteiro", "atual", "motor", "junto", "frase")), flush=True)
tr.stop()
json.dump(res, open(f"lab-saida/politica-{arq.stem.split('ouvido-')[1]}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
