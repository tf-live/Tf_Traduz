"""A tela nova: cada voz é uma faixa de luz na mesma régua de tempo. Aqui se confere o que ela promete: mostra o que passa,
não gasta nada no silêncio, e o que se acerta uma vez só fica na gaveta, sem esconder nenhum aviso."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from tf_traduz.config import AppConfig  # noqa: E402
from tf_traduz.engine import ChannelCfg  # noqa: E402
from tf_traduz.langs import LANGS  # noqa: E402
from tf_traduz.ui import style  # noqa: E402
from tf_traduz.ui.cards import ChannelCard, OriginalCard  # noqa: E402
from tf_traduz.ui.widgets import Esteira, Luz, Tally  # noqa: E402


@pytest.fixture
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _conta(widget):
    """Quantas vezes o widget pediu para ser redesenhado."""
    n = {"n": 0}
    de_verdade = widget.update
    widget.update = lambda *a: (n.__setitem__("n", n["n"] + 1), de_verdade(*a))[1]
    return n


def test_esteira_parada_nao_redesenha_e_com_som_mostra_o_que_passou(app):
    e = Esteira(style.cor_do_idioma("pt"))
    e.resize(600, e.height())
    n = _conta(e)
    for _ in range(200):                                  # dez segundos de silêncio
        e.feed(0.0, False, 0.05)
    e.desliza()
    assert n["n"] == 0 and e._vazia                       # a tela fica leve: nada foi desenhado
    e.feed(0.2, False, 0.05)
    assert n["n"] == 1 and not e._vazia
    e.desliza()
    assert n["n"] == 2                                    # com som na janela, ela anda entre um risco e outro
    for _ in range(int(600 / Esteira.LARGO) + 40):        # o som saiu inteiro pela esquerda
        e.feed(0.0, False, 0.05)
    antes = n["n"]
    e.feed(0.0, False, 0.05)
    e.desliza()
    assert e._vazia and n["n"] == antes                   # e ela para de novo


def test_esteira_guarda_o_tempo_certo_quando_a_tela_engasga(app):
    e = Esteira()
    e.feed(0.2, True, 0.20)                               # a tela ficou 0,2 s sem atualizar: entram os quatro riscos
    assert len(e._riscos) == 4 and all(original for _, original in e._riscos)
    e.feed(0.2, False, 5.0)                               # travada grande: no máximo dez de uma vez
    assert len(e._riscos) == 14
    e.feed(0.5, False, 0.01)                              # antes de dar 50 ms, nada entra
    assert len(e._riscos) == 14


def test_esteira_desenha_sem_erro_cheia_vazia_e_com_regua(app):
    from PySide6.QtGui import QImage
    for regua in (False, True):
        e = Esteira(style.cor_do_idioma("en"), regua)
        e.resize(500, e.height())
        img = QImage(500, e.height(), QImage.Format_ARGB32_Premultiplied)
        e.render(img)                                     # vazia
        for k in range(150):
            e.feed(0.02 + 0.002 * k, k % 3 == 0, 0.05)
        e.render(img)                                     # cheia, com original e tradução misturados
        assert e._imagem is not None and e.height() == Esteira.ALTO + (13 if regua else 0)
        e.set_cor(style.cor_do_idioma("es"))
        assert e._imagem is None                          # mudou de cor: a imagem guardada é refeita


def test_cada_idioma_tem_a_sua_cor_e_nenhuma_e_cor_de_aviso():
    cores = {l: style.cor_do_idioma(l) for l in LANGS}
    assert len(set(cores.values())) == len(cores)         # nenhuma repetida entre os idiomas do programa
    assert not set(cores.values()) & {style.RED, style.AMBER, style.GREEN, style.TEXT}
    assert style.cor_do_idioma("xx") == style.cor_do_idioma("xx") and style.cor_do_idioma("xx").startswith("#")


def test_a_letra_vai_junto_com_o_programa(app):
    assert style.carrega_fontes() == len(style.FONTES) == 3


def _snap(ch=None, **k):
    return {"running": True, "in_level": 0.2, "channels": [ch] if ch else [], **k}


def test_faixa_do_idioma_gaveta_cor_e_avisos(app):
    semcabo = ChannelCard(ChannelCfg("a", "pt"))
    comcabo = ChannelCard(ChannelCfg("b", "es", device="Line 3 (Virtual Audio Cable)"))
    assert not semcabo.gaveta.isHidden() and comcabo.gaveta.isHidden()        # falta escolher o cabo: a gaveta já vem aberta
    assert comcabo.rota_lbl.text().startswith("Line 3") and semcabo.rota_lbl.text() == "sem saída"
    assert comcabo.esteira._cor == style.cor_do_idioma("es") == comcabo.luz._cor
    comcabo.b_ajustar.click()
    assert not comcabo.gaveta.isHidden() and "▴" in comcabo.b_ajustar.text()
    comcabo.b_ajustar.click()
    assert comcabo.gaveta.isHidden() and "▾" in comcabo.b_ajustar.text()
    # o que avisa de problema nunca mora na gaveta: com ela fechada, continua à vista
    for aviso in (comcabo.err, comcabo.puladas, comcabo.spoken, comcabo.badge, comcabo.info):
        assert not comcabo.gaveta.isAncestorOf(aviso)
    # traduzindo: riscos na cor do idioma; passando o original: riscos de original
    ch = {"id": "b", "lang": "es", "level": 0.2, "mode": "traducao", "spoken": False, "lag": 3.7, "text": "Hola", "n_perdidas": 0}
    comcabo.tick(_snap(ch), ch, 0.05)
    assert comcabo.esteira._riscos[-1][1] is False and comcabo.info.text() == "atraso 3,7 s" and comcabo.puladas.isHidden()
    ch.update(mode="original", spoken=True, n_perdidas=2)
    comcabo.tick(_snap(ch), ch, 0.05)
    assert comcabo.esteira._riscos[-1][1] is True and not comcabo.spoken.isHidden()
    assert comcabo.puladas.text() == "2 frases puladas" and not comcabo.puladas.isHidden() and comcabo.feed.isHidden()
    comcabo.tick({"running": False, "in_level": 0.0, "channels": []}, None, 0.05)      # parou: a conta some com o programa
    assert comcabo.puladas.isHidden() and not comcabo.feed.isHidden() and comcabo.info.text() == ""


def test_faixa_do_original_gaveta_e_avisos(app):
    vazio, pronto = AppConfig.padrao(), AppConfig.padrao()
    pronto.input_device = "Line 1 (Virtual Audio Cable)"
    a, b = OriginalCard(vazio), OriginalCard(pronto)
    assert not a.gaveta.isHidden() and b.gaveta.isHidden()                    # sem entrada escolhida, a gaveta já vem aberta
    assert a.rota_lbl.text() == "escolha a entrada" and b.rota_lbl.text().startswith("Line 1")
    for aviso in (b.aviso, b.err, b.err_saida, b.sinal, b.lang):
        assert not b.gaveta.isAncestorOf(aviso)
    b.tick({"in_level": 0.2, "lang": "en", "gender": "M", "text": "Hello"}, 0.05)
    assert b.esteira._riscos[-1][1] is True and b.lang.text() == "Inglês" and b.sinal.isOn()


def test_luz_e_tally_so_redesenham_quando_mudam(app):
    luz, tally = Luz(style.cor_do_idioma("pt")), Tally()
    n, m = _conta(luz), _conta(tally)
    for _ in range(50):
        luz.feed(0.0, 0.05)
        tally.set_on(False, 0.05)
    assert n["n"] <= 1 and m["n"] == 0                    # apagadas, ficam quietas
    luz.feed(0.3, 0.05)
    tally.set_on(True, 0.05)
    assert n["n"] >= 1 and m["n"] == 1 and tally.isOn()
