"""Prova com cabos virtuais: o som passa por dispositivos de áudio de verdade, no ritmo do relógio.

Confere o caminho que os outros testes não alcançam: achar o dispositivo pelo nome, abrir a entrada e
as saídas, converter a taxa de amostragem e entregar cada idioma no cabo certo, na hora certa.

- Com três cabos (A = Original, B = Português, C = Inglês): a conversa de teste toca no cabo A, o programa
  escuta o cabo A e entrega os idiomas nos cabos B e C; a prova grava B e C e confere.
- Com um cabo só: primeiro a entrada (a prova toca no cabo e o programa escuta), depois a saída
  (o programa toca o Português no cabo e a prova grava).

No modo "logica" a fala é a de mentira dos testes (um tom por idioma), para o resultado não depender da
velocidade da máquina. No modo "real" entram os modelos de verdade (voz, reconhecimento e tradução);
esse modo pede os três cabos.
"""
from __future__ import annotations

import logging
import platform
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from . import __version__, audio_io
from .config import AppConfig
from .dsp import SR, resample
from .engine import ChannelCfg, Engine
from .fakes import TOM, FakeGender, FakeStt, fala, silencio, vad_energia
from .langs import LANGS, voz_padrao
from .mt import FakeTranslator
from .prioridade import som_na_frente
from .session import Session
from .tts import FakeTts

log = logging.getLogger("tf_traduz.cabos")

ATRASO = 2.0
PAUSA = 1.8
# conversa de mentira: (idioma, gênero, duração em s)
CENA_TONS = [("en", "M", 2.4), ("pt", "F", 2.4), ("en", "M", 1.8), ("es", "F", 2.4)]


# ---------------------------------------------------------------------- a conversa de mentira e a conferência
def cena_tons() -> tuple[np.ndarray, list[tuple[float, float, str, str]]]:
    """Devolve (áudio 48 kHz, marcas [(início, fim, idioma, gênero)])."""
    partes, marcas, t = [silencio(1.0)], [], 1.0
    for lang, genero, dur in CENA_TONS:
        partes += [fala(lang, dur, fem=(genero == "F")), silencio(PAUSA)]
        marcas.append((t, t + dur, lang, genero))
        t += dur + PAUSA
    partes.append(silencio(1.0))
    return np.concatenate(partes), marcas


def esperado(canal: str, marcas) -> list[tuple[str, float, float, float]]:
    """O que tem de sair no canal de um idioma: [(tipo, tom em Hz, início da fala, fim da fala)]."""
    out = []
    for a, b, lang, genero in marcas:
        if lang == canal:
            out.append(("original", TOM[lang], a, b))
        else:
            out.append(("tradução", FakeTts.tom(canal, voz_padrao(canal, genero)), a, b))
    return out


def regioes(y: np.ndarray, gap: float = 0.3) -> list[tuple[float, float]]:
    win = 480
    n = len(y) // win
    if n == 0:
        return []
    env = np.abs(y[: n * win]).reshape(n, win).max(axis=1)
    thr = max(0.004, 0.15 * float(env.max()))
    out, ini, ult = [], None, None
    for i, a in enumerate(env > thr):
        if a:
            ini = i if ini is None else ini
            ult = i
        elif ini is not None and (i - ult) * win / SR > gap:
            out.append((ini * win / SR, (ult + 1) * win / SR))
            ini = None
    if ini is not None:
        out.append((ini * win / SR, (ult + 1) * win / SR))
    return [(a, b) for a, b in out if b - a > 0.15]


def tom(y: np.ndarray, a: float, b: float) -> float:
    """Tom mais forte do trecho, com precisão melhor que 1 Hz."""
    x = y[int(a * SR): int(b * SR)]
    m = int(0.03 * SR)
    x = x[m:-m] if len(x) > 4 * m else x
    if len(x) < 512:
        return 0.0
    n = 1 << int(np.ceil(np.log2(len(x) * 4)))
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x)), n))
    freqs = np.fft.rfftfreq(n, 1 / SR)
    spec[freqs < 100] = 0.0
    spec[freqs > 1200] = 0.0             # fica de fora o segundo tom, que só marca voz feminina
    return float(freqs[int(np.argmax(spec))])


def buracos_ms(y: np.ndarray, a: float, b: float) -> float:
    """Quanto do trecho ficou mudo ou picotado (ms). Um tom contínuo não pode ter buraco nenhum."""
    x = y[int((a + 0.05) * SR): int((b - 0.05) * SR)]
    win = 240                                   # 5 ms
    n = len(x) // win
    if n < 8:
        return 0.0
    env = np.abs(x[: n * win]).reshape(n, win).max(axis=1)
    return float(np.sum(env < 0.4 * np.median(env)) * win / SR * 1000)


def confere(canal: str, y: np.ndarray, marcas, t_ref: float = 0.0, folga: float = 0.0) -> tuple[bool, list[str]]:
    """Confere a gravação de um canal: ordem, conteúdo (original ou tradução, com a voz certa) e hora.

    t_ref: em que instante da gravação a conversa começou. folga: atraso a mais aceito por causa dos
    dispositivos (latência da placa e do cabo)."""
    esp = esperado(canal, marcas)
    regs = regioes(y)
    notas, ok = [], True
    if len(regs) != len(esp):
        ok = False
        notas.append(f"✗ esperava {len(esp)} trechos de som e achei {len(regs)}: "
                     + ", ".join(f"{a:.1f}–{b:.1f} s ({tom(y, a, b):.0f} Hz)" for a, b in regs))
    for k, ((tipo, f_esp, fa, fb), (a, b)) in enumerate(zip(esp, regs)):
        f = tom(y, a, b)
        ini = a - t_ref
        if abs(f - f_esp) > 2.5:
            ok = False
            notas.append(f"✗ fala {k + 1}: esperava {tipo} ({f_esp:.0f} Hz) e saiu {f:.0f} Hz")
            continue
        furo = buracos_ms(y, a, b)
        if furo > 10:
            ok = False
            notas.append(f"✗ fala {k + 1}: o som saiu picotado ({furo:.0f} ms de buracos)")
        if tipo == "original":
            atraso = ini - fa
            certo = ATRASO - 0.3 <= atraso <= ATRASO + 0.4 + folga
            dur_ok = abs((b - a) - (fb - fa)) < 0.25
            if not (certo and dur_ok):
                ok = False
            notas.append(f"{'✓' if certo and dur_ok else '✗'} fala {k + 1}: original, {atraso:.2f} s depois do ao vivo"
                         f" (alvo {ATRASO:.1f} s), duração {b - a:.2f} s (falada {fb - fa:.2f} s)")
        else:
            depois = ini - fb
            certo = 0.0 <= depois <= 2.0 + folga
            if not certo:
                ok = False
            notas.append(f"{'✓' if certo else '✗'} fala {k + 1}: tradução com a voz certa, começou {depois:.2f} s "
                         f"depois do fim da fala")
    return ok, notas


# ---------------------------------------------------------------------- dispositivos
@dataclass
class Cabo:
    toca: audio_io.Dev      # ponta onde se toca (o Windows chama de reprodução)
    grava: audio_io.Dev     # ponta onde se grava


def acha(nome: str, kind: str) -> audio_io.Dev:
    devs = audio_io.list_devices(kind)
    n = nome.strip().lower()
    for d in devs:
        if n in (d.name.lower(), d.label.lower()):
            return d
    for d in devs:
        if n and n in d.name.lower():
            return d
    lado = "entrada" if kind == "input" else "saída"
    raise RuntimeError(f"Não achei a {lado} “{nome}”. Disponíveis: " + "; ".join(d.label for d in devs))


def cabo(spec: str) -> Cabo:
    """'Line 1' (mesmo nome nas duas pontas) ou 'nome para tocar|nome para gravar'."""
    a, _, b = spec.partition("|")
    return Cabo(acha(a, "output"), acha(b or a, "input"))


def _nch(n: int) -> int:
    # no Windows (WASAPI compartilhado) o número de canais tem de ser o do dispositivo
    return max(1, n) if sys.platform == "win32" else max(1, min(2, n))


class _Toca:
    """Toca um áudio num dispositivo, por fora do programa (faz o papel da mesa de som ou do Zoom)."""

    def __init__(self, dev: audio_io.Dev, x48: np.ndarray):
        self.dev = dev
        self.x = resample(x48, SR, dev.sr)        # mono ou estéreo
        self.pos = 0
        self.t0: Optional[float] = None
        self.stream = None

    def _cb(self, out, frames, t, status) -> None:
        if self.t0 is None:
            self.t0 = time.perf_counter()
        b = self.x[self.pos:self.pos + frames]
        out.fill(0.0)
        for c in range(min(2, out.shape[1])):
            out[:len(b), c] = b if b.ndim == 1 else b[:, c]
        self.pos += frames

    def start(self) -> None:
        self.stream = audio_io.sd().OutputStream(device=self.dev.index, samplerate=self.dev.sr,
                                                 channels=_nch(self.dev.n_out), dtype="float32", callback=self._cb)
        self.stream.start()

    def stop(self) -> None:
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None


class _Grava:
    """Grava um dispositivo, por fora do programa (faz o papel de quem escuta o canal: vMix, Zoom...)."""

    def __init__(self, dev: audio_io.Dev, estereo: bool = False, folga_s: float = 0.2):
        self.dev = dev
        self.folga_s = folga_s
        self.estereo = estereo                    # guarda os dois lados separados: (amostras, 2)
        self.blocos: list[np.ndarray] = []
        self.t0: Optional[float] = None
        self.stream = None
        self.perdas = 0                           # vezes em que o próprio gravador da prova perdeu som

    def _cb(self, indata, frames, t, status) -> None:
        if status and status.input_overflow:
            self.perdas += 1
        if self.t0 is None:
            self.t0 = time.perf_counter() - frames / self.dev.sr
        x = indata[:, : min(2, indata.shape[1])]
        self.blocos.append(x.copy() if self.estereo else x.mean(axis=1))

    def start(self) -> None:
        self.stream = audio_io.sd().InputStream(device=self.dev.index, samplerate=self.dev.sr, latency=self.folga_s,
                                                channels=_nch(self.dev.n_in), dtype="float32", callback=self._cb)
        self.stream.start()

    def espera(self, seg: float = 0.5, prazo: float = 5.0) -> None:
        """Só segue quando o gravador já está recebendo de verdade (alguns cabos demoram a acordar)."""
        fim = time.monotonic() + prazo
        while time.monotonic() < fim and self.gravado_s() < seg:
            time.sleep(0.02)

    def gravado_s(self) -> float:
        return sum(len(b) for b in self.blocos) / self.dev.sr

    def stop(self) -> np.ndarray:
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        vazio = np.zeros((0, 2) if self.estereo else 0, np.float32)
        x = np.concatenate(self.blocos) if self.blocos else vazio
        return resample(x.astype(np.float32), self.dev.sr, SR)


class GravaFora:
    """Grava o cabo em outro processo: assim a prova mede o que saiu de verdade, e não um engasgo do próprio gravador."""

    def __init__(self, spec: str, arq: Path):
        self.arq = Path(arq)
        self.sinal = self.arq.with_suffix(".parar")
        self.pronto_ = self.arq.with_suffix(".pronto")
        for f in (self.arq, self.sinal, self.pronto_):
            f.unlink(missing_ok=True)
        eu = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "tf_traduz"]
        kw = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
        self.proc = subprocess.Popen(eu + ["--gravar-cabo", spec, "--saida", str(self.arq)], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)

    def pronto(self) -> bool:
        return self.pronto_.exists()

    def stop(self) -> np.ndarray:
        self.sinal.write_text("x")
        try:
            self.proc.wait(20)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        for f in (self.sinal, self.pronto_):
            f.unlink(missing_ok=True)
        y = np.load(self.arq) if self.arq.exists() else np.zeros(0, np.float32)
        self.arq.unlink(missing_ok=True)
        return y


def gravar_cabo(spec: str, arq: Path, maximo_s: float = 900.0) -> int:
    """O outro lado de GravaFora: grava até aparecer o arquivo .parar."""
    som_na_frente()
    arq = Path(arq)
    g = _Grava(cabo(spec).grava, folga_s=0.3)
    g.start()
    fim = time.monotonic() + maximo_s
    while time.monotonic() < fim and not arq.with_suffix(".parar").exists():
        if g.gravado_s() > 0.3 and not arq.with_suffix(".pronto").exists():
            arq.with_suffix(".pronto").write_text("x")
        time.sleep(0.05)
    with open(arq, "wb") as f:
        np.save(f, g.stop())
    return 0


# ---------------------------------------------------------------------- as passadas
def _sessao_de_mentira(cfg: AppConfig) -> Session:
    tr = FakeTranslator()
    eng = Engine(cfg.engine_cfg(), None, translator=tr, stt=FakeStt(), tts=FakeTts(), gender=FakeGender(),
                 frame_fn=vad_energia)
    eng.cfg.early_s = 0.8
    eng.set_channels(cfg.channels)
    eng.load()
    return Session(cfg, Path("."), translator=tr, engine=eng)


def _passada(sess: Session, x: np.ndarray, toca_em: Optional[audio_io.Dev], gravar: dict[str, audio_io.Dev],
             dur: float) -> dict:
    """Liga os gravadores e o programa, toca a conversa (ou deixa o programa ler do arquivo) e acompanha a tela."""
    grav = {k: _Grava(d) for k, d in gravar.items()}
    for g in grav.values():
        g.start()
    time.sleep(0.4)
    sess.start()
    t_ini = time.perf_counter()
    toc = None
    try:
        if toca_em is not None:
            time.sleep(0.6)
            toc = _Toca(toca_em, x)
            toc.start()
        vistos: list[str] = []
        nivel, erros = 0.0, {}
        fim = time.time() + dur
        while time.time() < fim:
            s = sess.snapshot()
            nivel = max(nivel, float(s.get("in_level", 0.0)))
            if s.get("lang") and (not vistos or vistos[-1] != s["lang"]):
                vistos.append(s["lang"])
            if s.get("in_err"):
                erros["entrada"] = s["in_err"]
            erros.update(s.get("out_err") or {})
            time.sleep(0.05)
        snap = sess.snapshot()
        cont = {k: (getattr(o, "underflows", 0), getattr(o, "errors", 0)) for k, o in sess.outs.items()}
        entrada = sess.entrada._in
        ent = (entrada.overflows, entrada.errors) if entrada is not None else (0, 0)
    finally:
        sess.stop()
        sess.solta_audio()
        if toc is not None:
            toc.stop()
    gravado, g0 = {}, {}
    perdas = sum(g.perdas for g in grav.values())
    for k, g in grav.items():
        gravado[k] = g.stop()
        g0[k] = g.t0 if g.t0 is not None else t_ini
    return {"vistos": vistos, "nivel": nivel, "erros": erros, "snap": snap, "gravado": gravado, "g0": g0,
            "t_ini": t_ini, "saidas": cont, "entrada": ent, "perdas": perdas}


def _ref_pelo_cabo_a(r: dict, t_fala1: float) -> Optional[dict[str, float]]:
    """Em que instante de cada gravação a conversa começou, medido pelo que chegou de fato ao cabo A
    (assim a latência de quem toca a conversa não entra na conta)."""
    regs = regioes(r["gravado"]["orig"])
    if not regs:
        return None
    zero_a = regs[0][0] - t_fala1
    return {k: zero_a + (r["g0"]["orig"] - r["g0"][k]) for k in r["gravado"]}


def _linha_canais(snap: dict, cfg: AppConfig) -> str:
    por_id = {c["id"]: c for c in snap.get("channels", [])}
    return " · ".join(f"{LANGS[c.lang].nome}: {por_id[c.id]['n_pass']} originais e {por_id[c.id]['n_tts']} traduções"
                      for c in cfg.channels if c.id in por_id)


def prova(out: Path, specs: list[str], modo: str = "logica", md: Optional[Path] = None, pref: str = "auto") -> int:
    import soundfile as sf
    som_na_frente()                               # como no programa de verdade
    rel: list[str] = []
    falhas = 0

    def diz(*linhas: str) -> None:
        for l in linhas:
            print(l, flush=True)
            rel.append(l)

    def marca(ok: bool, texto: str) -> None:
        nonlocal falhas
        falhas += 0 if ok else 1
        diz(f"- {'✓' if ok else '✗'} {texto}")

    diz(f"# TF Traduz {__version__} — prova com cabos virtuais", "",
        f"- sistema: {platform.platform()} · executável: {'sim' if getattr(sys, 'frozen', False) else 'não'}",
        f"- modo: {'modelos de verdade' if modo == 'real' else 'lógica (fala de mentira, um tom por idioma)'}", "")
    for kind, rotulo in (("output", "saídas"), ("input", "entradas")):
        diz(f"- {rotulo} que o programa enxerga: " + ("; ".join(d.label for d in audio_io.list_devices(kind)) or "nenhuma"))
    diz("")
    try:
        cabos = [cabo(s) for s in specs]
    except Exception as e:  # noqa: BLE001
        diz(f"- ✗ {e}", "", "**RESULTADO: FALHOU**")
        (out / "relatorio-cabos.md").write_text("\n".join(rel), encoding="utf-8")
        return 1
    for nome_, c in zip("ABC", cabos):
        diz(f"- cabo {nome_}: toca em “{c.toca.label}” ({c.toca.n_out} canais, {c.toca.sr} Hz) · "
            f"grava de “{c.grava.label}” ({c.grava.n_in} canais, {c.grava.sr} Hz)")
    diz("")
    if modo == "real":
        if len(cabos) < 3:
            diz("- ✗ o modo real precisa de três cabos (A, B e C)", "", "**RESULTADO: FALHOU**")
            (out / "relatorio-cabos.md").write_text("\n".join(rel), encoding="utf-8")
            return 1
        falhas += _prova_real(out, cabos, md, pref, diz)
    else:
        x, marcas = cena_tons()
        dur = len(x) / SR + 4.0
        falados = [m[2] for m in marcas]

        def cfg_de(entrada: str = "", arquivo: str = "", pt: str = "", en: str = "") -> AppConfig:
            c = AppConfig(input_device=entrada, input_file=arquivo, delay_s=ATRASO, extra_langs=["es"])
            c.channels = [ChannelCfg(id="pt", lang="pt", device=pt), ChannelCfg(id="en", lang="en", device=en)]
            return c

        def confere_tela(r: dict, cfg: AppConfig, com_entrada: bool) -> None:
            if com_entrada:
                marca(r["nivel"] > 0.05, f"o programa recebeu o Original pelo cabo (pico {r['nivel']:.2f})")
            marca(r["vistos"] == falados, "a luz do idioma falado acompanhou a conversa: "
                  + " → ".join(LANGS[l].nome for l in r["vistos"]) + ("" if r["vistos"] == falados else
                                                                      f" (esperado: {' → '.join(falados)})"))
            por_id = {c["id"]: c for c in r["snap"]["channels"]}
            certo = (por_id["pt"]["n_pass"], por_id["pt"]["n_tts"], por_id["en"]["n_pass"], por_id["en"]["n_tts"]) == (1, 3, 2, 2)
            marca(certo, "cada canal recebeu o que devia — " + _linha_canais(r["snap"], cfg))
            marca(not r["erros"], "nenhum dispositivo deu erro" if not r["erros"] else f"erros: {r['erros']}")
            falhou = r["entrada"][1] + sum(e for _, e in r["saidas"].values())
            marca(falhou == 0, f"nenhuma falha dentro do áudio (entrada: {r['entrada'][0]} blocos perdidos · saídas: "
                  + ", ".join(f"{k} {u} faltas" for k, (u, _) in r["saidas"].items())
                  + f" · gravador da prova: {r['perdas']} perdas)")

        def confere_gravacao(r: dict, chave: str, canal: str, nome_cabo: str, ref: float, folga: float) -> None:
            y = r["gravado"][chave]
            sf.write(str(out / f"cabos-{chave}.mp3"), y, SR, format="MP3")
            ok, notas = confere(canal, y, marcas, ref, folga=folga)
            marca(ok, f"gravação do cabo {nome_cabo} (canal {LANGS[canal].nome}) confere")
            diz(*[f"    - {n}" for n in notas])

        if len(cabos) >= 3:
            a, b, c = cabos[:3]
            diz("## Três cabos: a conversa entra pelo cabo A; Português sai no B e Inglês no C", "")
            cfg = cfg_de(entrada=a.grava.label, pt=b.toca.label, en=c.toca.label)
            r = _passada(_sessao_de_mentira(cfg), x, a.toca, {"orig": a.grava, "pt": b.grava, "en": c.grava}, dur)
            confere_tela(r, cfg, True)
            sf.write(str(out / "cabos-original.mp3"), r["gravado"]["orig"], SR, format="MP3")
            ra = regioes(r["gravado"]["orig"])
            tons_a = [round(tom(r["gravado"]["orig"], i, f)) for i, f in ra]
            marca(tons_a == [round(TOM[m[2]]) for m in marcas], "a conversa chegou inteira ao cabo A "
                  f"({len(ra)} falas, tons {tons_a})")
            ref = _ref_pelo_cabo_a(r, marcas[0][0])
            if ref is None:
                marca(False, "não deu para medir a hora das falas (o cabo A ficou mudo)")
            else:
                # folga pequena: a latência de saída do programa e a do cabo entram na medida
                confere_gravacao(r, "pt", "pt", "B", ref["pt"], 0.5)
                confere_gravacao(r, "en", "en", "C", ref["en"], 0.5)
        else:
            a = cabos[0]
            diz("## Um cabo, 1ª parte: a conversa toca no cabo e o programa escuta", "")
            cfg = cfg_de(entrada=a.grava.label)
            r = _passada(_sessao_de_mentira(cfg), x, a.toca, {}, dur)
            confere_tela(r, cfg, True)
            diz("", "## Um cabo, 2ª parte: o programa toca o Português no cabo e a prova grava", "")
            wav = out / "cabos-conversa.wav"
            sf.write(str(wav), x, SR)
            cfg = cfg_de(arquivo=str(wav), pt=a.toca.label)
            r = _passada(_sessao_de_mentira(cfg), x, None, {"pt": a.grava}, dur)
            confere_tela(r, cfg, False)
            # aqui a referência é a partida do programa; a latência de quem grava entra na medida
            confere_gravacao(r, "pt", "pt", "A", r["t_ini"] - r["g0"]["pt"], 1.0)
        _prova_rotas(out, cabos, diz, marca)
    diz("", f"**RESULTADO: {'PASSOU' if falhas == 0 else f'FALHOU ({falhas})'}**")
    (out / "relatorio-cabos.md").write_text("\n".join(rel), encoding="utf-8")
    return 0 if falhas == 0 else 1


def _tons_estereo(seg: float) -> np.ndarray:
    """Um tom de cada lado, para saber se a esquerda e a direita chegam separadas."""
    t = np.arange(int(seg * SR)) / SR
    x = np.stack([0.4 * np.sin(2 * np.pi * 440 * t), 0.2 * np.sin(2 * np.pi * 660 * t)], axis=1).astype(np.float32)
    m = int(0.01 * SR)
    x[:m] *= np.linspace(0, 1, m, dtype=np.float32)[:, None]
    x[-m:] *= np.linspace(1, 0, m, dtype=np.float32)[:, None]
    return x


def _confere_tom_continuo(y: np.ndarray, f: float, nivel: float, seg: float) -> tuple[bool, str, float]:
    """O tom chegou inteiro, sem buraco, no nível certo? Devolve (ok, medidas, instante em que começou)."""
    regs = regioes(y)
    if not regs:
        return False, "não chegou som nenhum", 0.0
    a, b = regs[0][0], regs[-1][1]
    furo = buracos_ms(y, a, b)
    meio = y[int((a + 0.3) * SR):int((b - 0.3) * SR)]
    pico = float(np.percentile(np.abs(meio), 99.9)) if len(meio) else 0.0
    ok = len(regs) == 1 and furo <= 10 and abs(b - a - seg) < 0.35 and abs(tom(y, a + 0.3, b - 0.3) - f) < 2.5
    ok = ok and abs(20 * np.log10(max(pico, 1e-6) / nivel)) < 1.0
    return ok, (f"{b - a:.1f} s de som em {len(regs)} pedaço(s), {furo:.0f} ms de buracos, {tom(y, a + 0.3, b - 0.3):.0f} Hz, "
                f"nível {20 * np.log10(max(pico, 1e-6) / nivel):+.1f} dB"), a


def _prova_rotas(out: Path, cabos: list[Cabo], diz, marca) -> None:
    """Saída do Original e "ouvir no PC", com dispositivos de verdade."""
    import soundfile as sf
    diz("", "## Saída do ORIGINAL", "")
    if len(cabos) >= 2:
        # entra pelo cabo A e sai pelo B, sem INICIAR; no meio, liga e desliga a tradução: o som não pode piscar
        a, b = cabos[:2]
        cfg = AppConfig(input_device=a.grava.label, orig_device=b.toca.label, delay_s=ATRASO)
        cfg.channels = [ChannelCfg(id="pt", lang="pt"), ChannelCfg(id="en", lang="en")]
        sess = _sessao_de_mentira(cfg)
        ga, gb = _Grava(a.grava, True), _Grava(b.grava, True)
        x = _tons_estereo(12.0)
        try:
            sess.escuta()
            ga.start()
            gb.start()
            ga.espera()
            gb.espera()
            toc = _Toca(a.toca, x)
            toc.start()
            time.sleep(4.0)
            sess.start()
            time.sleep(4.0)
            sess.stop()
            time.sleep(6.0)
            toc.stop()
            atraso_ponte, faltas, erro = sess.rota.ponte.atraso_s(), sess.rota.ponte.faltas, sess.rota.erro
        finally:
            sess.shutdown()
        ya, yb = ga.stop(), gb.stop()
        sf.write(str(out / "cabos-rota-do-original.mp3"), yb, SR, format="MP3")
        marca(not erro, "a saída abriu" if not erro else f"a saída não abriu: {erro}")
        ok, txt, ib = _confere_tom_continuo(yb[:, 0], 440.0, 0.4, 12.0)
        marca(ok, f"lado esquerdo chegou inteiro, sem INICIAR e sem piscar ao ligar e desligar a tradução: {txt}")
        ok, txt, _ = _confere_tom_continuo(yb[:, 1], 660.0, 0.2, 12.0)
        marca(ok, f"lado direito separado do esquerdo: {txt}")
        ra = regioes(ya[:, 0])
        if ra:
            atraso = (ib + gb.t0) - (ra[0][0] + ga.t0)
            marca(atraso < 0.35, f"atraso do cabo A até o cabo B: {atraso * 1000:.0f} ms "
                  f"(a ponte entre os relógios segura {atraso_ponte * 1000:.0f} ms; faltas de som: {faltas})")
    else:
        # um cabo só: o original vem de um arquivo e sai pelo cabo
        a = cabos[0]
        wav = out / "cabos-tom.wav"
        sf.write(str(wav), _tons_estereo(8.0)[:, 0], SR)
        cfg = AppConfig(input_file=str(wav), orig_device=a.toca.label, delay_s=ATRASO)
        cfg.channels = [ChannelCfg(id="pt", lang="pt")]
        sess = _sessao_de_mentira(cfg)
        g = _Grava(a.grava, True)
        try:
            sess.escuta()
            g.start()
            g.espera()
            sess.start()
            time.sleep(10.0)
            faltas, erro = sess.rota.ponte.faltas, sess.rota.erro
            sess.stop()
        finally:
            sess.shutdown()
        y = g.stop()
        sf.write(str(out / "cabos-rota-do-original.mp3"), y, SR, format="MP3")
        marca(not erro, "a saída abriu" if not erro else f"a saída não abriu: {erro}")
        ok, txt, _ = _confere_tom_continuo(y[:, 0], 440.0, 0.4, 8.0)
        marca(ok, f"o original saiu inteiro pelo cabo: {txt} · faltas de som: {faltas}")

    diz("", "## OUVIR no PC", "")
    # o "fone" da prova é um cabo; o canal ouvido está no MUDO e sem saída nenhuma: só o PC pode ouvir
    c = cabos[-1]
    wav = out / "cabos-tom.wav"
    sf.write(str(wav), _tons_estereo(8.0)[:, 0], SR)
    cfg = AppConfig(input_file=str(wav), fone_device=c.toca.label, delay_s=ATRASO)
    cfg.channels = [ChannelCfg(id="pt", lang="pt", mute=True, force_original=True)]
    sess = _sessao_de_mentira(cfg)
    g = _Grava(c.grava)
    try:
        sess.ouve("pt")
        g.start()
        g.espera()
        sess.start()
        time.sleep(10.0)
        faltas, erro = sess.fone.ponte.faltas, sess.fone.erro
        nivel_saida = sess.snapshot()["channels"][0]["level"]
        sess.ouve("")
        fechou = not sess.fone.ativo()
        sess.stop()
    finally:
        sess.shutdown()
    y = g.stop()
    sf.write(str(out / "cabos-ouvir-no-pc.mp3"), y, SR, format="MP3")
    marca(not erro, "o fone abriu" if not erro else f"o fone não abriu: {erro}")
    ok, txt, _ = _confere_tom_continuo(y, 440.0, 0.4, 8.0)
    marca(ok and nivel_saida == 0.0, f"canal no MUDO, ouvido só no PC: {txt} · faltas de som: {faltas}")
    marca(fechou, "clicar de novo em OUVIR solta o fone")


def _prova_real(out: Path, cabos: list[Cabo], md: Path, pref: str, diz) -> int:
    """Conversa de teste com os modelos de verdade, passando pelos três cabos."""
    import soundfile as sf

    from . import selftest as st
    a, b, c = cabos[:3]
    falados = sorted({l for l, _, _ in st.CENA})
    st._ensure(md, ["pt", "en"] + falados, pref)
    tr, nota = st._translator(md, pref)
    diz(f"- tradutor: {getattr(tr, 'backend', '?')} {nota}")
    cfg = AppConfig(input_device=a.grava.label, extra_langs=[l for l in falados if l not in ("pt", "en")])
    cfg.channels = [ChannelCfg(id="pt", lang="pt", device=b.toca.label), ChannelCfg(id="en", lang="en", device=c.toca.label)]
    sess = Session(cfg, md, translator=tr)
    falhas = 0
    try:
        sess.prepare(lambda s: print("  " + s, flush=True))
        eng = sess.engine
        partes, marcas, t = [np.zeros(SR, np.float32)], [], 1.0
        for lang, genero, fala_ in st.CENA:
            v = st._voz_teste(eng, fala_, lang, genero)
            marcas.append((t, t + len(v) / SR, lang, genero, fala_))
            partes += [v, np.zeros(int(1.5 * SR), np.float32)]
            t += len(v) / SR + 1.5
        x = np.concatenate(partes)
        diz("", "## Entrada (toca no cabo A)", "", *[f"- {i:5.1f}–{f:5.1f} s · {LANGS[l].nome} · voz {g} · “{txt}”"
                                                     for i, f, l, g, txt in marcas])
        r = _passada(sess, x, a.toca, {"orig": a.grava, "pt": b.grava, "en": c.grava}, len(x) / SR + 25.0)
        sf.write(str(out / "cabos-original.mp3"), r["gravado"]["orig"], SR, format="MP3")
        r["ref"] = _ref_pelo_cabo_a(r, marcas[0][0]) or {k: 0.0 for k in r["gravado"]}
        cands = list(eng.candidates)
        for cid, nome_cabo in (("pt", "B"), ("en", "C")):
            y = r["gravado"][cid]
            sf.write(str(out / f"cabos-{cid}.mp3"), y, SR, format="MP3")
            regs = st._analisa(eng, y, cands)
            ok, notas = st._confere(cid, regs, st.CENA)
            falhas += 0 if ok else 1
            diz("", f"## Cabo {nome_cabo} — canal {LANGS[cid].nome} — {'OK' if ok else 'COM PROBLEMA'}", "",
                *[f"- {n}" for n in notas], "", "| início | fim | idioma | voz | o que saiu |", "|---|---|---|---|---|",
                *[f"| {g['ini'] - r['ref'][cid]:.1f} | {g['fim'] - r['ref'][cid]:.1f} | {g['lang']} | {g['genero']} | {g['texto']} |"
                  for g in regs])
        s = r["snap"].get("stats", {})
        diz("", "## Medidas (no ritmo do relógio, nesta máquina)", "",
            f"- ouvir {s.get('stt_ms', 0):.0f} ms · traduzir {s.get('mt_ms', 0):.0f} ms · falar {s.get('tts_ms', 0):.0f} ms",
            f"- traduções que falharam: {s.get('mt_fail', 0)} · frases descartadas: {s.get('dropped', 0)}",
            f"- erros de dispositivo: {r['erros'] or 'nenhum'}")
        if r["erros"]:
            falhas += 1
    finally:
        try:
            tr.stop()
        except Exception:  # noqa: BLE001
            pass
    return falhas
