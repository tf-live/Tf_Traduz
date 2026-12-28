"""Saída do Original e "ouvir no PC": o som passa de uma placa para outra sem estalo e cada coisa vai só para onde deve."""
import os
import threading
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from test_tela import CABO, EntradaFalsa, _janela, app, cabo, roda, sem_erros  # noqa: E402,F401

from tf_traduz import audio_io, config  # noqa: E402
from tf_traduz.audio_io import Dev, Entrada, Ponte, Ramal, mesmo_cabo  # noqa: E402
from tf_traduz.channel import ChannelOut, Item  # noqa: E402
from tf_traduz.dsp import SR  # noqa: E402
from tf_traduz.ring import Ring  # noqa: E402
from tf_traduz.ui.dialogs import ChannelDialog  # noqa: E402

W = "Windows WASAPI"
SAIDAS = [Dev(11, CABO.name, W, 0, 2, 48000), Dev(12, "____vCable B____ (Virtual Audio Cable)", W, 0, 2, 48000),
          Dev(13, "____vCable C____ (Virtual Audio Cable)", W, 0, 2, 48000), Dev(14, "Fone (Realtek(R) Audio)", W, 0, 2, 48000)]


# ------------------------------------------------------------------ a ponte entre dois relógios
def _duas_placas(ppm, seg, p, para=None, f=997.0):
    """Uma placa grava no relógio 1 e outra toca no relógio 1+ppm, cada uma com blocos do seu tamanho e atrasos ao acaso.
    para=(início, fim): a que grava fica muda nesse intervalo (computador engasgou)."""
    rng = np.random.default_rng(7)
    ev = [((k + 1) * 480 / SR + rng.random() * 0.008, 0, k) for k in range(int(seg * SR / 480))]
    ev += [(0.2 + k * 528 / (SR * (1 + ppm / 1e6)) + rng.random() * 0.008, 1, k) for k in range(int((seg - 0.3) * SR / 528))]
    fifo, sai = np.zeros((0, 2), np.float32), []
    for t, toca, k in sorted(ev):
        if not toca:
            if para and para[0] <= t < para[1]:
                continue
            n = np.arange(k * 480, (k + 1) * 480) / SR
            p.escreve(np.stack([0.5 * np.sin(2 * np.pi * f * n), 0.25 * np.sin(2 * np.pi * 300 * n)], 1).astype(np.float32))
            continue
        while len(fifo) < 528:
            fifo = np.concatenate([fifo, p.le(480)])
        sai.append(fifo[:528])
        fifo = fifo[528:]
    return np.concatenate(sai)


@pytest.mark.parametrize("ppm", [0, 200, -200])
def test_relogios_diferentes_nao_dao_estalo_nem_buraco(ppm):
    p = Ponte(0.06)
    y = _duas_placas(ppm, 60, p)[2 * SR:]
    assert p.faltas == 0 and p.saltos == 0
    assert abs(p.atraso_s() - 0.06) < 0.006                                 # o atraso não vai crescendo com o tempo
    passo = 0.5 * 2 * np.pi * 997 / SR                                      # maior degrau possível entre duas amostras
    assert np.max(np.abs(np.diff(y[:, 0]))) < 1.02 * passo                  # um estalo daria um degrau maior
    env = np.abs(y[: len(y) // 480 * 480, 0]).reshape(-1, 480).max(axis=1)
    assert env.min() > 0.49 and env.max() < 0.51                            # e um buraco daria um bloco mais fraco
    assert abs(np.max(np.abs(y[:, 1])) - 0.25) < 0.005                      # esquerda e direita seguem separadas


@pytest.mark.parametrize("fim,engasgo", [(5.12, True), (7.0, False)])
def test_engasgo_cala_sem_estalo_e_volta_com_mais_folga(fim, engasgo):
    p = Ponte(0.06)
    y = _duas_placas(0, 12, p, para=(5.0, fim))
    # engasgo curto pede mais folga; a fonte parar por um tempo (troca de entrada) não é motivo para aumentar o atraso
    assert (p.faltas >= 1 and p.alvo > 0.06 * SR) if engasgo else (p.faltas == 0 and p.alvo == 0.06 * SR)
    passo = 0.5 * 2 * np.pi * 997 / SR
    assert np.max(np.abs(np.diff(y[:, 0]))) < 1.1 * passo                   # saiu e voltou em rampa
    fim = y[8 * SR:]
    env = np.abs(fim[: len(fim) // 480 * 480, 0]).reshape(-1, 480).max(axis=1)
    assert env.min() > 0.49                                                 # voltou inteiro


def test_volume_normal_passa_intocado_e_mudo_cala_em_rampa():
    r = Ramal()
    r._out = object()                                                       # como se a saída estivesse aberta
    t = np.arange(4 * SR) / SR
    x = np.stack([0.95 * np.sin(2 * np.pi * 440 * t), 0.4 * np.sin(2 * np.pi * 550 * t)], 1).astype(np.float32)
    sai = []
    for i in range(0, len(x), 480):
        r.entra(x[i:i + 480, 0], x[i:i + 480])
        r.mudo = i >= 3 * SR
        sai.append(r._render(480))
    y = np.concatenate(sai)
    a = y[SR:3 * SR]
    assert abs(np.max(np.abs(a[:, 0])) - 0.95) < 0.004                      # som alto passa sem ser achatado
    assert np.all(y[3 * SR + 960:] == 0.0)
    assert np.max(np.abs(np.diff(y[SR:, 0]))) < 1.3 * 0.95 * 2 * np.pi * 440 / SR
    r.ganho, r.mudo = 4.0, False                                            # +12 dB: aí sim, limita em vez de cortar reto
    for i in range(0, SR, 480):
        r.entra(x[i:i + 480, 0], x[i:i + 480])
        z = r._render(480)
    assert 0.8 < np.max(np.abs(z)) <= 0.89


def test_mesmo_cabo_e_reconhecido_e_interface_fisica_nao():
    a = Dev(1, "____vCable A____ (Virtual Audio Cable)", W, 2, 0, 48000)
    assert mesmo_cabo(a, SAIDAS[0]) and not mesmo_cabo(a, SAIDAS[1])
    vb = Dev(2, "CABLE Output (VB-Audio Virtual Cable)", W, 2, 0, 48000)
    assert mesmo_cabo(vb, Dev(3, "CABLE Input (VB-Audio Virtual Cable)", W, 0, 2, 48000))
    assert not mesmo_cabo(vb, Dev(4, "CABLE-A Input (VB-Audio Cable A)", W, 0, 2, 48000))
    xr = Dev(5, "X18/XR18 (Behringer)", W, 18, 0, 48000)                    # mesa: entrada e saída não se ligam sozinhas
    assert not mesmo_cabo(xr, Dev(6, "X18/XR18 (Behringer)", W, 0, 18, 48000))
    assert not mesmo_cabo(None, SAIDAS[0]) and not mesmo_cabo(a, None)


def test_um_ouvinte_com_defeito_nao_cala_os_outros():
    e, veio = Entrada(), []
    e.inscreve("ruim", lambda m, lr: 1 / 0)
    e.inscreve("bom", lambda m, lr: veio.append((m.shape, lr.shape)))
    e.recebe(np.ones(480, np.float32))
    e.tira("ruim")
    e.recebe(np.ones(480, np.float32))
    assert veio == [((480,), (480, 2))] * 2


# ------------------------------------------------------------------ o canal, antes e depois do MUDO
def test_ouvir_no_pc_pega_o_canal_antes_do_mudo_e_nao_muda_a_saida():
    ring = Ring(30.0, SR)
    t = np.arange(6 * SR) / SR
    ring.write((0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32))

    def canal(escuta=None, mudo=False):
        c = ChannelOut("x", "pt", ring, delay_s=1.0)
        c.set_volume_db(-6.0)
        c.mute, c.escuta = mudo, escuta
        c.add(Item(seg_id=1, onset=0, end=4 * SR, kind="pass"))
        return np.concatenate([c.render(480) for _ in range(400)])
    normal = canal()
    ouvido = []
    assert np.array_equal(canal(ouvido.append), normal)                     # com alguém ouvindo, a saída é idêntica
    assert np.array_equal(np.concatenate(ouvido), normal)                   # e o PC ouve o mesmo, já com o volume do canal
    ouvido.clear()
    assert not np.any(canal(ouvido.append, mudo=True))                      # no MUDO não sai nada para o cabo...
    assert np.array_equal(np.concatenate(ouvido), normal)                   # ...e o PC continua ouvindo

    def quebra(x):
        raise RuntimeError("fone sumiu")
    assert np.array_equal(canal(quebra), normal)                            # defeito no fone não derruba o ar


# ------------------------------------------------------------------ na tela
class SaidaFalsa:
    abertas: list = []

    def __init__(self, dev, ch, render, lados=1, folga_s=None):
        self.dev, self.ch, self.render, self.lados, self.viva = dev, ch, render, lados, False
        self.pico = 0.0

    def start(self):
        self.viva = True
        SaidaFalsa.abertas.append(self)
        threading.Thread(target=self._toca, daemon=True).start()

    def _toca(self):
        while self.viva:
            x = self.render(480)
            self.pico = max(float(np.max(np.abs(x))), self.pico * 0.9)
            time.sleep(0.01)

    def stop(self):
        self.viva = False
        if self in SaidaFalsa.abertas:
            SaidaFalsa.abertas.remove(self)

    def active(self):
        return self.viva


@pytest.fixture
def saidas(monkeypatch, cabo):  # noqa: F811
    SaidaFalsa.abertas = []
    monkeypatch.setattr(audio_io, "OutputStream", SaidaFalsa)
    monkeypatch.setattr(audio_io, "list_devices", lambda kind: [CABO] if kind == "input" else SAIDAS)
    monkeypatch.setattr(audio_io, "saida_padrao", lambda: SAIDAS[3])
    yield SaidaFalsa
    for s in list(SaidaFalsa.abertas):
        s.stop()


def _em(saidas, dev):
    return [s for s in saidas.abertas if s.dev is dev]


def test_original_sai_para_outro_cabo_sem_iniciar_e_iniciar_nao_interrompe(app, saidas, tmp_path, monkeypatch, sem_erros):  # noqa: F811
    w, s, cfg = _janela(tmp_path, monkeypatch)
    EntradaFalsa.volume = 0.3
    assert saidas.abertas == []                                             # sem saída escolhida, não abre nada
    o = w.original
    o.out_dev.setCurrentIndex(o.out_dev.findData(SAIDAS[2].label))
    rota, = _em(saidas, SAIDAS[2])
    assert rota.lados == 2 and not s.running
    assert roda(app, 3, lambda: rota.pico > 0.25)                           # já passa, sem INICIAR
    entrada = EntradaFalsa.abertas[0]
    w.b_start.click()
    assert roda(app, 5, lambda: s.running)
    w.b_start.click()
    assert not s.running
    assert EntradaFalsa.abertas == [entrada] and _em(saidas, SAIDAS[2]) == [rota]      # nada foi fechado e reaberto
    o.mute.click()
    assert roda(app, 2, lambda: rota.pico < 0.01)
    assert roda(app, 1, lambda: o.sinal.isOn())                             # mudo é só da saída: o medidor segue vivo
    o.mute.click()
    o.vol.setValue(-20)
    assert roda(app, 2, lambda: 0.02 < rota.pico < 0.04)
    lido = config.load()
    assert (lido.orig_device, lido.orig_db, lido.orig_mudo) == (SAIDAS[2].label, -20.0, False)
    # o próprio cabo da entrada: não abre e explica
    o.out_dev.setCurrentIndex(o.out_dev.findData(SAIDAS[0].label))
    assert roda(app, 1, lambda: "mesmo cabo" in o.err_saida.text()) and saidas.abertas == []
    o.out_dev.setCurrentIndex(0)
    assert roda(app, 1, lambda: not o.err_saida.isVisible()) and saidas.abertas == []
    w.close()


def test_idioma_no_cabo_da_entrada_nao_abre_e_explica(app, saidas, tmp_path, monkeypatch, sem_erros):  # noqa: F811
    w, s, cfg = _janela(tmp_path, monkeypatch)
    pt, en = w.cards.values()
    pt.dev.setCurrentIndex(pt.dev.findData(SAIDAS[0].label))                # vCable A, o mesmo do Original
    en.dev.setCurrentIndex(en.dev.findData(SAIDAS[1].label))
    w.b_start.click()
    assert roda(app, 5, lambda: s.running)
    assert roda(app, 1, lambda: "mesmo cabo" in pt.err.text()) and not en.err.text()
    assert [x.dev for x in saidas.abertas] == [SAIDAS[1]]
    w.close()


def test_ouvir_e_um_canal_por_vez_so_no_fone(app, saidas, tmp_path, monkeypatch, sem_erros):  # noqa: F811
    w, s, cfg = _janela(tmp_path, monkeypatch)
    EntradaFalsa.volume = 0.3
    pt, en = w.cards.values()
    o = w.original
    o.b_ouvir.click()
    fone, = _em(saidas, SAIDAS[3])                                          # abriu no padrão do Windows
    assert roda(app, 3, lambda: fone.pico > 0.25)
    en.b_ouvir.click()                                                      # trocar de canal troca o som, na mesma saída
    assert [b.isChecked() for b in (o.b_ouvir, pt.b_ouvir, en.b_ouvir)] == [False, False, True]
    assert "INICIAR" in w.sb_msg.text()                                     # parado, idioma não tem som: avisa
    assert _em(saidas, SAIDAS[3]) == [fone] and roda(app, 2, lambda: fone.pico < 0.01)
    # no ar, em MUDO: nada sai para o cabo, e o PC ouve
    en.dev.setCurrentIndex(en.dev.findData(SAIDAS[1].label))
    w.b_start.click()
    assert roda(app, 5, lambda: s.running)
    en.mute.click()
    en.force.click()                                                        # original direto: som contínuo, fácil de medir
    cabo_en, = _em(saidas, SAIDAS[1])
    assert roda(app, 3, lambda: fone.pico > 0.2) and cabo_en.pico < 0.01
    # trocar o idioma deste canal cria um canal novo no motor: o fone continua nele
    cfg.channels[1].lang = "es"
    w._after_structure_change()
    assert w.cards[cfg.channels[1].id].b_ouvir.isChecked()
    fone.pico = 0.0
    assert roda(app, 3, lambda: fone.pico > 0.2)
    # muda onde se ouve e o volume, sem mexer no resto
    w.fone_vol.setValue(-20)
    assert roda(app, 2, lambda: 0.01 < fone.pico < 0.05)
    # remover o canal que se ouvia desliga o fone
    w._remove_channel(cfg.channels[1].id, ask=False)
    assert s.ouvindo == "" and _em(saidas, SAIDAS[3]) == []
    pt.b_ouvir.click()
    pt.b_ouvir.click()                                                      # clicar de novo desliga
    assert s.ouvindo == "" and _em(saidas, SAIDAS[3]) == []
    w.close()


def test_padrao_do_windows_no_cabo_da_entrada_avisa(app, saidas, tmp_path, monkeypatch, sem_erros):  # noqa: F811
    monkeypatch.setattr(audio_io, "saida_padrao", lambda: SAIDAS[0])
    w, s, cfg = _janela(tmp_path, monkeypatch)
    w.original.b_ouvir.click()
    assert saidas.abertas == [] and "mesmo cabo" in w.sb_msg.text()
    w.fone_dev.setCurrentIndex(w.fone_dev.findData(SAIDAS[3].label))        # escolheu o fone: passa a ouvir na hora
    assert len(_em(saidas, SAIDAS[3])) == 1
    w.close()


def test_ouvir_no_pc_nunca_vaza_para_o_publico(app, saidas, tmp_path, monkeypatch, sem_erros):  # noqa: F811
    w, s, cfg = _janela(tmp_path, monkeypatch)
    pt, en = w.cards.values()
    # o VAC costuma virar a saída padrão do Windows quando é instalado: ouvir por ela jogaria o som num cabo
    monkeypatch.setattr(audio_io, "saida_padrao", lambda: SAIDAS[2])
    w.original.b_ouvir.click()
    assert saidas.abertas == [] and "cabo virtual" in w.sb_msg.text()
    # o fone escolhido à mão também não pode ser a saída de um canal
    w.fone_dev.setCurrentIndex(w.fone_dev.findData(SAIDAS[1].label))
    assert len(_em(saidas, SAIDAS[1])) == 1                                 # livre: foi escolha da pessoa
    pt.dev.setCurrentIndex(pt.dev.findData(SAIDAS[1].label))
    assert _em(saidas, SAIDAS[1]) == []                                     # solta na hora
    roda(app, 0.2)
    assert _em(saidas, SAIDAS[1]) == [] and "Português" in w.sb_msg.text() and w.fone_dev.property("erro") == "true"
    pt.dev.setCurrentIndex(0)
    w.original.out_dev.setCurrentIndex(w.original.out_dev.findData(SAIDAS[1].label))
    assert [x.dev for x in saidas.abertas] == [SAIDAS[1]] and s.rota.ativo() and not s.fone.ativo()
    assert "Original" in s.fone.erro
    w.fone_dev.setCurrentIndex(w.fone_dev.findData(SAIDAS[3].label))        # fone de verdade: abre e o aviso some
    roda(app, 0.2)
    assert s.fone.ativo() and w.fone_dev.property("erro") == "false" and not s.fone.erro
    w.close()


def test_amostra_de_voz_toca_so_no_pc_mesmo_com_o_canal_no_ar(app, saidas, tmp_path, monkeypatch, sem_erros):  # noqa: F811
    """O ▶ Ouvir da janela do idioma já tocou na saída do canal, que pode estar no ar, e no Windows nem tocava: a saída
    era aberta por uma tarefa de fundo."""
    quem_abriu = []
    monkeypatch.setattr(SaidaFalsa, "start", lambda self, f=SaidaFalsa.start: (quem_abriu.append(threading.current_thread()),
                                                                               f(self))[1])
    w, s, cfg = _janela(tmp_path, monkeypatch)
    pt, en = w.cards.values()
    pt.dev.setCurrentIndex(pt.dev.findData(SAIDAS[1].label))
    w.b_start.click()
    assert roda(app, 5, lambda: s.running)
    cabo_pt, = _em(saidas, SAIDAS[1])
    d = ChannelDialog(w, cfg.channels[0], w._out_devs, w._player())
    d._ouvir("F")
    assert "Preparando" in d.aviso.text()
    assert roda(app, 5, lambda: _em(saidas, SAIDAS[3]))
    fone, = _em(saidas, SAIDAS[3])
    assert roda(app, 3, lambda: fone.pico > 0.05) and cabo_pt.pico < 0.01 and "só no PC" in d.aviso.text()
    assert set(quem_abriu) == {threading.main_thread()}
    assert roda(app, 8, lambda: not _em(saidas, SAIDAS[3]))                 # acabou a amostra: solta o fone
    assert s.running and _em(saidas, SAIDAS[1]) == [cabo_pt]
    # fone apontado para o cabo de um canal: não toca e explica ali mesmo
    w.fone_dev.setCurrentIndex(w.fone_dev.findData(SAIDAS[1].label))
    d._ouvir("M")
    assert roda(app, 5, lambda: "público ouviria" in d.aviso.text()) and _em(saidas, SAIDAS[1]) == [cabo_pt]
    monkeypatch.setattr(s.engine.tts, "synth", lambda *a, **k: 1 / 0)
    d._ouvir("M")
    assert roda(app, 5, lambda: "Não consegui gerar" in d.aviso.text())
    d.close()
    w.close()


def test_entrada_que_cai_no_ar_volta_sozinha(app, saidas, tmp_path, monkeypatch, sem_erros):  # noqa: F811
    w, s, cfg = _janela(tmp_path, monkeypatch)
    w.b_start.click()
    assert roda(app, 5, lambda: s.running)
    EntradaFalsa.abertas[0].stop()                                          # o Windows derrubou (formato trocado, driver)
    assert roda(app, 1, lambda: "parou" in w.original.err.text())
    s.entrada._tentou_t -= 6
    EntradaFalsa.volume = 0.3
    assert roda(app, 3, lambda: w.original.sinal.isOn()) and s.running
    w.close()


def test_fechar_no_ar_pergunta_antes(app, saidas, tmp_path, monkeypatch, sem_erros):  # noqa: F811
    from tf_traduz.ui import main_window as mw
    w, s, cfg = _janela(tmp_path, monkeypatch)
    w.pergunta_ao_fechar = True
    respostas, perguntas = [mw.QMessageBox.No, mw.QMessageBox.Yes], []
    monkeypatch.setattr(mw.QMessageBox, "question", lambda *a: (perguntas.append(a[2]), respostas.pop(0))[1])
    w.original.out_dev.setCurrentIndex(w.original.out_dev.findData(SAIDAS[2].label))
    w.close()                                                               # parado, mas com o Original roteado: pergunta
    assert w.isVisible() and "no ar" in perguntas[0] and s.rota.ativo()
    w.close()
    assert not w.isVisible() and not s.rota.ativo() and len(perguntas) == 2


def test_fechar_parado_nao_pergunta(app, saidas, tmp_path, monkeypatch, sem_erros):  # noqa: F811
    from tf_traduz.ui import main_window as mw
    w, s, cfg = _janela(tmp_path, monkeypatch)
    w.pergunta_ao_fechar = True
    monkeypatch.setattr(mw.QMessageBox, "question", lambda *a: pytest.fail("perguntou à toa"))
    w.close()
    assert not w.isVisible()


def test_asio_so_fica_aberto_enquanto_alguem_precisa(cabo, monkeypatch):  # noqa: F811
    mesa = Dev(21, "X18/XR18 ASIO", "ASIO", 18, 18, 48000)
    monkeypatch.setattr(audio_io, "list_devices", lambda kind: [mesa])
    e = Entrada()
    e.ajusta(mesa.label, "3")
    assert not e.ativo() and not e.erro and EntradaFalsa.abertas == []      # parado: a placa fica livre para outro programa
    e.ajusta(mesa.label, "3", precisa=True)
    assert e.ativo()                                                        # INICIAR (ou rotear, ou ouvir) abre na hora
    e.ajusta(mesa.label, "3", precisa=True)
    assert len(EntradaFalsa.abertas) == 1
    e.ajusta(mesa.label, "3")
    assert not e.ativo() and EntradaFalsa.abertas == []                     # PARAR solta
    e.fecha()
