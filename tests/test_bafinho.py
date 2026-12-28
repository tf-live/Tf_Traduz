"""Bafinho: o original baixinho por baixo da tradução, fazendo a base."""
import json
import os

import numpy as np
import pytest

from test_conversa import _atraso_de
from test_engine import _alimenta, _motor, _regioes, _tom, _tom_tts, _TradutorFalador

from tf_traduz import config
from tf_traduz.channel import ChannelOut, Item
from tf_traduz.dsp import SR, from_db
from tf_traduz.engine import ChannelCfg, EngineCfg
from tf_traduz.fakes import TOM, fala, silencio
from tf_traduz.offline import run_offline
from tf_traduz.ring import Ring


def amp(y, a, b, f):
    """Amplitude do tom f no trecho [a, b] (s)."""
    x = y[int(a * SR): int(b * SR)]
    t, w = np.arange(len(x)) / SR, np.hanning(len(x))
    return 2 * abs(np.sum(x * w * np.exp(-2j * np.pi * f * t))) / w.sum()


def _so_pt(**kw):
    return [ChannelCfg("p", "pt", **kw), ChannelCfg("e", "en")]


CONVERSA = np.concatenate([silencio(0.5), fala("en", 3.0), silencio(1.5), fala("pt", 3.0), silencio(1.0)])
# falado: inglês de 0,5 a 3,5 s e português de 5,0 a 8,0 s; o canal toca tudo 2,0 s depois


@pytest.mark.parametrize("db", [-12.0, -18.0, -30.0])
def test_volume_do_bafinho_e_o_pedido_e_o_resto_nao_muda(db):
    eng, _ = _motor(_so_pt())
    sem = run_offline(eng, CONVERSA)[0]
    eng.stop()
    eng, _ = _motor(_so_pt(bed_on=True, bed_db=db))
    com = run_offline(eng, CONVERSA)[0]
    eng.stop()
    # o inglês aparece baixinho no canal português, com o atraso dos canais e no volume pedido
    assert amp(sem["p"], 3.0, 5.0, TOM["en"]) < 1e-3
    assert abs(amp(com["p"], 3.0, 5.0, TOM["en"]) / 0.2 - from_db(db)) < 0.02 * from_db(db) + 1e-3
    assert np.abs(com["p"][: int(2.3 * SR)]).max() == 0                       # e nunca antes da hora
    # a fala em português continua sendo o original limpo, no mesmo volume e na mesma hora
    assert abs(amp(com["p"], 7.5, 9.5, TOM["pt"]) - 0.2) < 0.002
    n = min(len(sem["p"]), len(com["p"]))
    a, b = int(7.3 * SR), min(n, int(9.7 * SR))
    assert np.abs(com["p"][a:b] - sem["p"][a:b]).max() < 1e-4
    # a voz da tradução é a mesma e o outro canal, com o bafinho desligado, não muda nada
    ini, fim = _regioes(sem["p"])[0]
    f_voz = _tom_tts("pt", 8)
    assert abs(amp(com["p"], ini + 0.1, fim - 0.1, f_voz) - amp(sem["p"], ini + 0.1, fim - 0.1, f_voz)) < 0.004
    m = min(len(sem["e"]), len(com["e"]))
    assert np.array_equal(sem["e"][:m], com["e"][:m])


def test_canal_atrasado_nao_toca_a_mesma_frase_duas_vezes():
    # a tradução longa do inglês atrasa o canal; o português que vem depois tem de sair uma vez só, em volume normal
    eng, _ = _motor(_so_pt(bed_on=True, bed_db=-12.0), tr=_TradutorFalador(110))
    y = run_offline(eng, np.concatenate([silencio(0.5), fala("en", 2.0), silencio(0.6), fala("pt", 2.5), silencio(1)]))[0]["p"]
    eng.stop()
    nivel = np.array([amp(y, t, t + 0.25, TOM["pt"]) for t in np.arange(2.5, len(y) / SR - 0.3, 0.25)])
    alto = np.flatnonzero(nivel > 0.1)
    assert len(alto) and np.all(np.diff(alto) == 1)                           # um trecho só, sem interrupção
    fora = np.delete(nivel, np.arange(alto[0] - 1, alto[-1] + 2).clip(0, len(nivel) - 1))
    assert fora.max() < 0.004                                                 # nada do português antes ou depois
    assert amp(y, 2.8, 4.2, TOM["en"]) > 0.04                                 # e o inglês fez a base


def _canal_com_ruido_de_sala(freq=733.0):
    """Um trecho sendo traduzido, com um tom que não cabe certinho no bloco (qualquer degrau aparece)."""
    x = (0.2 * np.sin(2 * np.pi * freq * np.arange(12 * SR) / SR)).astype(np.float32)
    ring = Ring(30.0, SR)
    ring.write(x[: 2 * SR])
    ch = ChannelOut("p", "pt", ring, delay_s=1.0)
    ch.add(Item(seg_id=1, onset=0, end=12 * SR, kind="pending"))
    ch.items[0].kind = "skip"                                                  # nada na fila: só o bafinho toca
    pos = [2 * SR]

    def anda(blocos):
        out = []
        for _ in range(blocos):
            ring.write(x[pos[0]: pos[0] + 480])
            pos[0] += 480
            out.append(ch.render(480))
        return np.concatenate(out)
    return ch, anda, 0.2 * 2 * np.pi * freq / SR


def test_liga_desliga_e_muda_de_volume_sem_estalo():
    ch, anda, natural = _canal_com_ruido_de_sala()
    ch.decide(1, "pending")
    y = [anda(20)]
    ch.set_bed(True, -6.0)
    y.append(anda(40))
    ch.set_bed(True, -20.0)
    y.append(anda(40))
    ch.set_bed(True, 0.0)
    y.append(anda(40))
    ch.set_volume_db(-12.0)
    y.append(anda(20))
    ch.set_volume_db(0.0)
    y.append(anda(20))
    ch.mute = True
    y.append(anda(20))
    ch.mute = False
    y.append(anda(20))
    ch.set_bed(False, 0.0)
    y.append(anda(40))
    s = np.concatenate(y)
    nivel = [amp(b, len(b) / SR - 0.15, len(b) / SR, 733.0) for b in y]
    esperado = [0, 0.2 * from_db(-6), 0.2 * from_db(-20), 0.2, 0.2 * from_db(-12), 0.2, 0, 0.2, 0]
    assert np.allclose(nivel, esperado, atol=0.002), nivel
    fim = y[-1]                                                               # desligou: 0,15 s depois é silêncio total
    assert np.abs(fim[int(0.16 * SR):]).max() == 0
    # nenhum salto maior que o do próprio som (com a folga da rampa mais rápida, de 10 ms)
    assert np.abs(np.diff(s)).max() < natural * 1.05 + 0.2 / 480


def test_bafinho_entra_calado_quando_o_canal_vai_tocar_o_original():
    ring = Ring(30.0, SR)
    ring.write(fala("pt", 8.0))
    ch = ChannelOut("p", "pt", ring, delay_s=1.0)
    ch.set_bed(True, -6.0)
    ch.add(Item(seg_id=1, onset=6 * SR, end=9 * SR, kind="wait"))              # ainda não sabe o idioma: não arrisca
    assert np.abs(ch.render(4800)).max() == 0
    ch.decide(1, "pending")                                                   # é de outro idioma: pode entrar
    y = np.concatenate([ch.render(480) for _ in range(30)])
    assert np.abs(y[-4800:]).max() > 0.09
    ch.decide(1, "pass")                                                      # era deste idioma: o original vai tocar inteiro
    y = np.concatenate([ch.render(480) for _ in range(5)])
    assert ch._bed_g < from_db(-6.0)


def test_canal_que_toca_o_original_nao_sobe_e_desce_com_o_bafinho_nas_pausas():
    eng, _ = _motor(_so_pt(bed_on=True, bed_db=-12.0))
    sala = (0.01 * np.random.default_rng(1).standard_normal(14 * SR)).astype(np.float32)
    x = np.concatenate([silencio(0.5)] + [np.concatenate([fala("pt", 2.5), silencio(0.7)]) for _ in range(4)])
    x = x + sala[: len(x)]
    y = run_offline(eng, x)[0]["p"]
    eng.stop()
    d = _atraso_de(y, x, 6.0)
    a, b = 4 * SR, 12 * SR
    assert np.abs(y[a:b] - x[a - d:b - d]).max() < 1e-3                       # nas pausas também: o original como ele é


def test_forcar_original_e_reinicio_zeram_o_bafinho():
    ring = Ring(30.0, SR)
    ring.write(fala("en", 5.0))
    ch = ChannelOut("p", "pt", ring, delay_s=1.0)
    ch.set_bed(True, -6.0)
    np.concatenate([ch.render(480) for _ in range(30)])
    assert ch._bed_g > 0.4
    ch.force_original = True
    y = ch.render(4800)
    assert ch._bed_g == 0.0 and abs(np.abs(y).max() - 0.2) < 0.01              # só o original, sem somar o bafinho
    ch.force_original = False
    ch.clear()
    assert ch._bed_g == 0.0 and not ch._mapa


def test_liga_no_ar_pelo_motor():
    canais = _so_pt()
    eng, _ = _motor(canais)
    _alimenta(eng, np.concatenate([silencio(0.5), fala("en", 3.0)]))
    canais[0].bed_on = True                                                   # é o que o botão do cartão faz
    eng.set_channels(canais)
    assert abs(eng.channel("p").bed_gain - from_db(-18.0)) < 1e-6
    canais[0].bed_on = False
    eng.set_channels(canais)
    eng.stop()
    assert eng.channel("p").bed_gain == 0.0


def test_configuracao_antiga_e_nova(tmp_path):
    p = tmp_path / "config.json"
    canal = {"id": "a", "lang": "pt"}
    p.write_text(json.dumps({"channels": [dict(canal, bed_db=None), dict(canal, id="b", bed_db=-22.0), dict(canal, id="c"),
                                          dict(canal, id="d", bed_on=False, bed_db=-9.0), dict(canal, id="e", bed_on=True, bed_db=-99)]}))
    c = config.load(p)
    assert [(x.bed_on, x.bed_db) for x in c.channels] == [(False, -18.0), (True, -22.0), (False, -18.0), (False, -9.0), (True, -40.0)]
    config.save(c, p)
    assert [(x.bed_on, x.bed_db) for x in config.load(p).channels] == [(x.bed_on, x.bed_db) for x in c.channels]


def test_cartao_e_janela_de_edicao():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from tf_traduz.ui.cards import ChannelCard
    from tf_traduz.ui.dialogs import ChannelDialog
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = ChannelCfg("p", "pt", voice_m=9, voice_f=4)
    card = ChannelCard(cfg)
    avisos = []
    card.changed.connect(avisos.append)
    assert not card.bed_on.isChecked() and card.bed.value() == -18 and card.bed_lbl.text() == "-18 dB"
    card.bed.setValue(-12)                                                    # acerta o volume antes de ligar
    assert (cfg.bed_on, cfg.bed_db) == (False, -12.0)
    card.bed_on.click()
    assert (cfg.bed_on, cfg.bed_db) == (True, -12.0) and card.bed.property("apagado") == "false"
    card.bed_on.click()
    assert (cfg.bed_on, cfg.bed_db) == (False, -12.0) and avisos == ["p"] * 3  # desligar não perde o volume
    # abrir o lápis e salvar sem mexer mantém a voz escolhida; trocar o idioma volta para a voz padrão dele
    d = ChannelDialog(None, cfg, [])
    d._save()
    assert (d.cfg.voice_m, d.cfg.voice_f, d.cfg.bed_db) == (9, 4, -12.0)
    d = ChannelDialog(None, cfg, [])
    d.lang.setCurrentIndex(d.lang.findData("en"))
    d._save()
    assert (d.cfg.lang, d.cfg.voice_m, d.cfg.voice_f) == ("en", None, None)
    app.processEvents()
