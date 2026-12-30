"""Laboratório: fala de verdade em inglês (FLEURS, CC-BY 4.0) passa pelo detector de fala e pelo reconhecimento do programa.
Guarda os pedaços como o motor os entrega ao tradutor, a frase certa em inglês e a tradução profissional em português do Brasil.
uso: ouvir.py <parte> <de quantas> <frases por parte>"""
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

parte, partes, quantas = (int(a) for a in sys.argv[1:4])
base = "https://huggingface.co/datasets/google/fleurs/resolve/main/data"
d = Path("fleurs"); d.mkdir(exist_ok=True)


def baixa(u, f):
    for k in range(5):
        try:
            urllib.request.urlretrieve(u, f); return
        except Exception as e:  # noqa: BLE001
            print("de novo", e, flush=True); time.sleep(5)
    raise SystemExit(f"não baixei {u}")


baixa(f"{base}/en_us/dev.tsv", d / "en.tsv"); baixa(f"{base}/pt_br/dev.tsv", d / "pt.tsv"); baixa(f"{base}/en_us/audio/dev.tar.gz", d / "en.tar.gz")
pt = {}
for l in open(d / "pt.tsv", encoding="utf-8"):
    c = l.rstrip("\n").split("\t")
    pt.setdefault(c[0], c[2])
en, visto = [], set()
for l in open(d / "en.tsv", encoding="utf-8"):
    c = l.rstrip("\n").split("\t")
    if c[0] in pt and c[0] not in visto and 8 <= len(c[2].split()) <= 45:
        visto.add(c[0]); en.append((int(c[0]), c[1], c[2], c[-1].strip().upper()))
en.sort()
meus = {f: (i, t, g) for k, (i, f, t, g) in enumerate(en) if k % partes == parte}
print(f"{len(en)} frases com tradução; esta parte fica com {min(quantas, len(meus))}", flush=True)
md = Path.home() / "tf-modelos"
selftest._ensure(md, ["pt", "en"], "falso")
eng = Engine(EngineCfg(), md, translator=FakeTranslator(), tts=FakeTts())
eng.set_channels([ChannelCfg("pt", "pt"), ChannelCfg("en", "en")])
eng.load()
pedacos, traduz = [], eng._traduz


def anota(seg, linha, grupos):
    pedacos.append({"id": seg.id, "texto": seg.text, "idioma": seg.lang, "alvo": linha.lang, "pausa": round(seg.pausa, 2),
                    "colado": seg.contiguous, "cortado": seg.cortado, "dur": round(seg.dur, 2), "quem": seg.quem,
                    "ini": round(seg.onset16 / 16000, 2), "fim": round(seg.end16 / 16000, 2)})
    return traduz(seg, linha, grupos)


eng._traduz = anota
sai, t0 = [], time.time()
with tarfile.open(d / "en.tar.gz") as tar:
    for m in tar:
        n = Path(m.name).name
        if n not in meus or len(sai) >= quantas:
            continue
        i, texto, genero = meus[n]
        x, sr = sf.read(tar.extractfile(m), dtype="float32")
        x = x if x.ndim == 1 else x.mean(1)
        x48 = np.concatenate([np.zeros(SR // 2, np.float32), resample(x, sr, SR), np.zeros(SR, np.float32)])
        pedacos.clear()
        eng.start(); run_offline(eng, x48, tail_s=3); eng.stop()
        inteiro = eng.stt.transcribe(resample(x, sr, 16000), ["pt", "en"]).texto
        sai.append({"id": i, "genero": genero, "dur": round(len(x) / sr, 1), "en": texto, "pt": pt[str(i)], "inteiro": inteiro,
                    "pedacos": [dict(p) for p in pedacos]})
        print(f"{len(sai):3} {time.time() - t0:5.0f} s · {len(pedacos)} pedaços · " + " | ".join(p["texto"] for p in pedacos)[:150], flush=True)
Path("lab-saida").mkdir(exist_ok=True)
json.dump(sai, open(f"lab-saida/ouvido-{parte}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
