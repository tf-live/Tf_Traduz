"""Laboratório: os mesmos pedaços de fala, traduzidos por políticas diferentes. Qual conserva mais o sentido?
uso: politica.py <ouvido-N.json>   (tradutor do programa, no processador)"""
import json, re, sys, time
from pathlib import Path
sys.path.insert(0, ".")
from tf_traduz import mt
from tf_traduz.engine import Segment, _Linha

arq = Path(sys.argv[1])
dados = json.load(open(arq, encoding="utf-8"))
raiz = Path.home() / "tf-modelos"
tr = mt.LlamaTranslator(next(raiz.rglob("llama-server")), next(raiz.rglob(mt.MODEL_FILE)), Path("tradutor.log"), parallel=1, device="cpu")
tr.start(600)
pedidos = [0]


def continua(origem: str, dito: str = "") -> str:
    """A tradução de `origem`, obrigada a começar por `dito`. Devolve só o que vem depois."""
    pedidos[0] += 1
    return tr._completa(mt.build_prompt(origem, "en", "pt") + dito, len(origem), "pt", 900).lstrip(" ,;")


def junta(*p):
    return " ".join(x.strip() for x in p if x and x.strip())


def acabou(p, ultimo):
    """O pedaço fecha uma frase? (pontuação de fim, e não foi cortado à força)"""
    return ultimo or (not p["cortado"] and re.search(r"[.!?…]\s*$", p["texto"]) is not None)


def iguais(a: str, b: str) -> int:
    """Quantas palavras do começo são as mesmas nas duas continuações."""
    n = 0
    for x, y in zip(a.split(), b.split()):
        if x.strip(".,;:!?").lower() != y.strip(".,;:!?").lower():
            break
        n += 1
    return n


def atual(ps):
    linha, sai = _Linha("pt"), []
    for p in ps:
        seg = Segment(id=p["id"], onset16=0, contiguous=p["colado"], pausa=p["pausa"])
        seg.lang, seg.text, seg.quem = "en", p["texto"], p["quem"]
        s = tr.translate(p["texto"], "en", "pt", timeout=900, antes=linha.frase_ate_aqui(seg))
        pedidos[0] += 1
        linha.soma(seg, s)
        sai.append(s)
    return junta(*sai), 0.0


def frase(ps):
    """Espera a frase acabar (o teto de qualidade com estes pedaços, e o maior atraso)."""
    sai, origem = [], ""
    for k, p in enumerate(ps):
        origem = junta(origem, p["texto"])
        if acabou(p, k == len(ps) - 1):
            sai.append(continua(origem)); origem = ""
    return junta(*sai), 0.0


def firme(ps, modo, n):
    """Retraduz a frase conforme ela cresce e só solta o que não muda. modo 'mascara': o que não muda quando se tiram as n últimas
    palavras ouvidas. modo 'segura': tudo menos as n últimas palavras traduzidas."""
    sai, origem, dito, adiadas, total = [], "", "", 0, 0
    for k, p in enumerate(ps):
        origem = junta(origem, p["texto"])
        c = continua(origem, dito)
        pal = c.split()
        total += len(p["texto"].split())
        if acabou(p, k == len(ps) - 1):
            solta = len(pal)
        elif modo == "mascara":
            curta = " ".join(origem.split()[:-n])
            solta = iguais(c, continua(curta, dito)) if len(curta.split()) >= 3 else 0
        else:
            solta = max(0, len(pal) - n)
        adiadas += len(pal) - solta
        dito = junta(dito, " ".join(pal[:solta]))
        if solta == len(pal) and re.search(r"[.!?…]\s*$", p["texto"]):
            sai.append(dito); origem = dito = ""
    return junta(*sai, dito), adiadas / max(1, total)


POLITICAS = {"atual": atual, "frase": frase, "mascara2": lambda ps: firme(ps, "mascara", 2), "mascara3": lambda ps: firme(ps, "mascara", 3),
             "segura3": lambda ps: firme(ps, "segura", 3)}
res, t0 = [], time.time()
for i, u in enumerate(dados):
    ps = [p for p in u["pedacos"] if p["alvo"] == "pt" and p["texto"]]
    r = {"id": u["id"], "en": u["en"], "pt": u["pt"], "n_pedacos": len(ps), "errou_idioma": sum(p["alvo"] != "pt" for p in u["pedacos"]),
         "ouro": continua(u["en"]), "inteiro": continua(u["inteiro"]) if u["inteiro"] else ""}
    for nome, f in POLITICAS.items():
        antes = pedidos[0]
        if len(ps) <= 1:          # um pedaço só: todas as políticas dão o mesmo
            r[nome], r[nome + "_adiado"], r[nome + "_pedidos"] = (continua(ps[0]["texto"]) if ps else ""), 0.0, 1
            continue
        r[nome], r[nome + "_adiado"] = f(ps)
        r[nome + "_pedidos"] = pedidos[0] - antes
    res.append(r)
    print(f"{i + 1:3} {time.time() - t0:5.0f} s · {len(ps)} pedaços\n   en: {u['en']}\n   ouvido: {' | '.join(p['texto'] for p in ps)}\n   "
          + "\n   ".join(f"{n:9}: {r[n]}" for n in ("ouro", *POLITICAS)), flush=True)
tr.stop()
json.dump(res, open(f"lab-saida/politica-{arq.stem.split('-')[-1]}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
