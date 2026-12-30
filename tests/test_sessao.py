"""Sessão e tela em tempo real, com peças de mentira (sem modelos e sem placa de som)."""
import os
import time

import numpy as np
import pytest
import soundfile as sf

from tf_traduz import config
from tf_traduz.dsp import SR
from tf_traduz.engine import ChannelCfg, Engine, EngineCfg
from tf_traduz.fakes import FakeGender, FakeStt, fala, silencio, vad_energia
from tf_traduz.mt import FakeTranslator
from tf_traduz.session import Session
from tf_traduz.tts import FakeTts


def _sessao(tmp_path, monkeypatch):
    monkeypatch.setenv("TF_TRADUZ_HOME", str(tmp_path / "home"))
    x = np.concatenate([silencio(0.5), fala("en", 2.0), silencio(1.0), fala("pt", 2.0, fem=True), silencio(0.5)])
    wav = tmp_path / "teste.wav"
    sf.write(str(wav), x, SR)
    cfg = config.AppConfig.padrao()
    cfg.input_file = str(wav)
    cfg.delay_s = 1.5
    tr = FakeTranslator()
    eng = Engine(EngineCfg(delay_s=1.5, early_s=0.8), None, translator=tr, stt=FakeStt(), tts=FakeTts(),
                 gender=FakeGender(), frame_fn=vad_energia)
    eng.set_channels(cfg.channels)
    eng.load()
    s = Session(cfg, tmp_path / "modelos", translator=tr, engine=eng)
    return s, cfg, tr


def test_arquivo_de_teste_espera_enquanto_as_frases_andam(tmp_path, monkeypatch):
    """Num computador lento a última tradução pode sair minutos depois do fim do arquivo: não pode ser cortada."""
    from tf_traduz import session as mod
    s, cfg, _ = _sessao(tmp_path, monkeypatch)
    agora = [1000.0]
    monkeypatch.setattr(mod.time, "monotonic", lambda: agora[0])
    ocupado = [True]
    monkeypatch.setattr(s.engine, "ocioso", lambda: not ocupado[0])
    s.running = True
    assert not s.arquivo_acabou()                    # o arquivo ainda está tocando
    s._file_done()
    for _ in range(4):                               # uma frase a cada 70 s: 280 s depois do fim, continua esperando
        assert not s.arquivo_acabou()
        agora[0] += 70.0
        s.engine.stats["segs"] += 1
        assert not s.arquivo_acabou()
    agora[0] += 91.0                                 # um minuto e meio sem nada andar: desiste
    assert s.arquivo_acabou()
    s._file_done()
    ocupado[0] = False
    assert s.arquivo_acabou()                        # tudo tocado: acaba na hora
    s.running = False


def test_sessao_em_tempo_real_com_arquivo(tmp_path, monkeypatch):
    s, cfg, tr = _sessao(tmp_path, monkeypatch)
    s.prepare()
    s.start()
    try:
        vistos = set()
        t0 = time.time()
        while time.time() - t0 < 12 and not s.snapshot()["file_done"]:
            snap = s.snapshot()
            assert snap["running"]
            if snap["lang"]:
                vistos.add(snap["lang"])
            time.sleep(0.05)
        snap = s.snapshot()
    finally:
        s.stop()
    pt, en = (next(c for c in snap["channels"] if c["lang"] == l) for l in ("pt", "en"))
    assert vistos == {"en", "pt"}                          # a luz do idioma falado passou pelos dois
    assert pt["n_tts"] == 1 and pt["n_pass"] == 1          # PT: uma tradução e um original
    assert en["n_tts"] == 1 and en["n_pass"] == 1          # EN: um original e uma tradução
    assert sorted((c[1], c[2]) for c in tr.calls) == [("en", "pt"), ("pt", "en")]
    assert not s.running and not s.outs
    s.start()                                              # parte de novo sem recarregar nada
    time.sleep(0.3)
    assert s.snapshot()["running"]
    s.shutdown()


def test_tela_inicia_para_e_edita_canais(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from tf_traduz.ui.main_window import MainWindow
    from tf_traduz.ui.style import QSS

    s, cfg, tr = _sessao(tmp_path, monkeypatch)
    monkeypatch.setattr(Session, "missing_assets", lambda self: [])
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.setStyleSheet(QSS)
    w = MainWindow(cfg, s)
    w.show()

    def roda(seg, ate=lambda: False):
        t0 = time.time()
        while time.time() - t0 < seg and not ate():
            app.processEvents()
            time.sleep(0.02)

    assert [c.title.text() for c in w.cards.values()] == ["Português", "Inglês"]
    w._start_stop()                                        # botão INICIAR
    roda(5, lambda: s.running)
    assert s.running and w.b_start.text().strip().endswith("Parar")
    # bafinho no ar, pelo botão e pelo volume do cartão: vale na hora e não reabre a saída (não corta o som)
    pt = w.cards[cfg.channels[0].id]
    saidas = dict(s.outs)
    pt.bed_on.click()
    pt.bed.setValue(-12)
    app.processEvents()
    assert abs(s.engine.channel(cfg.channels[0].id).bed_gain - 10 ** (-12 / 20)) < 1e-6
    assert s.engine.channel(cfg.channels[1].id).bed_gain == 0.0
    assert all(s.outs[k] is v for k, v in saidas.items())
    assert (config.load().channels[0].bed_on, config.load().channels[0].bed_db) == (True, -12.0)     # e fica salvo
    falados = set()
    def olha():
        falados.update(c.title.text() for c in w.cards.values() if c._spoken)
        return False
    roda(7, lambda: olha() or not s.running)               # roda até o arquivo acabar (a tela para sozinha)
    assert falados == {"Português", "Inglês"}              # a luz verde acendeu em cada idioma na sua vez
    roda(8, lambda: not s.running)
    assert not s.running and w.b_start.text().strip().endswith("Iniciar")
    # adiciona espanhol, como no botão +
    cfg.channels.append(ChannelCfg(id="novo", lang="es"))
    w._after_structure_change()
    assert [c.title.text() for c in w.cards.values()] == ["Português", "Inglês", "Espanhol"]
    w._remove_channel("novo", ask=False)
    assert len(w.cards) == 2
    assert [c.lang for c in config.load().channels] == ["pt", "en"]     # ficou salvo
    w.close()
