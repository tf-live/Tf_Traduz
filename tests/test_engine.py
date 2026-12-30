"""Lógica do motor com peças de mentira: quem recebe original, quem recebe tradução, com que voz."""
import threading
import time

import numpy as np
import pytest

from tf_traduz.dsp import SR, resample
from tf_traduz.engine import ChannelCfg, Engine, EngineCfg
from tf_traduz.fakes import FakeGender, FakeStt, fala, silencio, tom_dominante, vad_energia, TOM
from tf_traduz.mt import FakeTranslator
from tf_traduz.offline import run_offline
from tf_traduz.tts import FakeTts


def _motor(canais, tr=None, cfg=None, tts=None):
    tr = tr or FakeTranslator()
    eng = Engine(cfg or EngineCfg(delay_s=2.0, early_s=1.0), None, translator=tr, stt=FakeStt(), tts=tts or FakeTts(),
                 gender=FakeGender(), frame_fn=vad_energia)
    eng.set_channels(canais)
    eng.load()
    eng.start()
    return eng, tr


def _regioes(y, thr=0.02, gap=0.3):
    win = 480
    n = len(y) // win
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


def _tom(y, a, b):
    return tom_dominante(y[int(a * SR): int(b * SR)], SR)


def _tom_tts(lang, sid):
    x, sr = FakeTts().synth("x" * 40, lang, sid)
    return tom_dominante(x, sr)


def test_chaveamento_original_e_traducao_com_voz_do_mesmo_genero():
    eng, tr = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    # homem em inglês (3 s) -> pausa -> mulher em português (3 s) -> pausa -> homem em inglês (2 s)
    x = np.concatenate([silencio(1), fala("en", 3), silencio(1.5), fala("pt", 3, fem=True), silencio(1.5),
                        fala("en", 2), silencio(1)])
    outs, _ = run_offline(eng, x, tail_s=6)
    eng.stop()
    rp, re_ = _regioes(outs["p"]), _regioes(outs["e"])
    assert len(rp) == 3 and len(re_) == 3
    # canal PT: tradução (voz masculina) / ORIGINAL da mulher / tradução (voz masculina)
    assert abs(_tom(outs["p"], *rp[0]) - _tom_tts("pt", 5)) < 15
    assert abs(_tom(outs["p"], *rp[1]) - TOM["pt"]) < 15
    assert abs(_tom(outs["p"], *rp[2]) - _tom_tts("pt", 5)) < 15
    # canal EN: ORIGINAL do homem / tradução (voz feminina, porque quem falou foi mulher) / ORIGINAL
    assert abs(_tom(outs["e"], *re_[0]) - TOM["en"]) < 15
    assert abs(_tom(outs["e"], *re_[1]) - _tom_tts("en", 0)) < 15
    assert abs(_tom(outs["e"], *re_[2]) - TOM["en"]) < 15
    # o original sai com o atraso alvo (2 s), nunca antes
    assert 2.9 <= re_[0][0] <= 3.4
    # o tradutor foi chamado uma vez por trecho, só para o outro idioma
    assert [(c[1], c[2]) for c in tr.calls] == [("en", "pt"), ("pt", "en"), ("en", "pt")]
    # nenhum canal toca duas coisas ao mesmo tempo: as regiões não se sobrepõem
    for r in (rp, re_):
        assert all(r[i][1] <= r[i + 1][0] for i in range(len(r) - 1))


def test_idioma_fora_dos_canais_traduz_para_todos():
    eng, tr = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")], cfg=EngineCfg(delay_s=2.0, early_s=1.0, extra_langs=["es"]))
    x = np.concatenate([silencio(1), fala("es", 3, fem=True), silencio(1)])
    outs, _ = run_offline(eng, x, tail_s=6)
    eng.stop()
    assert sorted((c[1], c[2]) for c in tr.calls) == [("es", "en"), ("es", "pt")]
    assert abs(_tom(outs["p"], *_regioes(outs["p"])[0]) - _tom_tts("pt", 0)) < 15
    assert abs(_tom(outs["e"], *_regioes(outs["e"])[0]) - _tom_tts("en", 0)) < 15


def test_tradutor_com_defeito_pula_a_frase_e_nunca_toca_o_original():
    eng, tr = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")], tr=FakeTranslator(fail=True))
    x = np.concatenate([silencio(1), fala("en", 3), silencio(1), fala("en", 3), silencio(1)])
    outs, _ = run_offline(eng, x, tail_s=6)
    eng.stop()
    assert not np.any(outs["p"])                                            # canal português: mudo, sem uma gota de inglês
    assert eng.stats["mt_fail"] == 2 and eng.errors and eng.channel("p").n_perdidas == 2
    assert len(_regioes(outs["e"], gap=1.5)) == 1                            # o canal inglês, que é o original, nem percebe


def test_reconhecimento_com_defeito_tambem_nao_troca_ninguem_de_canal():
    class SttQuebrado(FakeStt):
        def transcribe(self, *a, **k):
            if self.calls.count("lid") > 1:
                raise RuntimeError("caiu")
            return super().transcribe(*a, **k)
    eng, tr = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    eng.stt = SttQuebrado()
    x = np.concatenate([silencio(1), fala("en", 3), silencio(1), fala("en", 3), silencio(1), fala("en", 3), silencio(1)])
    outs, _ = run_offline(eng, x, tail_s=6)
    eng.stop()
    rp, re_ = _regioes(outs["p"]), _regioes(outs["e"])
    assert len(rp) == 1 and abs(_tom(outs["p"], *rp[0]) - _tom_tts("pt", 8)) < 15      # só a primeira foi traduzida
    assert len(re_) == 3 and eng.channel("p").n_perdidas == 2


def test_voz_fixa_canal_mudo_e_forcar_original():
    canais = [ChannelCfg("p", "pt", voice_mode="F"), ChannelCfg("m", "pt", mute=True),
              ChannelCfg("o", "pt", force_original=True), ChannelCfg("v", "pt", voice_mode="M", voice_m=8)]
    eng, tr = _motor(canais, cfg=EngineCfg(delay_s=2.0, early_s=1.0, extra_langs=["en"]))
    x = np.concatenate([silencio(1), fala("en", 3), silencio(1)])
    outs, _ = run_offline(eng, x, tail_s=6)
    eng.stop()
    assert abs(_tom(outs["p"], *_regioes(outs["p"])[0]) - _tom_tts("pt", 0)) < 15    # sempre feminina
    assert np.all(outs["m"] == 0)                                                    # mudo
    assert abs(_tom(outs["o"], *_regioes(outs["o"])[0]) - TOM["en"]) < 15            # original direto
    assert _regioes(outs["o"])[0][0] < 1.5                                           # e quase sem atraso
    assert abs(_tom(outs["v"], *_regioes(outs["v"])[0]) - _tom_tts("pt", 8)) < 15    # voz escolhida
    assert len(tr.calls) == 1                                                        # traduziu uma vez só


def test_fala_longa_sem_pausa_continua_no_mesmo_canal():
    eng, tr = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    x = np.concatenate([silencio(1), fala("pt", 20), silencio(1)])
    outs, _ = run_offline(eng, x, tail_s=8)
    eng.stop()
    rp = _regioes(outs["p"])
    assert len(rp) == 1                               # original contínuo, sem buraco no corte forçado
    assert abs((rp[0][1] - rp[0][0]) - 20.0) < 0.6
    assert 4 <= eng.stats["segs"] <= 6 <= len(tr.calls)   # cortada em pedaços de 4 a 5 s: a tradução não espera os 20 s


def test_ruido_curto_nao_vira_traducao():
    eng, tr = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    x = np.concatenate([silencio(1), fala("en", 0.15), silencio(2)])
    outs, _ = run_offline(eng, x, tail_s=4)
    eng.stop()
    assert not tr.calls and not _regioes(outs["p"])


def test_estado_para_a_tela():
    eng, _ = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    _alimenta(eng, np.concatenate([silencio(0.5), fala("pt", 2.5)]))
    s = eng.snapshot()
    assert s["speaking"] and s["lang"] == "pt" and s["gender"] is None      # a voz só se decide com a frase inteira
    _alimenta(eng, np.concatenate([silencio(0.8), fala("pt", 1.0)]))
    s = eng.snapshot()
    eng.stop()
    assert s["speaking"] and s["lang"] == "pt" and s["gender"] == "M"
    por_id = {c["id"]: c for c in s["channels"]}
    assert por_id["p"]["spoken"] is True and por_id["e"]["spoken"] is False


def test_um_canal_so_considera_todos_os_idiomas_na_entrada():
    eng, tr = _motor([ChannelCfg("p", "pt")])
    assert "en" in eng.candidates and "es" in eng.candidates and len(eng.candidates) > 5
    x = np.concatenate([silencio(1), fala("en", 3), silencio(1)])
    outs, _ = run_offline(eng, x, tail_s=6)
    eng.stop()
    assert [(c[1], c[2]) for c in tr.calls] == [("en", "pt")]


def _alimenta(eng, x):
    for i in range(0, len(x), 960):
        eng.feed(x[i:i + 960])
        eng.wait_idle(5)


def test_luz_do_idioma_acompanha_a_decisao():
    eng, _ = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    _alimenta(eng, np.concatenate([silencio(0.5), fala("pt", 0.5)]))
    assert eng.snapshot()["lang"] is None                # primeira fala: ainda não sabe
    _alimenta(eng, np.concatenate([fala("pt", 2.0), silencio(3.0), fala("en", 0.5)]))
    s = eng.snapshot()
    assert s["speaking"] and s["lang"] == "pt"           # voltou a falar: até ouvir o bastante, supõe que é o mesmo idioma
    _alimenta(eng, fala("en", 1.0))
    s = eng.snapshot()
    assert s["lang"] == "en" and [c["spoken"] for c in s["channels"]] == [False, True]
    _alimenta(eng, np.concatenate([fala("en", 0.5), silencio(0.6), fala("en", 0.7)]))
    s = eng.snapshot()
    eng.stop()
    assert s["speaking"] and s["lang"] == "en"


def _luzes(eng, x):
    """Os idiomas que a luz mostrou, na ordem."""
    vistos = []

    def olha(_t):
        l = eng.snapshot()["lang"]
        if l and vistos[-1:] != [l]:
            vistos.append(l)
    run_offline(eng, x, tail_s=6, on_block=olha)
    eng.stop()
    return vistos


@pytest.mark.parametrize("primeiro", ["quem fala", "o idioma"])
def test_luz_nao_pisca_no_idioma_que_a_pessoa_falava_antes(primeiro):
    """A mulher falou português e volta em espanhol. O programa prepara os canais para o português, que é o palpite, mas a luz
    só muda com o que ele ouviu (defeito da 0.2.0: acendia Português por 0,7 s). As duas escutas correm juntas, e qualquer uma
    pode responder primeiro."""
    eng, _ = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")], cfg=EngineCfg(delay_s=2.0, early_s=0.8, extra_langs=["es"]))
    dono, nome = (eng.stt, "identify") if primeiro == "quem fala" else (eng, "_outra_pessoa")
    rapida = getattr(dono, nome)
    setattr(dono, nome, lambda *a, **k: (time.sleep(0.02), rapida(*a, **k))[1])
    x = np.concatenate([silencio(1), fala("en", 2.4), silencio(1.8), fala("pt", 2.4, fem=True), silencio(1.8),
                        fala("en", 1.8), silencio(1.8), fala("es", 2.4, fem=True), silencio(1)])
    assert _luzes(eng, x) == ["en", "pt", "en", "es"]


def test_frase_antiga_escrita_com_atraso_nao_puxa_a_luz_de_volta():
    """Reconhecimento ocupado: a segunda frase, em inglês, só é escrita depois de a terceira, em português, já ter sido ouvida."""
    class SttOcupado(FakeStt):
        def __init__(self):
            super().__init__()
            self.livre = threading.Event()

        def transcribe(self, *a, **k):
            self.livre.wait(20)
            return super().transcribe(*a, **k)
    eng, _ = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    eng.stt = SttOcupado()
    vistos, acende = [], eng._acende
    eng._acende = lambda seg, lang: (acende(seg, lang), vistos.append((seg.id, eng.current_lang)))
    x = np.concatenate([silencio(0.5), fala("en", 2.5), silencio(0.7), fala("en", 2.5), silencio(0.7), fala("pt", 2.5, fem=True)])
    for i in range(0, len(x), 960):
        eng.feed(x[i:i + 960])
        if i < 2 * SR:
            eng.wait_idle(5)                 # a primeira escuta sai na hora; depois disso ele fica preso escrevendo a primeira frase
    eng.stt.livre.set()
    assert eng.wait_idle(20)
    eng.stop()
    ids = [i for i, _ in vistos]
    assert ids != sorted(ids)                                    # a frase antiga ficou mesmo pronta depois da nova
    assert [l for i, (_, l) in enumerate(vistos) if i == 0 or l != vistos[i - 1][1]] == ["en", "pt"]


def test_idioma_troca_antes_de_o_original_errado_sair():
    """Quem falava português passa para o inglês: o canal português não pode tocar nem o começo da frase em inglês."""
    eng, _ = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")], cfg=EngineCfg())
    x = np.concatenate([silencio(0.5), fala("pt", 3), silencio(0.7), fala("en", 3), silencio(0.7), fala("pt", 3), silencio(1)])
    outs, _ = run_offline(eng, x, tail_s=8)
    eng.stop()
    for cid, meu, outro in (("p", "pt", "en"), ("e", "en", "pt")):
        y = outs[cid]
        n = int(0.1 * SR)
        tons = [tom_dominante(y[i:i + n], SR) for i in range(0, len(y) - n, n) if np.abs(y[i:i + n]).max() > 0.02]
        assert any(abs(t - TOM[meu]) < 15 for t in tons)
        assert not any(abs(t - TOM[outro]) < 15 for t in tons)


class _TtsEspiao(FakeTts):
    def __init__(self):
        self.speeds = []

    def synth(self, texto, lang_code, sid, speed=1.0):
        self.speeds.append(round(float(speed), 2))
        return super().synth(texto, lang_code, sid, speed)


class _TradutorFalador(FakeTranslator):
    """Devolve sempre um texto com n letras (a voz de mentira dura 0,06 s por letra)."""

    def __init__(self, n):
        super().__init__()
        self.n = n

    def translate(self, texto, src, tgt, timeout=20.0, antes=("", "")):
        self.calls.append((texto, src, tgt))
        return "x" * self.n


def test_traducao_que_cabe_no_tempo_da_fala_nao_acelera_a_voz():
    tts = _TtsEspiao()
    eng, _ = _motor([ChannelCfg("p", "pt")], tr=_TradutorFalador(70), tts=tts,
                    cfg=EngineCfg(delay_s=2.0, early_s=1.0, extra_langs=["en"]))
    run_offline(eng, np.concatenate([silencio(0.5), fala("en", 4.5), silencio(1.0)]))
    eng.stop()
    assert tts.speeds == [1.0]


def test_fila_acelera_a_voz_e_fila_enorme_pula_frase():
    fala3 = np.concatenate([silencio(0.5)] + [np.concatenate([fala("en", 2.0), silencio(0.6)]) for _ in range(3)])
    tts = _TtsEspiao()
    eng, _ = _motor([ChannelCfg("p", "pt")], tr=_TradutorFalador(60), tts=tts,
                    cfg=EngineCfg(delay_s=2.0, early_s=1.0, extra_langs=["en"]))
    run_offline(eng, fala3)
    eng.stop()
    assert 1.0 < tts.speeds[0] < tts.speeds[1] <= 1.35                         # mais comprida que a fala: apressa; com fila, mais
    assert eng.stats["dropped"] == 0

    tts = _TtsEspiao()
    eng, _ = _motor([ChannelCfg("p", "pt")], tr=_TradutorFalador(300), tts=tts,
                    cfg=EngineCfg(delay_s=2.0, early_s=1.0, extra_langs=["en"], max_lag_s=8.0))
    outs, _ = run_offline(eng, fala3)
    ch = eng.channel("p")
    eng.stop()
    assert eng.stats["dropped"] == ch.n_perdidas == 2 and len(tts.speeds) == 1  # a 2ª e a 3ª desistiram
    assert ch.n_tts == 1 and not ch.items                                      # nada ficou preso na fila
    assert len(_regioes(outs["p"])) == 1


def test_escuta_do_idioma_nao_e_repetida_sem_necessidade():
    # fala longa, cortada à força em pedaços: o idioma é ouvido uma vez só, os pedaços seguintes herdam
    eng, _ = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    run_offline(eng, np.concatenate([silencio(0.5), fala("pt", 20.0), silencio(1.0)]))
    eng.stop()
    assert eng.stt.calls.count("lid") == 1 and eng.stt.calls.count("final") >= 2
    # máquina ocupada: quando chega a vez de ouvir o idioma a frase já acabou -> pula, a transcrição resolve
    eng, _ = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    _alimenta(eng, np.concatenate([silencio(0.5), fala("en", 0.9)]))
    seg = eng._segs[eng.segmenter.open_id]
    _alimenta(eng, np.concatenate([fala("en", 1.5), silencio(1.0)]))
    antes = list(eng.stt.calls)
    eng._do_lid(seg)
    assert eng.stt.calls == antes and seg.lang == "en"
    eng.stop()


def test_respiro_entre_o_original_e_a_voz_da_traducao():
    from tf_traduz.channel import ChannelOut, Item
    from tf_traduz.ring import Ring
    ring = Ring(30.0, SR)
    ring.write(fala("pt", 3.0))
    ch = ChannelOut("p", "pt", ring, delay_s=0.5)
    ch.add(Item(seg_id=1, onset=0, end=2 * SR, kind="pass"))
    ch.add(Item(seg_id=2, onset=2 * SR, end=3 * SR, kind="tts", audio=fala("en", 1.0)))    # tradução já pronta
    y = np.concatenate([ch.render(960) for _ in range(250)])
    regs = _regioes(y, gap=0.1)
    assert len(regs) == 2 and abs((regs[1][0] - regs[0][1]) - 0.40) < 0.03
    # e na volta, da tradução para o original (atrasado, pronto para tocar), também
    ch.add(Item(seg_id=5, onset=0, end=SR, kind="tts", audio=fala("en", 1.0)))
    ch.add(Item(seg_id=6, onset=0, end=SR, kind="pass"))
    y = np.concatenate([ch.render(960) for _ in range(150)])
    regs = _regioes(y, gap=0.1)
    assert len(regs) == 2 and abs((regs[1][0] - regs[0][1]) - 0.40) < 0.03
    # entre dois originais seguidos não entra respiro a mais
    ch.add(Item(seg_id=3, onset=0, end=SR, kind="pass"))
    ch.add(Item(seg_id=4, onset=SR, end=2 * SR, kind="pass"))
    y = np.concatenate([ch.render(960) for _ in range(150)])
    assert len(_regioes(y, gap=0.1)) == 1


def test_troca_de_idioma_percebida_tarde_vale_tambem_para_o_trecho_que_ja_comecou():
    """Fala corrida, cortada no limite: o idioma só ficou claro quando o primeiro pedaço acabou, com o segundo já aberto."""
    class SttSurdoNoComeco(FakeStt):
        def identify(self, x16, candidates, antes=None, vale=1.0):
            o = super().identify(x16, candidates, antes, vale)
            o.probs, o.apoio = {"pt": 0.6, "en": 0.4}, {}
            return o
    eng, _ = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    eng.stt = SttSurdoNoComeco()
    _alimenta(eng, np.concatenate([silencio(0.5), fala("pt", 2.5), silencio(0.8), fala("en", 5.4, fem=True)]))
    aberto = eng.segmenter.open_id
    assert eng._segs[aberto].contiguous and eng._segs[aberto - 1].lang == "en"
    assert eng._segs[aberto].suposto == "en"
    assert eng.channel("e").state(aberto)[0] == "pass" and eng.channel("p").state(aberto)[0] == "pending"
    eng.stop()


def test_texto_escrito_no_idioma_errado_e_escrito_de_novo_no_certo():
    """O reconhecimento do processador escolhe só pelo som: "live streaming" no meio do português sai como inglês."""
    class SttDoProcessador(FakeStt):
        onde = "cpu"
        n = 0

        def transcribe(self, x16, candidates=None, antes=None, vale=1.0, contexto="", lang=""):
            o = super().transcribe(x16, candidates, None, vale, contexto, lang)
            self.n += 1
            if self.n == 3 and not lang:
                o.lang, o.texto, o.probs = "en", "wrong text", {"en": 0.97, "pt": 0.03}
            return o
    eng, tr = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    eng.stt = SttDoProcessador()
    outs, _ = run_offline(eng, np.concatenate([silencio(0.5)] + [np.concatenate([fala("pt", 2.2), silencio(0.6)]) for _ in range(4)]))
    eng.stop()
    assert len(tr.calls) == 4 and all(s == "pt" and t == "en" and "frase em pt" in x for x, s, t in tr.calls)
    assert eng.channel("p").n_tts == 0 and eng.channel("e").n_pass == 0
