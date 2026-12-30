"""Uma conversa como as de verdade: gente falando sem parar, quatro canais ao mesmo tempo, e cada etapa levando o tempo que
leva num computador com placa de vídeo. O relógio anda 8 vezes mais depressa, com os tempos encolhidos na mesma medida.

É a situação em que a 0.1.6 falhava: a fila crescia, a tradução passava de 12 s e o canal voltava para o original."""
import threading
import time

import numpy as np
import pytest

from tf_traduz.channel import FADE, ChannelOut, Item
from tf_traduz.dsp import SR
from tf_traduz.engine import ChannelCfg, Engine, EngineCfg
from tf_traduz.fakes import TOM, FakeGender, FakeStt, fala, silencio, vad_energia
from tf_traduz.langs import letras_por_segundo
from tf_traduz.mt import FakeTranslator
from tf_traduz.offline import run_offline
from tf_traduz.ring import Ring

RITMO = 8.0
TAMANHO = {"pt": 1.0, "en": 0.95, "es": 1.05, "zh": 1.0}      # quanto a tradução dura em relação à fala, em cada idioma


class SttNoTempo(FakeStt):
    def __init__(self, idioma_s=0.15, texto_s=0.35):
        super().__init__()
        self.idioma_s, self.texto_s = idioma_s, texto_s

    def identify(self, x16, candidates, **k):
        time.sleep(self.idioma_s / RITMO)
        return super().identify(x16, candidates, **k)

    def transcribe(self, x16, candidates=None, **k):
        time.sleep(self.texto_s / RITMO)
        o = super().transcribe(x16, candidates, **k)
        if o.texto:                          # palavras de quatro letras, no tanto que a pessoa diria nesse tempo
            o.texto = " ".join(["xxxx"] * max(1, int(round(letras_por_segundo(o.lang) * len(x16) / 16000 / 5)))) + "."
        return o


class TradutorNoTempo(FakeTranslator):
    def __init__(self, s=0.7):
        super().__init__()
        self.s = s

    def translate(self, texto, src, tgt, timeout=20.0, antes=("", "")):
        self.calls.append((texto, src, tgt))
        time.sleep(self.s / RITMO)
        n = int(round(len(texto) / letras_por_segundo(src) * TAMANHO[tgt] / TAMANHO[src] * letras_por_segundo(tgt) / 5))
        return " ".join(["yyyy"] * max(1, n))

    def continua(self, fonte, dito, src, tgt, timeout=20.0):
        """A frase cresce e a tradução cresce junto, sem desdizer o começo."""
        inteiro = self.translate(fonte, src, tgt, timeout)
        return inteiro[len(dito):].strip() if inteiro.startswith(dito) else ""


class VozNoTempo:
    """Tom de 1.900 Hz em diante, longe dos tons da fala original. Leva um tempo proporcional ao que vai dizer."""

    def __init__(self, fator=0.12):
        self.fator, self.speeds = fator, []
        self.junto = self.max_junto = 0
        self._l = threading.Lock()

    def ready_for(self, lang):
        return True

    def synth(self, texto, lang, sid, speed=1.0):
        with self._l:
            self.junto += 1
            self.max_junto = max(self.max_junto, self.junto)
        dur = len(texto) / letras_por_segundo(lang) / speed
        time.sleep(self.fator * dur * speed / RITMO)
        with self._l:
            self.junto -= 1
            self.speeds.append(speed)
        t = np.arange(int(dur * 24000)) / 24000
        return (0.2 * np.sin(2 * np.pi * (1900 + 100 * sorted(TAMANHO).index(lang)) * t)).astype(np.float32), 24000


def podcast(total_s, idiomas, rng):
    """Fala corrida: orações de 1,5 a 5 s, separadas por respiradas de 0,12 a 0,30 s, e uma pausa maior a cada tanto.
    Um chiado de sala, bem baixo, deixa cada instante diferente do outro (para medir o atraso do original)."""
    x, t, falas = [silencio(0.5)], 0.5, []
    k = 0
    while t < total_s:
        lang = idiomas[k % len(idiomas)]
        fem = bool(k % 2)
        turno = 0.0
        while turno < rng.uniform(12, 25):
            d = float(rng.uniform(1.5, 5.0))
            x.append(fala(lang, d, fem=fem))
            falas.append((t, t + d, lang))
            p = float(rng.uniform(0.12, 0.30) if rng.random() < 0.7 else rng.uniform(0.45, 0.9))
            x.append(silencio(p))
            t += d + p
            turno += d + p
        x.append(silencio(0.5))                                     # passou a palavra para outra pessoa
        t += 0.5
        k += 1
    x = np.concatenate(x + [silencio(0.5)])
    return x + (0.001 * rng.standard_normal(len(x))).astype(np.float32), falas


def _tem_original(y, lang, limiar=0.008):
    """Em que instantes (s) aparece, neste canal, a fala original de outro idioma? (dois décimos seguidos: um só pode ser o
    respingo do começo de outro tom)"""
    n = int(0.1 * SR)
    m = len(y) // n
    j = y[: m * n].reshape(m, n) * np.hanning(n)
    t = np.arange(n) / SR
    achou = set()
    for outro, f in TOM.items():
        if outro != lang:
            a = 2 * np.abs(j @ np.exp(-2j * np.pi * f * t)) / np.hanning(n).sum() > limiar
            achou |= {round(float(i) * 0.1, 1) for i in np.flatnonzero(a[:-1] & a[1:])}
    return sorted(achou)


def _atraso_de(y, x, em_s=8.0):
    """Quantas amostras y (o canal) anda atrás de x (o original), pelo encaixe exato de um pedacinho."""
    a = int(em_s * SR)
    p = y[a: a + 960]
    ini = a - int(3.0 * SR)
    janelas = np.lib.stride_tricks.sliding_window_view(x[ini: ini + int(1.5 * SR)], 960)
    return a - ini - int(np.argmin(((janelas - p) ** 2).sum(axis=1)))


def _roda(x, stt=None, tr=None, voz=None, cfg=None):
    eng = Engine(cfg or EngineCfg(), None, translator=tr or TradutorNoTempo(), stt=stt or SttNoTempo(), tts=voz or VozNoTempo(),
                 gender=FakeGender(), frame_fn=vad_energia)
    eng.set_channels([ChannelCfg(l, l) for l in ("pt", "en", "es", "zh")])
    eng.load()
    eng.start()
    atrasos = {l: {} for l in ("pt", "en", "es", "zh")}

    def olha(_t):
        for ch in eng.channels:
            if ch.items and ch.items[0].kind == "tts" and ch.items[0].started:
                atrasos[ch.cid][ch.items[0].seg_id] = ch.atraso_s
    outs, linha = run_offline(eng, x, tail_s=4, realtime=True, ritmo=RITMO, on_block=olha)
    chs = {c.cid: c for c in eng.channels}
    eng.stop()
    return eng, outs, chs, atrasos, linha


def test_conversa_sem_pausa_em_quatro_canais_nunca_volta_para_o_original_e_o_atraso_fica_baixo():
    x, falas = podcast(100, ["pt"], np.random.default_rng(11))
    eng, outs, chs, atrasos, linha = _roda(x)
    assert eng.stats["segs"] > 20 and not eng.errors
    for l in ("en", "es", "zh"):
        assert _tem_original(outs[l], l) == []                      # nem um décimo de segundo de português
        assert chs[l].n_perdidas == 0 and abs(chs[l].n_tts - eng.stats["segs"]) <= 4      # o fim de um trecho pode ir com o seguinte
        a = np.array(list(atrasos[l].values()))
        assert np.median(a) < 6.2 and np.percentile(a, 90) < 7.8, (l, np.median(a), a.max())    # o chinês fica em 7,5 ± 0,05
    # o canal português é o original inteiro, com o mesmo atraso do começo ao fim
    assert chs["pt"].n_tts == 0
    y = outs["pt"]
    d = _atraso_de(y, x)
    a, b = 4 * SR, len(x)
    assert abs(d / SR - 2.5) < 0.1 and np.abs(y[a:b] - x[a - d:b - d]).max() < 1e-4, d / SR
    # e na tela cada canal fica firme numa situação só
    for l, modo in (("pt", "original"), ("en", "traducao"), ("es", "traducao"), ("zh", "traducao")):
        modos = [q["modes"][l] for q in linha if 12 < q["t"] < 95]
        assert modos.count(modo) > 0.97 * len(modos), (l, {m: modos.count(m) for m in set(modos)})


def test_conversa_em_dois_idiomas_troca_certo_e_na_hora():
    x, falas = podcast(90, ["pt", "en"], np.random.default_rng(5))
    eng, outs, chs, atrasos, _ = _roda(x)
    for l in ("pt", "en", "es", "zh"):
        assert _tem_original(outs[l], l) == [], l
        assert chs[l].n_perdidas == 0
    assert chs["pt"].n_pass and chs["pt"].n_tts and chs["en"].n_pass and chs["en"].n_tts
    assert chs["es"].n_pass == chs["zh"].n_pass == 0


def test_idioma_errado_num_trecho_curto_nao_derruba_os_canais():
    """O reconhecimento se engana num trecho ou outro (acontece entre português e espanhol). A 0.1.6 trocava todo mundo."""
    class SttConfuso(SttNoTempo):
        n = 0

        def _probs(self, x16, candidates):
            p = super()._probs(x16, candidates)
            self.n += 1
            if self.n % 6 == 5:                                     # um palpite errado a cada seis, com 80% de "certeza"
                p = {c: 0.8 if c == "es" else 0.2 / (len(p) - 1) for c in p}
            return p

        def transcribe(self, x16, candidates=None, antes=None, vale=1.0, contexto="", lang=""):
            p = self._probs(x16, candidates)
            time.sleep(self.texto_s / RITMO)
            from tf_traduz.stt import Ouvida
            return Ouvida(lang or max(p, key=p.get), "x" * int(15 * len(x16) / 16000), p)      # como o do processador: só o som
    x, _ = podcast(70, ["pt"], np.random.default_rng(2))
    eng, outs, chs, _, linha = _roda(x, stt=SttConfuso())
    assert chs["pt"].n_tts == 0 and chs["es"].n_pass == 0            # ninguém trocou de lugar
    assert _tem_original(outs["es"], "es") == []
    assert {q["lang"] for q in linha if 5 < q["t"] < 65} <= {"pt", None}


def test_computador_que_nao_da_conta_pula_frases_mas_nao_oscila_nem_acumula_atraso():
    x, _ = podcast(80, ["pt"], np.random.default_rng(8))
    eng, outs, chs, atrasos, _ = _roda(x, tr=TradutorNoTempo(5.0), voz=VozNoTempo(0.6))
    for l in ("en", "es", "zh"):
        assert _tem_original(outs[l], l) == []
        assert chs[l].n_perdidas > 0 and chs[l].n_tts > 3
        assert max(atrasos[l].values()) < 6 + 9 + 6                 # trecho + limite + a frase em preparo
    assert chs["pt"].n_perdidas == 0


def test_com_o_reconhecimento_lento_o_original_de_outra_pessoa_nao_vaza():
    """Sem placa de vídeo o idioma leva segundos para sair, mais que o atraso do original. A voz de quem fala chega antes: se é
    outra pessoa, o canal do idioma de antes espera, em vez de tocar o original dela por suposição."""
    class SttDevagar(SttNoTempo):
        onde = "cpu"
    cena = [("en", 3.0, 0.8), ("en", 3.0, 2.6), ("pt", 3.5, 2.6), ("en", 2.0, 2.5), ("pt", 1.0, 0.5)]
    x = np.concatenate([silencio(1.0)] + [q for l, d, p in cena for q in (fala(l, d, fem=l == "pt"), silencio(p))])
    x = x + (0.001 * np.random.default_rng(3).standard_normal(len(x))).astype(np.float32)
    eng, outs, chs, _, _ = _roda(x, stt=SttDevagar(3.0, 4.0), cfg=EngineCfg(timeout_s=90.0, max_lag_s=90.0))
    for l in ("pt", "en", "es", "zh"):
        assert _tem_original(outs[l], l) == [], l
        assert chs[l].n_perdidas == 0
    assert (chs["pt"].n_pass, chs["pt"].n_tts) == (2, 3)
    assert (chs["en"].n_pass, chs["en"].n_tts) == (3, 2)
    assert chs["es"].n_tts == chs["zh"].n_tts == 5


def test_cada_idioma_fala_sem_esperar_o_outro():
    voz = VozNoTempo(0.5)
    x, _ = podcast(30, ["pt"], np.random.default_rng(4))
    _roda(x, voz=voz)
    assert voz.max_junto == 3


@pytest.mark.parametrize("semente", range(40))
def test_canal_com_acontecimentos_sorteados_so_toca_o_que_lhe_cabe(semente):
    """Ordem, demora, falha, troca de idioma e correção no meio: qualquer mistura. O canal toca o original só dos trechos que
    são dele, cada tradução uma vez, na ordem, e nunca trava."""
    rng = np.random.default_rng(1000 + semente)
    ring = Ring(120.0, SR)
    ch = ChannelOut("p", "pt", ring, delay_s=2.0, timeout_s=6.0)
    ch.set_bed(False, 0)
    trechos, t = [], 0.5
    while t < 40:
        d = float(rng.uniform(0.5, 6))
        trechos.append({"id": len(trechos) + 1, "a": t, "b": t + d, "meu": bool(rng.random() < 0.5), "supos": None})
        t += d + float(rng.choice([0.0, 0.15, 0.6, 2.5]))
    n = 480
    total = int(110 * SR) // n
    x = np.zeros(total * n, np.float32)
    for q in trechos:
        x[int(q["a"] * SR): int(q["b"] * SR)] = 0.1 if q["meu"] else 0.2           # 0,1 = do canal; 0,2 = outro idioma
    agenda = []
    antes = None
    for q in trechos:
        q["supos"] = q["meu"] if antes is None else antes
        antes = q["meu"]
        agenda.append((q["a"] + 0.2, "abre", q))
        agenda.append((q["a"] + float(rng.uniform(1.2, 1.9)), "idioma", q))       # antes dos 2 s de atraso: dá tempo de trocar
        agenda.append((q["b"] + 0.3, "fecha", q))
        if not q["meu"]:
            agenda.append((q["b"] + float(rng.uniform(0.5, 9.0)), "voz" if rng.random() < 0.85 else "falha", q))
    agenda.sort(key=lambda e: e[0])
    out, i = [], 0
    for k in range(total):
        ring.write(x[k * n:(k + 1) * n])
        agora = (k + 1) * n / SR
        while i < len(agenda) and agenda[i][0] <= agora:
            _, o_que, q = agenda[i]
            i += 1
            if o_que == "abre":
                ch.add(Item(seg_id=q["id"], onset=int(q["a"] * SR), kind="pass" if q["supos"] else "pending", pausa=0.3))
            elif o_que == "idioma":
                ch.decide(q["id"], "pass" if q["meu"] else "pending")
            elif o_que == "fecha":
                ch.set_end(q["id"], int(q["b"] * SR))
            elif o_que == "voz":
                ch.set_tts(q["id"], np.full(int(rng.uniform(0.4, 5) * SR), -0.01 * q["id"], np.float32), str(q["id"]))
            else:
                ch.desiste(q["id"])
        out.append(ch.render(n))
    y = np.concatenate(out)
    vazou = np.concatenate([[0], (y > 0.15).astype(int), [0]])                       # só a ponta que se apaga, de 6 ms
    ini, fim = np.flatnonzero(np.diff(vazou) == 1), np.flatnonzero(np.diff(vazou) == -1)
    assert np.all(fim - ini <= FADE), f"tocou o original de outro idioma por {(fim - ini).max() / 48:.0f} ms"
    ditos = [int(round(-v / 0.01)) for v in y[(y < -0.005)][::200]]
    assert ditos == sorted(ditos)                                                  # em ordem, sem repetir
    assert not ch.items and ch.n_tts + ch.n_perdidas == sum(not q["meu"] for q in trechos)


def test_entre_as_traducoes_de_duas_pessoas_ha_um_respiro_maior():
    from tf_traduz.channel import ChannelOut, Item
    from tf_traduz.ring import Ring
    SR = 48000

    def silencio(quem2):
        ring = Ring(60.0, SR)
        ch = ChannelOut("en", "en", ring, 2.5, 10.0)
        for i, ini in ((1, 1.0), (2, 2.4)):
            ch.add(Item(seg_id=i, onset=int(ini * SR), kind="pending", pausa=0.4))
            ch.set_end(i, int((ini + 1.0) * SR))
        ch.set_tts(1, np.full(SR, 0.2, np.float32), "um", 1.0, (6, 1))
        ch.set_tts(2, np.full(SR, 0.2, np.float32), "dois", 1.0, quem2)
        y = []
        for _ in range(800):
            ring.write(np.zeros(480, np.float32))
            y.append(ch.render(480))
        som = np.abs(np.concatenate(y)) > 0.05
        i = np.flatnonzero(som)
        return float(np.diff(i).max()) / SR
    assert silencio((6, 1)) < 0.15                      # a mesma pessoa segue falando
    assert 0.3 < silencio((1, 2)) < 0.45                # outra pessoa respondeu
    assert 0.3 < silencio((6, 2)) < 0.45                # e também quando as duas são homens, com a mesma voz
