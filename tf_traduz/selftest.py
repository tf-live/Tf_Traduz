"""Conferências sem tela: lista de dispositivos, download, autoteste, conversa de teste e prova por arquivo.

Tudo que é medido aqui vai para um relatório (relatorio.md) na pasta de saída, junto com um WAV por canal.
"""
from __future__ import annotations

import difflib
import json
import logging
import os
import platform
import re
import sys
import threading
import time
import unicodedata
from pathlib import Path

import numpy as np

from . import __version__, models
from .config import AppConfig
from .dsp import SR, median_f0, resample, trim_silence
from .engine import ChannelCfg, Engine
from .langs import LANGS
from .mt import FakeTranslator
from .offline import run_offline
from .paths import models_dir

log = logging.getLogger("tf_traduz.selftest")

# conversa de teste: (idioma, gênero, fala)
CENA = [
    ("en", "M", "Good morning everyone. Today we will talk about the results of the third quarter."),
    ("pt", "F", "Bom dia a todos. Eu vou apresentar os planos para o próximo ano."),
    ("en", "M", "Thank you. Let us start with the numbers."),
    ("es", "F", "Muchas gracias por la invitación. Estoy muy contenta de estar aquí."),
]
# palavras que precisam aparecer na saída de cada idioma, por fala
CHAVES = {
    0: {"pt": ["bom dia", "resultados", "trimestre"], "en": ["good morning", "results", "quarter"],
        "es": ["buenos", "resultados", "trimestre"], "zh": ["早上好", "季度"]},
    1: {"pt": ["bom dia", "planos", "ano"], "en": ["good morning", "plans", "year"],
        "es": ["buenos", "planes", "año"], "zh": ["早上好", "计划"]},
    2: {"pt": ["obrigad", "números"], "en": ["thank", "numbers"], "es": ["gracias", "números"], "zh": ["谢谢", "数字"]},
    3: {"pt": ["obrigad", "convite"], "en": ["thank", "invitation"], "es": ["gracias", "invitación"],
        "zh": ["谢谢", "邀请"]},
}
FALSO = {
    ("Good morning everyone.", "pt"): "Bom dia a todos.",
    ("Today we will talk about the results of the third quarter.", "pt"): "Hoje vamos falar sobre os resultados do terceiro trimestre.",
    ("Good morning everyone. Today we will talk about the results of the third quarter.", "pt"):
        "Bom dia a todos. Hoje vamos falar sobre os resultados do terceiro trimestre.",
    ("Bom dia a todos.", "en"): "Good morning everyone.",
    ("Eu vou apresentar os planos para o próximo ano.", "en"): "I will present the plans for next year.",
    ("Bom dia a todos. Eu vou apresentar os planos para o próximo ano.", "en"):
        "Good morning everyone. I will present the plans for next year.",
    ("Thank you. Let us start with the numbers.", "pt"): "Obrigado. Vamos começar pelos números.",
    ("Thank you.", "pt"): "Obrigado.", ("Let us start with the numbers.", "pt"): "Vamos começar pelos números.",
    ("Muchas gracias por la invitación.", "pt"): "Muito obrigada pelo convite.",
    ("Estoy muy contenta de estar aquí.", "pt"): "Estou muito feliz de estar aqui.",
    ("Muchas gracias por la invitación. Estoy muy contenta de estar aquí.", "pt"):
        "Muito obrigada pelo convite. Estou muito feliz de estar aqui.",
    ("Muchas gracias por la invitación.", "en"): "Thank you very much for the invitation.",
    ("Estoy muy contenta de estar aquí.", "en"): "I am very happy to be here.",
    ("Muchas gracias por la invitación. Estoy muy contenta de estar aquí.", "en"):
        "Thank you very much for the invitation. I am very happy to be here.",
}


# Frases em que o português do Brasil e o de Portugal usam palavras ou construções diferentes:
# (inglês, marcas do Brasil, marcas de Portugal)
PT_BR = [
    ("I am watching the game on my cell phone.", [r"assistindo", r"\bvendo\b", r"celular"],
     [r"\ba (ver|assistir)\b", r"telem[óo]vel"]),
    ("The bus leaves from the train station at seven.", [r"[ôo]nibus", r"\btrem\b", r"\btrens\b"],
     [r"autocarro", r"comboio"]),
    ("Please save the file and turn off the screen.", [r"arquivo", r"\btela\b"], [r"ficheiro", r"ecr[ãa]"]),
    ("Our team is working on this project right now.", [r"\bequipe\b", r"\btime\b", r"trabalhando"],
     [r"\bequipa\b", r"\ba trabalhar\b"]),
    ("We had breakfast and then went to the bathroom.", [r"caf[ée] da manh[ãa]", r"banheiro"],
     [r"pequeno[- ]almo[çc]o", r"casa de banho"]),
    ("Use the mouse to register your user name.", [r"\bmouse\b", r"registr", r"cadastr", r"usu[áa]rio"],
     [r"\brato\b", r"regist[aeo]", r"utilizador"]),
    ("The kids are eating ice cream on the sidewalk.", [r"sorvete", r"cal[çc]ada", r"comendo", r"tomando"],
     [r"\bgelado", r"\bpasseio\b", r"\ba comer\b"]),
    ("I am going to take the subway and call you later.", [r"metrô", r"\bte lig", r"ligar para voc[êe]", r"\bvou te\b"],
     [r"\bmetro\b", r"ligo-te", r"ligar-te", r"telefono-te"]),
]


def confere_pt_br(tr, com_contraste: bool = False) -> tuple[bool, str, list[str]]:
    """A tradução para o português sai no português do Brasil? Devolve (ok, resumo, linhas de detalhe)."""
    n_br = n_pt = 0
    achadas: list[str] = []
    det: list[str] = []
    for ingles, m_br, m_pt in PT_BR:
        txt = tr.translate(ingles, "en", "pt", timeout=120.0)
        t = _norm(txt)
        br = [m.group(0) for p in m_br for m in [re.search(p, t)] if m]
        pt = [m.group(0) for p in m_pt for m in [re.search(p, t)] if m]
        n_br += bool(br) and not pt
        n_pt += bool(pt)
        achadas += br
        det.append(f"{'✗' if pt else '✓' if br else '·'} “{ingles}” → “{txt}”" + (f"  (forma de Portugal: {', '.join(pt)})" if pt else ""))
    ok = n_pt == 0 and n_br >= 4
    resumo = (f"{n_br} de {len(PT_BR)} frases com palavras do Brasil ({', '.join(dict.fromkeys(achadas))}); "
              f"formas de Portugal: {n_pt}")
    if com_contraste:
        det.append("")
        det.append("Para comparar, as mesmas frases pedidas como português de Portugal (pt-PT), que o programa NÃO usa:")
        for ingles, _, _ in PT_BR[:5]:
            det.append(f"· “{ingles}” → “{tr.translate(ingles, 'en', 'pt', timeout=120.0, tgt_code='pt-PT')}”")
    return ok, resumo, det


class _Fuzzy(FakeTranslator):
    """Tradutor de mentira que acha a frase mais parecida no dicionário de teste."""

    def translate(self, texto, src, tgt, timeout=20.0, antes=("", "")):
        self.calls.append((texto, src, tgt))
        chaves = [k for k in self.tabela if k[1] == tgt]
        if not chaves:
            return f"[{tgt}] {texto}"
        melhor = max(chaves, key=lambda k: difflib.SequenceMatcher(None, k[0].lower(), texto.lower()).ratio())
        r = difflib.SequenceMatcher(None, melhor[0].lower(), texto.lower()).ratio()
        return self.tabela[melhor] if r > 0.6 else f"[{tgt}] {texto}"


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", (s or "").lower())
    return re.sub(r"\s+", " ", s)


def _regioes(y: np.ndarray, thr: float = 0.004, gap: float = 0.35) -> list[tuple[float, float]]:
    win = 480
    n = len(y) // win
    if n == 0:
        return []
    act = np.abs(y[: n * win]).reshape(n, win).max(axis=1) > thr
    out, ini, ult = [], None, None
    for i, a in enumerate(act):
        if a:
            ini = i if ini is None else ini
            ult = i
        elif ini is not None and (i - ult) * win / SR > gap:
            out.append((ini * win / SR, (ult + 1) * win / SR))
            ini = None
    if ini is not None:
        out.append((ini * win / SR, (ult + 1) * win / SR))
    return out


def _say(md, linhas: list[str]) -> None:
    for l in linhas:
        print(l, flush=True)
        md.append(l)


def _ensure(md: Path, langs: list[str], pref: str) -> None:
    need = models.needed(langs, "auto" if pref == "falso" else pref)
    if pref == "falso":
        need = [a for a in need if a.id not in ("mt", "cudart") and not a.id.startswith("llama-")]
    falta = models.missing(need, md)
    if not falta:
        return
    print(f"Baixando {models.total_size(falta) / 1e9:.2f} GB em {md} …", flush=True)
    ult = {"t": 0.0}

    def cb(a, etapa, d, t, fg, tg):
        now = time.time()
        if etapa != "baixando" or now - ult["t"] > 5:
            ult["t"] = now
            print(f"  {a.nome}: {etapa} {100 * fg / max(tg, 1):.0f}%", flush=True)

    models.install_all(falta, md, cb)


def _translator(md: Path, pref: str):
    if pref == "falso":
        return _Fuzzy(FALSO), ""
    from .session import Session
    s = Session(AppConfig(mt_pref=pref), md)
    tr = s._start_translator()
    placa = f"({tr.gpu_name}) " if getattr(tr, "gpu_name", "") else ""
    return tr, f"{placa}· {tr.ms_frase:.0f} ms por frase curta · {s.mt_note}".rstrip(" ·")


def _engine(md: Path, langs: list[str], extras: list[str], tr) -> Engine:
    from .session import Session
    cfg = AppConfig(extra_langs=extras)
    eng = Engine(cfg.engine_cfg(), md, translator=tr, stt=Session(cfg, md)._liga_ouvido())
    eng.set_channels([ChannelCfg(id=c, lang=c) for c in langs])
    eng.load(lambda s: print("  " + s, flush=True))
    return eng


def _voz_teste(eng: Engine, texto: str, lang: str, genero: str, ganho: float = 0.6) -> np.ndarray:
    from .langs import voz_padrao
    # usa uma voz diferente da padrão do programa, para o "palestrante" não ser igual à "tradução"
    sid = {"M": 6, "F": 1}[genero] if LANGS[lang].tts == "supertonic" else voz_padrao(lang, genero)
    x, sr = eng.tts.synth(texto, lang, sid)
    return resample(trim_silence(x, sr), sr, SR) * ganho


def _analisa(eng: Engine, y: np.ndarray, cands: list[str]) -> list[dict]:
    out = []
    for a, b in _regioes(y):
        clip = resample(y[int(a * SR): int(b * SR)], SR, 16000)
        o = eng.stt.transcribe(clip, cands)
        f0, n = median_f0(clip)
        # as vozes daqui são geradas e têm tom conhecido (homens até 130 Hz, mulheres de 160 para cima): medir pelo tom é uma
        # conferência independente do detector do programa
        g = None if n < 12 else "F" if f0 > 145 else "M"
        out.append({"ini": round(a, 2), "fim": round(b, 2), "lang": o.lang, "genero": g, "f0": round(f0), "texto": o.texto})
    return out


def _tem_chaves(texto: str, chaves: list[str]) -> float:
    t = _norm(texto)
    return sum(1 for k in chaves if _norm(k) in t) / max(1, len(chaves))


def _confere(canal: str, regs: list[dict], cena: list[tuple[str, str, str]]) -> tuple[bool, list[str]]:
    """Cada fala da cena precisa aparecer no canal, na ordem, no idioma do canal e com a voz do gênero certo."""
    ok = True
    notas = []
    i = 0
    for k, (lang, genero, _fala) in enumerate(cena):
        chaves = CHAVES[k].get(canal, [])
        achou = None
        junto = ""
        j0 = i
        while i < len(regs):
            junto = (junto + " " + regs[i]["texto"]).strip()
            i += 1
            if _tem_chaves(junto, chaves) >= 0.5:
                achou = regs[j0:i]
                break
        tipo = "original" if lang == canal else "tradução"
        if achou is None:
            ok = False
            notas.append(f"✗ fala {k + 1} ({tipo}): não encontrei {chaves} na saída")
            i = j0
            continue
        idiomas = {r["lang"] for r in achou}
        generos = [r["genero"] for r in achou if r["genero"]]
        errado_g = [g for g in generos if g != genero]
        if idiomas != {canal}:
            ok = False
            notas.append(f"✗ fala {k + 1} ({tipo}): saiu em {sorted(idiomas)}, esperado {canal}")
        elif len(errado_g) > len(generos) / 2:
            ok = False
            notas.append(f"✗ fala {k + 1} ({tipo}): voz {generos}, esperado {genero}")
        else:
            notas.append(f"✓ fala {k + 1} ({tipo}, voz {genero}): {achou[0]['ini']:.1f}–{achou[-1]['fim']:.1f} s")
    return ok, notas


def e2e(md: Path, out: Path, langs: list[str], extras: list[str], pref: str, realtime: bool) -> int:
    import soundfile as sf
    rel: list[str] = []
    _say(rel, [f"# TF Traduz {__version__} — conversa de teste", "",
               f"- sistema: {platform.platform()} · Python {platform.python_version()}",
               f"- canais: {', '.join(langs)} · idiomas extras na entrada: {', '.join(extras) or '—'}",
               f"- relógio: {'real' if realtime else 'virtual (processamento conta como instantâneo)'}", ""])
    falados = sorted({l for l, _, _ in CENA})
    extras = [e for e in dict.fromkeys(extras + falados) if e not in langs]
    _ensure(md, langs + falados, pref)
    t0 = time.time()
    tr, nota = _translator(md, pref)
    _say(rel, [f"- tradutor: {getattr(tr, 'backend', '?')} (subiu em {time.time() - t0:.1f} s) {nota}"])
    br_ok = True
    try:
        if pref != "falso" and "pt" in langs:
            br_ok, resumo, det = confere_pt_br(tr, com_contraste=True)
            _say(rel, ["", f"## Português do Brasil — {'OK' if br_ok else 'COM PROBLEMA'}", "", f"- {resumo}", ""]
                 + [f"- {d}" if d else "" for d in det])
        eng = _engine(md, langs, extras, tr)
        partes, marcas, t = [np.zeros(SR, np.float32)], [], 1.0
        for lang, genero, fala in CENA:
            a = _voz_teste(eng, fala, lang, genero)
            marcas.append((t, t + len(a) / SR, lang, genero, fala))
            partes += [a, np.zeros(int(1.2 * SR), np.float32)]
            t += len(a) / SR + 1.2
        x = np.concatenate(partes)
        sf.write(str(out / "entrada-original.mp3"), x, SR, format="MP3")
        _say(rel, ["", "## Entrada (Original)", ""] + [f"- {a:5.1f}–{b:5.1f} s · {LANGS[l].nome} · voz {g} · “{f}”" for a, b, l, g, f in marcas])
        eng.start()
        t0 = time.time()
        outs, _ = run_offline(eng, x, realtime=realtime)
        dt = time.time() - t0
        eng.stop()
        cands = list(eng.candidates)
        tudo_ok = br_ok
        res = {}
        for cid, y in outs.items():
            sf.write(str(out / f"saida-{cid}.mp3"), y, SR, format="MP3")
            regs = _analisa(eng, y, cands)
            ok, notas = _confere(cid, regs, CENA)
            tudo_ok &= ok
            res[cid] = regs
            _say(rel, ["", f"## Canal {LANGS[cid].nome} — {'OK' if ok else 'COM PROBLEMA'}", ""] + [f"- {n}" for n in notas] + ["",
                 "| início | fim | idioma | voz | tom | o que saiu |", "|---|---|---|---|---|---|"] +
                 [f"| {r['ini']:.1f} | {r['fim']:.1f} | {r['lang']} | {r['genero']} | {r['f0']} Hz | {r['texto']} |" for r in regs])
        st = eng.stats
        _say(rel, ["", "## Medidas", "", f"- áudio de entrada: {len(x) / SR:.1f} s · processado em {dt:.1f} s",
                   f"- último trecho: ouvir {st['stt_ms']:.0f} ms · traduzir {st['mt_ms']:.0f} ms · falar {st['tts_ms']:.0f} ms",
                   f"- trechos: {st['segs']} · traduções que falharam: {st['mt_fail']} · frases descartadas: {st['dropped']}",
                   f"- avisos: {eng.errors or 'nenhum'}", "", f"**RESULTADO: {'PASSOU' if tudo_ok else 'FALHOU'}**"])
        (out / "resultado.json").write_text(json.dumps({"ok": tudo_ok, "canais": res, "stats": st}, ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        try:
            tr.stop()
        except Exception:  # noqa: BLE001
            pass
    (out / "relatorio.md").write_text("\n".join(rel), encoding="utf-8")
    return 0 if tudo_ok else 1


# Um podcast: gente falando sem parar, com respiradas curtas no meio das frases, e um convidado que fala inglês duas vezes.
# (idioma, voz, gênero, pedaços separados por uma respirada)
PODCAST = [
    ("pt", 6, "M", ["Então, cara, quando a gente começou a fazer transmissão ao vivo,", "não tinha nada disso que tem hoje,",
                    "era uma câmera só, um notebook velho,", "e a internet caía no meio do evento."]),
    ("pt", 1, "F", ["Eu lembro de um dia que o palestrante começou a falar,", "e o som simplesmente sumiu da transmissão."]),
    ("pt", 6, "M", ["Pois é, na sala estava tudo perfeito,", "mas quem estava em casa não ouvia absolutamente nada.",
                    "Aí o cliente veio correndo, desesperado,", "e eu descobri que o problema era um botão de mudo."]),
    ("pt", 1, "F", ["E depois disso, o que vocês mudaram no trabalho?"]),
    ("pt", 6, "M", ["Depois disso, a gente passou a ter sempre uma pessoa ouvindo a transmissão com fone,", "do começo até o fim do evento."]),
    ("en", 7, "M", ["That is so true. We had the same problem in London last year,", "and nobody noticed for almost ten minutes."]),
    ("pt", 1, "F", ["Dez minutos sem som é uma eternidade!", "E ninguém avisou vocês nesse tempo todo?"]),
    ("en", 7, "M", ["Nobody at all."]),           # resposta de 1 segundo: vale a lembrança de que ele fala inglês
    ("pt", 1, "F", ["E qual foi o maior evento que vocês já fizeram?"]),
    ("pt", 6, "M", ["Na sala foram umas três mil pessoas,", "e pela internet passou de cinquenta mil acessos ao mesmo tempo."]),
]


def _ritmo_da_maquina(eng: Engine, langs: list[str]) -> tuple[float, str]:
    """Quantas vezes mais devagar o relógio tem de andar para esta máquina passar pelo mesmo aperto que um computador com placa
    de vídeo: lá, conferir o idioma, ouvir, traduzir para todos e falar levam uns 1,5 s por frase (no log do Tiago, com quatro
    canais, cada tradução leva 0,56 s).

    Mede com as três coisas rodando juntas, como na conversa: no processador uma atrapalha a outra, e a tradução fica até 4 vezes
    mais lenta do que sozinha. Na placa de vídeo isso não acontece."""
    from concurrent.futures import ThreadPoolExecutor
    texto = "Depois disso, a gente passou a ter sempre alguém ouvindo."
    x, sr = eng.tts.synth(texto, "pt", 6)
    clip = resample(trim_silence(x, sr), sr, 16000)
    outros = [l for l in langs if l != "pt"]
    acabou, tempos = threading.Event(), {"ouvir": [], "falar": []}

    def ouve() -> None:
        eng.stt.identify(clip[:19200], langs)
        eng.stt.transcribe(clip, langs)

    def repete(nome: str, f) -> None:
        while not acabou.is_set() or not tempos[nome]:
            t0 = time.time()
            f()
            tempos[nome].append(time.time() - t0)

    with ThreadPoolExecutor(len(outros)) as p, ThreadPoolExecutor(len(outros)) as q:
        traduz = lambda: list(p.map(lambda l: eng.translator.translate(texto, "pt", l, timeout=300.0), outros))      # noqa: E731
        frases = traduz()
        fala = lambda: list(q.map(lambda i: eng.tts.synth(frases[i], outros[i], 49 if outros[i] == "zh" else 6), range(len(outros))))      # noqa: E731
        juntos = [threading.Thread(target=repete, args=a, daemon=True) for a in (("ouvir", ouve), ("falar", fala))]
        for t in juntos:
            t.start()
        t0 = time.time()
        for _ in range(3):
            traduz()
        d = [(time.time() - t0) / 3]
        acabou.set()
        for t in juntos:
            t.join()
    d += [float(np.mean(tempos[n])) for n in ("ouvir", "falar")]
    return float(min(1.0, 1.5 / sum(d))), "traduzir para todos {:.1f} s, ouvir {:.1f} s, falar {:.1f} s".format(*d)


def _original_no_canal(y: np.ndarray, x: np.ndarray) -> list[tuple[float, float]]:
    """Onde o som original aparece num canal: [(instante no canal, instante no original)], de 0,2 em 0,2 s.

    Compara a forma da onda, e não a fala: serve de prova de que nem um pedaço do original vazou para uma tradução."""
    sr = 8000
    y, x = resample(y, SR, sr), resample(x, SR, sr)
    n, busca = int(0.4 * sr), 14 * sr
    e = np.concatenate([[0.0], np.cumsum(x.astype(np.float64) ** 2)])
    achou = []
    for a in range(0, len(y) - n, int(0.2 * sr)):
        w = y[a: a + n]
        forca = float(np.sqrt(np.sum(w.astype(np.float64) ** 2)))
        if forca < 0.004 * np.sqrt(n):
            continue
        ini = max(0, a - busca)
        t = x[ini: min(len(x), a + n)]
        if len(t) <= n:
            continue
        m = 1 << int(np.ceil(np.log2(len(t) + n)))
        c = np.fft.irfft(np.fft.rfft(t, m) * np.conj(np.fft.rfft(w, m)), m)[: len(t) - n + 1]
        ref = np.sqrt(np.maximum(e[ini + n: ini + len(t) + 1] - e[ini: ini + len(t) - n + 1], 1e-9))
        k = int(np.argmax(c / ref))
        if c[k] / ref[k] / forca > 0.6:
            achou.append((a / sr, (ini + k) / sr))
    # duas vozes no mesmo tom se parecem por um instante; o original de verdade segue junto, no mesmo passo
    junto = lambda p, q: abs(abs(p[0] - q[0]) - 0.2) < 0.01 and abs((p[0] - p[1]) - (q[0] - q[1])) < 0.01      # noqa: E731
    return [p for i, p in enumerate(achou) if (i and junto(achou[i - 1], p)) or (i + 1 < len(achou) and junto(p, achou[i + 1]))]


def conversa(md: Path, out: Path, langs: list[str], pref: str, ritmo: float) -> int:
    """A situação de um evento de verdade: conversa sem pausa e vários idiomas ao mesmo tempo, no ritmo do relógio.

    ritmo abaixo de 1 = câmera lenta, para um computador sem placa de vídeo passar pela mesma situação que um com placa.
    ritmo 0 = mede esta máquina e escolhe.
    Os atrasos do relatório são em segundos de áudio, isto é, os que o público ouviria."""
    import soundfile as sf
    rel: list[str] = []
    _say(rel, [f"# TF Traduz {__version__} — conversa sem pausa", "", f"- sistema: {platform.platform()}",
               f"- canais: {', '.join(langs)}"])
    _ensure(md, langs, pref)
    tr, nota = _translator(md, pref)
    problemas: list[str] = []
    try:
        eng = _engine(md, langs, [], tr)
        _say(rel, [f"- tradutor: {getattr(tr, 'backend', '?')} {nota}", f"- reconhecimento: {eng.stt.onde} {eng.stt.nome}"])
        if ritmo <= 0:
            ritmo, medida = _ritmo_da_maquina(eng, langs)
            _say(rel, [f"- uma frase nesta máquina, com tudo rodando junto: {medida}"])
        _say(rel, [f"- ritmo do relógio: {ritmo:.3f}"])
        rng = np.random.default_rng(3)
        partes, falas, t = [np.zeros(SR, np.float32)], [], 1.0
        for lang, sid, g, pedacos in PODCAST:
            for k, txt in enumerate(pedacos):
                x, sr = eng.tts.synth(txt, lang, sid)
                a = resample(trim_silence(x, sr, pad_ms=10), sr, SR) * 0.6
                partes += [a, np.zeros(int(rng.uniform(0.10, 0.28) * SR), np.float32)]
                falas.append((t, lang, g, txt, t + len(a) / SR))
                t += (len(a) + len(partes[-1])) / SR
            partes.append(np.zeros(int(0.35 * SR), np.float32))
            t += 0.35
        x = np.concatenate(partes)
        x = x + (0.0008 * rng.standard_normal(len(x))).astype(np.float32)       # chiado de sala
        sf.write(str(out / "podcast-original.mp3"), x, SR, format="MP3")
        atrasos: dict[str, dict[int, tuple]] = {c: {} for c in langs}

        def olha(agora: float) -> None:
            for ch in eng.channels:
                it = ch.items[0] if ch.items else None
                if it is not None and it.kind == "tts" and it.started and it.seg_id not in atrasos[ch.cid]:
                    atrasos[ch.cid][it.seg_id] = (agora, ch.atraso_s, it.velocidade, it.text)
        eng.start()
        t0 = time.time()
        outs, linha = run_offline(eng, x, realtime=True, ritmo=ritmo, on_block=olha)
        dt = time.time() - t0
        chs = {c.cid: c for c in eng.channels}
        eng.stop()
        _say(rel, [f"- {len(x) / SR:.0f} s de conversa em {dt:.0f} s de relógio · ouvir {eng.stats['stt_ms']:.0f} ms, traduzir "
                   f"{eng.stats['mt_ms']:.0f} ms, falar {eng.stats['tts_ms']:.0f} ms", "", "## O que foi dito", ""]
             + [f"- {a:5.1f} s · {LANGS[l].nome} · voz {g} · {f}" for a, l, g, f, _ in falas])
        for cid in langs:
            y, ch = outs[cid], chs[cid]
            sf.write(str(out / f"podcast-{cid}.mp3"), y, SR, format="MP3")
            regs = _analisa(eng, y, langs)
            fora = [r for r in regs if r["lang"] != cid and r["fim"] - r["ini"] > 2.0 and r["texto"]]
            orig = _original_no_canal(y, x)
            vazou = [(q, z) for q, z in orig if any(l != cid and min(z + 0.4, t1) - max(z, t0) > 0.1 for t0, l, _, _, t1 in falas)]
            a = np.array([v[1] for v in atrasos[cid].values()]) if atrasos[cid] else np.zeros(1)
            if ch.n_perdidas:
                problemas.append(f"{cid}: {ch.n_perdidas} frases puladas")
            if vazou:
                problemas.append(f"{cid}: o original de outro idioma vazou por {0.2 * len(vazou):.1f} s, em {vazou[0][0]:.1f} s")
            if fora:
                problemas.append(f"{cid}: saiu fala em outro idioma: " + "; ".join(f"{r['ini']:.1f} s {r['lang']} “{r['texto'][:60]}”" for r in fora))
            if atrasos[cid] and np.median(a) > 8.0:
                problemas.append(f"{cid}: atraso mediano de {np.median(a):.1f} s")
            _say(rel, ["", f"## Canal {LANGS[cid].nome}", "",
                       f"- {ch.n_tts} traduções, {ch.n_pass} trechos no original, {ch.n_perdidas} puladas · atraso da tradução: "
                       f"mediano {np.median(a):.1f} s, máximo {a.max():.1f} s",
                       f"- original neste canal: {0.2 * len(orig):.0f} s, dos quais {0.2 * len(vazou):.1f} s de outro idioma",
                       "", "| sai em | atraso | velocidade | texto |", "|---|---|---|---|"]
                 + [f"| {v[0]:.1f} | {v[1]:.1f} | {v[2]:.2f} | {v[3]} |" for v in atrasos[cid].values()])
        modos = {c: [q["modes"][c] for q in linha] for c in langs}
        for c in langs:
            trocas = [m for m, n in zip(modos[c], modos[c][1:]) if m != n and n in ("original", "traducao") and m in ("original", "traducao")]
            _say(rel, [f"- {LANGS[c].nome}: {len(trocas)} trocas entre original e tradução"])
        sem_repetir = lambda v: [b for a, b in zip([None] + v, v) if a != b]      # noqa: E731
        ouviu, certo = sem_repetir([q["lang"] for q in linha if q["lang"]]), sem_repetir([q[1] for q in falas])
        _say(rel, [f"- idioma falado, pelo programa: {' → '.join(ouviu) or 'nenhum'}"])
        if ouviu != certo:
            problemas.append(f"o idioma falado, pelo programa, foi {' → '.join(ouviu)}; o certo é {' → '.join(certo)}")
    finally:
        tr.stop()
    _say(rel, ["", f"**RESULTADO: {'PASSOU' if not problemas else 'COM PROBLEMA'}**", ""] + [f"- ✗ {p}" for p in problemas])
    (out / "relatorio.md").write_text("\n".join(rel), encoding="utf-8")
    return 0 if not problemas else 1


def selftest(md: Path, out: Path, pref: str) -> int:
    import soundfile as sf
    rel: list[str] = []
    falhas = 0

    def passo(nome: str, fn):
        nonlocal falhas
        t0 = time.time()
        try:
            det = fn() or ""
            _say(rel, [f"- ✓ {nome} ({time.time() - t0:.1f} s) {det}"])
            return True
        except Exception as e:  # noqa: BLE001
            falhas += 1
            log.exception("passo falhou: %s", nome)
            _say(rel, [f"- ✗ {nome}: {type(e).__name__}: {e}"])
            return False

    _say(rel, [f"# TF Traduz {__version__} — autoteste", "", f"- sistema: {platform.platform()} · Python {platform.python_version()}",
               f"- executável: {'sim' if getattr(sys, 'frozen', False) else 'não (rodando do código)'}", ""])
    estado: dict = {}

    def p_libs():
        import sherpa_onnx
        import soxr  # noqa: F401
        from PySide6 import QtCore
        from .numeros import falavel
        assert falavel("R$ 250,00", "pt") == "duzentos e cinquenta reais", "números por extenso não funcionam"
        return f"sherpa-onnx {sherpa_onnx.__version__}, Qt {QtCore.qVersion()}, numpy {np.__version__}"

    def p_audio():
        from . import audio_io
        i, o = audio_io.list_devices("input"), audio_io.list_devices("output")
        return f"{len(i)} entradas, {len(o)} saídas, {sum(1 for d in o if d.is_vac)} cabos virtuais"

    def p_models():
        _ensure(md, ["pt", "en"], pref)
        return f"em {md}"

    def p_tr():
        estado["tr"], nota = _translator(md, pref)
        return f"{getattr(estado['tr'], 'backend', '?')} {nota}"

    def p_mt():
        t0 = time.time()
        txt = estado["tr"].translate("Good morning everyone. Today we will talk about the results.", "en", "pt")
        estado["pt"] = txt
        assert _tem_chaves(txt, ["bom dia", "resultados"]) >= 0.5, f"tradução estranha: {txt!r}"
        return f"→ “{txt}” em {(time.time() - t0) * 1000:.0f} ms"

    def p_br():
        ok, resumo, det = confere_pt_br(estado["tr"])
        assert ok, resumo + " | " + " | ".join(d for d in det if d.startswith("✗"))
        return resumo

    def p_eng():
        estado["eng"] = _engine(md, ["pt", "en"], [], estado["tr"])

    def p_tts_stt():
        eng = estado["eng"]
        res = []
        from .langs import voz_padrao
        for g, sid in (("M", voz_padrao("pt", "M")), ("F", voz_padrao("pt", "F"))):
            t0 = time.time()
            x, sr = eng.tts.synth(estado["pt"], "pt", sid)
            t_tts = time.time() - t0
            clip = resample(trim_silence(x, sr), sr, 16000)
            t0 = time.time()
            o = eng.stt.transcribe(clip, ["pt", "en"])
            t_stt = time.time() - t0
            sim = difflib.SequenceMatcher(None, _norm(o.texto), _norm(estado["pt"])).ratio()
            # homem ou mulher se confere com vozes que não deixam dúvida (a feminina padrão, F3, é das mais graves)
            y, sr2 = eng.tts.synth(estado["pt"], "pt", 8 if g == "M" else 1)
            det, placar, f0 = eng.gender.detect(resample(trim_silence(y, sr2), sr2, 16000))
            assert o.lang == "pt", f"idioma detectado {o.lang}"
            assert sim > 0.7, f"entendeu “{o.texto}”"
            assert det == g, f"voz {g} detectada como {det} (placar {placar:+.1f}, tom {f0:.0f} Hz)"
            sf.write(str(out / f"voz-{g}.mp3"), x, sr, format="MP3")
            res.append(f"voz {g}: falar {t_tts * 1000:.0f} ms, ouvir {t_stt * 1000:.0f} ms, tom {f0:.0f} Hz")
        return " · ".join(res)

    def p_ouvido():
        """O reconhecimento novo, com o modelo de verdade. Aqui no processador: é lento, mas é o mesmo programa e as mesmas
        bibliotecas que rodam na placa de vídeo."""
        from . import ouvido
        from .mt import find_server
        exe = ouvido.acha_programa()
        assert exe is not None, "o tf-ouvido não veio no pacote"
        srv = find_server(models.llama_dir(md, "win-cpu" if sys.platform == "win32" else models.translator_chain("cpu")[0][0]))
        o = ouvido.Ouvido(exe, md / ouvido.MODELO, srv.parent, placa=False, fios=os.cpu_count() or 2, log_path=out / "ouvido.log")
        o.espera = 400.0
        try:
            o.start(400.0)
            o.confere()
            eng = estado["eng"]
            x, sr = eng.tts.synth("That is so true, we had the same problem last year.", "en", 6)
            clip = resample(trim_silence(x, sr), sr, 16000)
            C = ["pt", "en", "es", "zh"]
            # vinha em português e agora falam inglês: som e memória discordam, então ele escreve nos dois idiomas e decide
            r = o.transcribe(clip, C, antes={"pt": 0.88, "en": 0.04, "es": 0.04, "zh": 0.04})
            assert r.lang == "en" and "problem" in r.texto.lower(), f"não trocou para o inglês: {r}"
            assert set(r.apoio) == {"pt", "en"} and r.apoio["en"] > r.apoio["pt"], f"não comparou os dois idiomas: {r}"
        finally:
            o.stop()
        return f"entendeu a frase gravada ({o.ms_prova / 1000:.0f} s no processador daqui) e percebeu a troca para o inglês: “{r.texto}”"

    def p_fluxo():
        eng = estado["eng"]
        a = _voz_teste(eng, "Thank you very much. See you tomorrow.", "en", "F")
        x = np.concatenate([np.zeros(SR, np.float32), a, np.zeros(SR, np.float32)])
        eng.start()
        outs, _ = run_offline(eng, x)
        eng.stop()
        rp = _analisa(eng, outs["pt"], ["pt", "en"])
        re_ = _analisa(eng, outs["en"], ["pt", "en"])
        sf.write(str(out / "fluxo-pt.mp3"), outs["pt"], SR, format="MP3")
        assert rp and all(r["lang"] == "pt" for r in rp), f"canal PT: {rp}"
        assert re_ and all(r["lang"] == "en" for r in re_), f"canal EN: {re_}"
        assert sum(1 for r in rp if r["genero"] == "F") >= len(rp) / 2, f"voz no canal PT: {[r['genero'] for r in rp]}"
        return f"PT ouviu “{' '.join(r['texto'] for r in rp)}” · EN ouviu o original"

    passo("bibliotecas", p_libs)
    passo("dispositivos de áudio", p_audio)
    if passo("modelos instalados", p_models) and passo("tradutor no ar", p_tr):
        try:
            passo("tradução inglês → português", p_mt)
            if pref != "falso":
                passo("a tradução sai em português do Brasil", p_br)
            if passo("motor carregado", p_eng):
                passo("voz e reconhecimento (ida e volta)", p_tts_stt)
                from .ouvido import acha_programa
                if sys.platform == "win32" or acha_programa() is not None:
                    passo("reconhecimento da placa de vídeo", p_ouvido)
                passo("fluxo completo (inglês entra, português e inglês saem)", p_fluxo)
        finally:
            try:
                estado["tr"].stop()
            except Exception:  # noqa: BLE001
                pass
    _say(rel, ["", f"**RESULTADO: {'PASSOU' if falhas == 0 else f'FALHOU ({falhas})'}**"])
    (out / "relatorio.md").write_text("\n".join(rel), encoding="utf-8")
    return 0 if falhas == 0 else 1


def render(md: Path, out: Path, path: str, langs: list[str], extras: list[str], pref: str, realtime: bool) -> int:
    import soundfile as sf
    from .audio_io import load_audio_file
    _ensure(md, langs, pref)
    tr, nota = _translator(md, pref)
    try:
        eng = _engine(md, langs, extras, tr)
        x = load_audio_file(path)
        print(f"Áudio: {len(x) / SR:.1f} s. Processando…", flush=True)
        eng.start()
        outs, _ = run_offline(eng, x, realtime=realtime,
                              on_block=None)
        eng.stop()
        for cid, y in outs.items():
            dest = out / f"{Path(path).stem}-{cid}.wav"
            sf.write(str(dest), y, SR)
            print("gravado:", dest, flush=True)
    finally:
        tr.stop()
    return 0


def run(a) -> int:
    from .app import setup_logging
    setup_logging()
    md = Path(a.modelos) if a.modelos else models_dir()
    out = Path(a.saida)
    out.mkdir(parents=True, exist_ok=True)
    langs = [c.strip() for c in a.idiomas.split(",") if c.strip() in LANGS]
    extras = [c.strip() for c in a.falados.split(",") if c.strip() in LANGS]
    try:
        if a.dispositivos:
            from . import audio_io
            for kind, nome_ in (("input", "ENTRADAS"), ("output", "SAÍDAS")):
                print(nome_)
                for d in audio_io.list_devices(kind):
                    print(f"  {d.label} · {d.n_in if kind == 'input' else d.n_out} canais · {d.sr} Hz" + (" · cabo virtual" if d.is_vac else ""))
            return 0
        if a.baixar and a.tudo:
            t0 = time.time()
            models.install_all(models.tudo_para_windows(), md,
                               lambda at, etapa, d, t, fg, tg: etapa == "pronto" and print(f"  {at.nome}: pronto", flush=True))
            print(f"Tudo o que vai no instalador está em {md} ({time.time() - t0:.0f} s)")
            return 0
        if a.baixar:
            _ensure(md, langs, a.tradutor)
            print("Modelos prontos em", md)
            return 0
        if a.cabos:
            from . import cabos
            if not a.cabo_a:
                print("Diga o cabo: --cabo-a \"Line 1\" (e, para a prova completa, --cabo-b e --cabo-c).")
                return 2
            specs = [s for s in (a.cabo_a, a.cabo_b, a.cabo_c) if s]
            return cabos.prova(out, specs if len(specs) == 3 else specs[:1], a.cabos_modo, md, a.tradutor)
        if a.selftest:
            return selftest(md, out, a.tradutor)
        if a.conversa:
            return conversa(md, out, langs, a.tradutor, a.ritmo)
        if a.e2e:
            return e2e(md, out, langs, extras, a.tradutor, a.tempo_real)
        if a.arquivo:
            return render(md, out, a.arquivo, langs, extras, a.tradutor, a.tempo_real)
    except Exception as e:  # noqa: BLE001
        log.exception("falhou")
        (out / "relatorio.md").write_text(f"# TF Traduz — erro\n\n{type(e).__name__}: {e}\n", encoding="utf-8")
        print(f"ERRO: {type(e).__name__}: {e}", flush=True)
        return 2
    return 0
