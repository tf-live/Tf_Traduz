"""A conferência usada na prova com cabos, testada sem dispositivos (relógio virtual)."""
import numpy as np

from tf_traduz import cabos
from tf_traduz.config import AppConfig
from tf_traduz.dsp import SR
from tf_traduz.engine import ChannelCfg
from tf_traduz.offline import run_offline


def _roda():
    x, marcas = cabos.cena_tons()
    cfg = AppConfig(delay_s=cabos.ATRASO, extra_langs=["es"])
    cfg.channels = [ChannelCfg(id="pt", lang="pt"), ChannelCfg(id="en", lang="en")]
    sess = cabos._sessao_de_mentira(cfg)
    sess.engine.start()
    outs, _ = run_offline(sess.engine, x)
    sess.engine.stop()
    return outs, marcas


def test_conferencia_dos_cabos_aprova_a_saida_certa_e_reprova_a_errada():
    outs, marcas = _roda()
    for canal in ("pt", "en"):
        ok, notas = cabos.confere(canal, outs[canal], marcas)
        assert ok, notas
    assert [round(f) for _, f, _, _ in cabos.esperado("pt", marcas)] == [365, 300, 365, 360]
    assert [round(f) for _, f, _, _ in cabos.esperado("en", marcas)] == [500, 240, 500, 240]
    # canais trocados, som faltando e som atrasado têm de reprovar
    assert not cabos.confere("pt", outs["en"], marcas)[0]
    a, b = cabos.regioes(outs["pt"])[1]
    mudo = outs["pt"].copy()
    mudo[int(a * SR): int(b * SR)] = 0.0
    assert not cabos.confere("pt", mudo, marcas)[0]
    atrasado = np.concatenate([np.zeros(3 * SR, np.float32), outs["pt"]])
    assert not cabos.confere("pt", atrasado, marcas)[0]
    assert cabos.confere("pt", atrasado, marcas, t_ref=3.0)[0]


def test_nome_do_cabo_aceita_uma_ou_duas_pontas(monkeypatch):
    from tf_traduz import audio_io
    devs = {"output": [audio_io.Dev(1, "CABLE Input (VB-Audio Virtual Cable)", "Windows WASAPI", 0, 2, 48000),
                       audio_io.Dev(2, "Line 1 (Virtual Audio Cable)", "Windows WASAPI", 0, 2, 48000)],
            "input": [audio_io.Dev(3, "CABLE Output (VB-Audio Virtual Cable)", "Windows WASAPI", 2, 0, 48000),
                      audio_io.Dev(4, "Line 1 (Virtual Audio Cable)", "Windows WASAPI", 2, 0, 44100)]}
    monkeypatch.setattr(audio_io, "list_devices", lambda kind: devs[kind])
    c = cabos.cabo("CABLE Input|CABLE Output")
    assert (c.toca.index, c.grava.index) == (1, 3)
    c = cabos.cabo("line 1")
    assert (c.toca.index, c.grava.index) == (2, 4)
    try:
        cabos.cabo("Line 9")
        raise AssertionError("devia reclamar")
    except RuntimeError as e:
        assert "Line 1 (Virtual Audio Cable)" in str(e)
