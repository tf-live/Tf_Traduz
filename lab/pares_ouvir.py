"""Laboratório: fala de verdade (FLEURS, CC-BY 4.0) em português, inglês ou espanhol passa pelo detector de fala e pelo
reconhecimento do programa. Guarda os pedaços como o motor os entrega ao tradutor, e a mesma frase escrita nos três idiomas.
uso: pares_ouvir.py <pt|en|es> <parte> <de quantas> <frases por parte>"""
import json, sys, tarfile, time, urllib.request
from pathlib import Path
import numpy as np, soundfile as sf
sys.path.insert(0, ".")
from tf_traduz import selftest
from tf_traduz.dsp import SR, resample
from tf_traduz.engine import ChannelCfg, Engine, EngineCfg
from tf_traduz.mt import FakeTranslator
from tf_traduz.offline import run_offline
from tf_traduz.tts import FakeTts

CFG = {"pt": "pt_br", "en": "en_us", "es": "es_419"}
src, parte, partes, quantas = sys.argv[1], *(int(a) for a in sys.argv[2:5])
base = "https://huggingface.co/datasets/google/fleurs/resolve/main/data"
d = Path("fleurs"); d.mkdir(exist_ok=True)


def baixa(u, f):
    for k in range(5):
        try:
            urllib.request.urlretrieve(u, f); return
        except Exception as e:  # noqa: BLE001
            print("de novo", e, flush=True); time.sleep(5)
    raise SystemExit(f"não baixei {u}")


textos, linhas = {}, []
for l, c in CFG.items():
    baixa(f"{base}/{c}/dev.tsv", d / f"{l}.tsv")
    textos[l] = {}
    for q in open(d / f"{l}.tsv", encoding="utf-8"):
        c_ = q.rstrip("\n").split("\t")
        textos[l].setdefault(c_[0], c_[2])
        if l == src:
            linhas.append(c_)
baixa(f"{base}/{CFG[src]}/audio/dev.tar.gz", d / "audio.tar.gz")
visto, meus = set(), []
for c in linhas:
    if all(c[0] in textos[l] for l in CFG) and c[0] not in visto and 8 <= len(c[2].split()) <= 45:
        visto.add(c[0]); meus.append((int(c[0]), c[1], c[-1].strip().upper()))
meus.sort()
meus = {f: (i, g) for k, (i, f, g) in enumerate(meus) if k % partes == parte}
print(f"{src}: esta parte fica com {min(quantas, len(meus))} frases", flush=True)
md = Path.home() / "tf-modelos"
selftest._ensure(md, ["pt", "en", "es"], "falso")
eng = Engine(EngineCfg(), md, translator=FakeTranslator(), tts=FakeTts())
eng.set_channels([ChannelCfg(l, l) for l in CFG])
eng.load()
pedacos, traduz = [], eng._traduz


def anota(seg, linha, grupos):
    pedacos.append({"id": seg.id, "texto": seg.text, "idioma": seg.lang, "alvo": linha.lang, "pausa": round(seg.pausa, 2),
                    "colado": seg.contiguous, "cortado": seg.cortado, "dur": round(seg.dur, 2), "quem": seg.quem,
                    "ini": int(seg.onset16), "fim": int(seg.end16), "de": int(seg.de), "junto": seg.junto, "emendou": bool(seg.emendou)})
    return traduz(seg, linha, grupos)


eng._traduz = anota
sai, t0 = [], time.time()
with tarfile.open(d / "audio.tar.gz") as tar:
    for m in tar:
        n = Path(m.name).name
        if n not in meus or len(sai) >= quantas:
            continue
        i, genero = meus[n]
        x, sr = sf.read(tar.extractfile(m), dtype="float32")
        x = x if x.ndim == 1 else x.mean(1)
        x48 = np.concatenate([np.zeros(SR // 2, np.float32), resample(x, sr, SR), np.zeros(SR, np.float32)])
        pedacos.clear()
        eng.start(); run_offline(eng, x48, tail_s=3); eng.stop()
        inteiro = eng.stt.transcribe(resample(x, sr, 16000), ["pt", "en", "es"], lang=src).texto
        sai.append({"id": i, "src": src, "genero": genero, "dur": round(len(x) / sr, 1), "textos": {l: textos[l][str(i)] for l in CFG},
                    "inteiro": inteiro, "pedacos": [dict(p) for p in pedacos]})
        um = [p for p in pedacos if p["alvo"] == pedacos[0]["alvo"]] if pedacos else []
        print(f"{len(sai):3} {time.time() - t0:5.0f} s · {len(um)} pedaços ({'/'.join(sorted({p['idioma'] for p in um}))}) · " + " | ".join(p["texto"] for p in um)[:170]
              + "".join(f"\n      {'emendou' if p['emendou'] else 'inteira'} no {k + 1}º: {p['junto'][:170]}" for k, p in enumerate(um) if p["junto"]), flush=True)
Path("lab-saida").mkdir(exist_ok=True)
json.dump(sai, open(f"lab-saida/ouvido-{src}-{parte}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
