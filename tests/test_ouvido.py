"""O reconhecimento na placa de vídeo: conversa com o programa à parte, quedas, travamentos e a volta para o processador."""
import stat
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from tf_traduz import ouvido
from tf_traduz.config import AppConfig
from tf_traduz.decisao import Rastro, continua, prova_do_idioma
from tf_traduz.gender import QuemFala, Voz
from tf_traduz.session import Session

FALSO = Path(__file__).with_name("fake_ouvido.py")
X = np.zeros(16000, np.float32)


def _programa(tmp_path):
    if sys.platform == "win32":
        exe = tmp_path / "tf-ouvido.cmd"
        exe.write_text(f'@"{sys.executable}" "{FALSO}" %*\n', encoding="utf-8")
    else:
        exe = tmp_path / "tf-ouvido"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FALSO}" "$@"\n', encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return exe


def _ouvido(tmp_path, jeito="normal"):
    m = tmp_path / "modelo.bin"
    m.write_text(jeito, encoding="utf-8")
    return ouvido.Ouvido(_programa(tmp_path), m, tmp_path, log_path=tmp_path / "ouvido.log")


def test_liga_confere_e_ouve(tmp_path):
    o = _ouvido(tmp_path)
    o.start(20)
    o.confere()
    assert o.alive() and o.onde == "gpu" and o.nome == "Placa de Mentira" and o.ms_prova > 0
    r = o.transcribe(np.zeros(16000 * 4, np.float32), ["pt", "en"], antes={"pt": 0.97, "en": 0.03}, vale=0.5, contexto="Olá,\n tudo\tbem?")
    assert r.lang == "pt" and r.texto.startswith("Bom dia") and abs(sum(r.probs.values()) - 1) < 1e-9
    i = o.identify(X, ["en", "pt"])
    assert i.lang == "en" and i.texto == ""
    o.stop()
    assert not o.alive()
    with pytest.raises(RuntimeError):
        o.identify(X, ["pt", "en"])


@pytest.mark.parametrize("jeito,motivo", [("sem-placa", "nenhuma placa"), ("nem-abre", "código 9"), ("surdo", "errou a frase de prova")])
def test_placa_que_nao_serve_e_recusada(tmp_path, jeito, motivo):
    o = _ouvido(tmp_path, jeito)
    with pytest.raises(RuntimeError, match=motivo):
        o.start(20)
        o.confere()
    assert not o.alive()


def test_programa_que_cai_ou_trava_nao_prende_o_motor(tmp_path):
    for jeito in ("cai-na-terceira", "trava"):
        o = _ouvido(tmp_path, jeito)
        o.start(20)
        o.espera = 1.0
        o.identify(X, ["pt", "en"])
        o.identify(X, ["pt", "en"])
        t0 = time.time()
        with pytest.raises((RuntimeError, TimeoutError)):
            o.identify(X, ["pt", "en"])
        assert time.time() - t0 < 5 and not o.alive()


def test_sessao_escolhe_a_placa_e_cai_para_o_processador(tmp_path, monkeypatch):
    md = tmp_path / "modelos"
    (md / "ouvido").mkdir(parents=True)
    (md / "llama" / "x").mkdir(parents=True)
    (md / "llama" / "x" / "llama-server").write_text("")
    (md / "llama" / "x" / "llama-server.exe").write_text("")
    modelo = md / ouvido.MODELO
    monkeypatch.setattr("tf_traduz.models.translator_chain", lambda pref="auto": [("x", "auto"), ("x", "cpu")])
    monkeypatch.setenv("TF_OUVIDO", str(_programa(tmp_path)))
    s = Session(AppConfig.padrao(), md)
    modelo.write_text("normal", encoding="utf-8")
    o = s._liga_ouvido()
    assert o.onde == "gpu" and o.ms_prova > 0
    o.stop()
    # placa que não serve: sem o reconhecimento antigo instalado, diz o motivo; com ele, usa o processador
    modelo.write_text("sem-placa", encoding="utf-8")
    with pytest.raises(RuntimeError, match="nenhuma placa"):
        s._liga_ouvido()
    (md / "sherpa-onnx-whisper-turbo").mkdir()

    class SttFalso:
        onde = "cpu"

        def __init__(self, *a, **k):
            pass
    monkeypatch.setattr("tf_traduz.stt.Stt", SttFalso)
    assert s._liga_ouvido().onde == "cpu"


def test_sessao_liga_de_novo_o_que_caiu(tmp_path):
    from test_engine import ChannelCfg, _motor
    eng, tr = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    s = Session(AppConfig.padrao(), tmp_path, translator=tr, engine=eng)
    s.running = True
    novo = _ouvido(tmp_path)

    class Morto:
        onde = "gpu"

        def alive(self):
            return False
    eng.stt = Morto()

    def liga():
        time.sleep(0.2)
        novo.start(20)
        return novo
    s._liga_ouvido = liga
    for _ in range(5):                      # a tela chama a cada segundo: só uma tentativa por vez
        s.vigia_motores()
    fim = time.time() + 20
    while eng.stt is not novo and time.time() < fim:
        time.sleep(0.05)
    assert eng.stt is novo and novo.alive() and any("parou" in e for e in eng.errors)
    s.vigia_motores()
    s.running = False
    novo.stop()
    eng.stop()


# ---------------------------------------------------------------- quem decide o idioma e a voz

def _p(**k):
    return {**{l: (1 - sum(k.values())) / (4 - len(k)) for l in ("pt", "en", "es", "zh") if l not in k}, **k}


def test_um_engano_isolado_nao_troca_o_idioma_e_uma_troca_de_verdade_sim():
    C = ["pt", "en", "es", "zh"]
    r = Rastro()
    for i in range(1, 6):
        r.trecho(i, continua(0.4))
        r.prova(i, prova_do_idioma(_p(pt=0.97), 3.0))
    r.trecho(6, continua(0.4))
    assert max(r.chances(6, C), key=r.chances(6, C).get) == "pt"            # antes de ouvir: supõe o mesmo
    r.prova(6, prova_do_idioma(_p(es=0.9, pt=0.08), 1.2))                   # trecho curto que "parece" espanhol
    assert r.chances(6, C)["pt"] > 0.8
    r.trecho(7, continua(0.9))
    r.prova(7, prova_do_idioma(_p(en=0.995, pt=0.0005), 3.0, {"pt": -9.0, "en": -1.2}))     # agora é inglês mesmo
    assert r.chances(7, C)["en"] > 0.95
    # a escuta do trecho 6 chega de novo, inteira, e a resposta não depende da ordem em que as provas chegaram
    r.prova(6, prova_do_idioma(_p(pt=0.99), 3.0))
    assert r.chances(7, C)["en"] > 0.95 and r.chances(6, C)["pt"] > 0.99


def test_portugues_cheio_de_nomes_em_ingles_continua_portugues():
    """ "...da Sporting Shooters Association of Australia": pelo som é inglês; escrevendo nos dois idiomas, é português."""
    C = ["pt", "en", "es", "zh"]
    r = Rastro()
    for i in range(1, 4):
        r.trecho(i, continua(0.3))
        r.prova(i, prova_do_idioma(_p(pt=0.98), 3.0))
    r.trecho(4, continua(0.3))
    r.prova(4, prova_do_idioma(_p(en=0.98, pt=0.01), 3.0, {"pt": -1.5, "en": -5.0}))
    assert r.chances(4, C)["pt"] > 0.8


def test_rastro_esquece_o_antigo_sem_perder_a_conta():
    C = ["pt", "en"]
    r = Rastro()
    assert not r.sabe()
    for i in range(1, 60):
        r.trecho(i, continua(0.4))
        r.prova(i, prova_do_idioma({"pt": 0.9, "en": 0.1}, 2.0))
    assert r.sabe() and r.chances(59, C)["pt"] > 0.97 and len(r._trechos) <= 16
    assert abs(sum(r.chances(59, C).values()) - 1) < 1e-9
    r.trecho(60, continua(0.4))
    assert set(r.chances(60, ["pt", "fr"])) == {"pt", "fr"}                 # canais mudaram no ar
    r.zera()
    assert not r.sabe()


def test_a_mesma_pessoa_tem_o_idioma_mais_firme_do_que_uma_pessoa_nova():
    C = ["pt", "en", "es", "zh"]
    chance = {}
    for mesma in (True, None, False):
        r = Rastro()
        for i in range(1, 5):
            r.trecho(i, continua(0.4))
            r.prova(i, prova_do_idioma(_p(pt=0.98), 3.0))
        r.trecho(5, continua(0.4))
        r.fica(5, continua(0.4, mesma=mesma))
        r.prova(5, prova_do_idioma(_p(en=0.97, pt=0.02), 1.6))               # 1,6 s que soam como inglês
        chance[mesma] = r.chances(5, C)["en"]
    assert chance[True] < 0.1 < chance[None] < chance[False] and chance[False] > 0.4


def _conversa(r, falas):
    """falas = [(pessoa, chances pelo som, duração)]: cada uma vem depois de uma pausa, com a pessoa reconhecida."""
    ant = None
    for i, (quem, p, dur) in enumerate(falas, 1):
        r.trecho(i, continua(0.8))
        r.fica(i, continua(0.8, mesma=None if ant is None else float(quem == ant)))
        r.quem(i, quem, 1.0)
        r.prova(i, prova_do_idioma(p, dur))
        ant = quem
    c = r.chances(len(falas), ["pt", "en", "es", "zh"])
    return max(c, key=c.get), c


def test_quem_volta_a_falar_volta_no_idioma_dela():
    en, pt = _p(en=0.97), _p(pt=0.97)
    # o convidado falou inglês, a apresentadora falou português e ele responde só "Thank you."
    falas = [(1, en, 1.4), (1, en, 3.5), (2, pt, 1.5), (2, pt, 2.9), (1, en, 1.0)]
    lang, c = _conversa(Rastro(), falas)
    assert lang == "en" and c["en"] > 0.9
    # outro brasileiro volta depois do inglês, com uma frase cheia de nomes em inglês: continua português
    lang, c = _conversa(Rastro(), [(3, pt, 3.0), (3, pt, 3.0), (1, en, 3.0), (1, en, 3.0), (3, _p(en=0.80, pt=0.15), 1.5)])
    assert lang == "pt"
    # e quem muda de idioma de verdade é ouvido assim que fala uma frase inteira
    lang, c = _conversa(Rastro(), [(3, pt, 3.0), (3, pt, 3.0), (1, en, 3.0), (3, _p(en=0.99, pt=0.002), 3.0)])
    assert lang == "en"


def test_a_lembranca_do_idioma_sobrevive_a_uma_conversa_longa():
    en, pt = _p(en=0.97), _p(pt=0.97)
    falas = [(1, en, 3.0)] + [(2, pt, 3.0)] * 40 + [(1, en, 1.0)]             # 40 frases depois, ele volta
    lang, c = _conversa(Rastro(), falas)
    assert lang == "en" and c["en"] > 0.9


def _alguem(rng, base, ruido=0.55):
    v = base + ruido * rng.standard_normal(len(base)) / np.sqrt(len(base)) * np.linalg.norm(base)
    return v / np.linalg.norm(v)


def test_a_voz_de_cada_pessoa_fica_firme_mesmo_com_palpites_errados():
    rng = np.random.default_rng(1)
    ele, ela = rng.standard_normal(192), rng.standard_normal(192)
    q = QuemFala()
    deu = []
    for k in range(60):                     # um homem de voz aguda (1 palpite errado em 4) conversando com uma mulher
        dele = (k // 3) % 2 == 0
        placar = float(rng.normal(-1.6, 2.2) if dele else rng.normal(3.0, 1.0))
        p = q.soma(Voz(placar, 0.0, _alguem(rng, ele if dele else ela)), float(rng.uniform(1.5, 4.5)))
        deu.append((dele, p.n, p.genero, placar))
    assert len(q.pessoas) == 2
    assert {n for d, n, *_ in deu if d} == {1} and {n for d, n, *_ in deu if not d} == {2}
    assert sum(z > 0 for d, _, _, z in deu if d) >= 5                          # palpites errados houve
    assert all(g == ("M" if d else "F") for d, _, g, _ in deu[6:])             # mas a voz não trocou nenhuma vez


def test_sem_o_modelo_de_assinatura_ainda_segura_a_voz():
    q = QuemFala()
    for placar, certo in ((-3.0, "M"), (0.8, "M"), (-1.0, "M"), (1.0, "M"), (3.5, "F"), (-0.5, "F")):
        assert q.soma(Voz(placar), 3.0).genero == certo


def test_voz_duvidosa_nao_se_mistura_no_retrato_da_pessoa():
    rng = np.random.default_rng(4)
    ele, outro = (v / np.linalg.norm(v) for v in rng.standard_normal((2, 192)))
    q = QuemFala()
    for _ in range(4):
        q.soma(Voz(-4.0, 0.0, _alguem(rng, ele, 0.3)), 3.0)
    antes = q.atual.soma.copy()
    dele = antes / np.linalg.norm(antes)
    fora = outro - (outro @ dele) * dele
    meio = 0.32 * dele + np.sqrt(1 - 0.32 ** 2) * fora / np.linalg.norm(fora)  # parecida, mas não o bastante
    p, chance, mesma = q.reconhece(Voz(-4.0, 0.0, meio), 1.2)
    assert p is q.atual and 0.1 < chance < 0.5 and mesma < 0.5
    assert q.soma(Voz(-4.0, 0.0, meio), 1.2) is q.pessoas[0] and np.allclose(q.atual.soma, antes)
    novo = q.soma(Voz(-4.0, 0.0, _alguem(rng, outro, 0.3)), 3.0)              # quando fala mais, é reconhecido como outro
    assert novo is not q.pessoas[0] and len(q.pessoas) == 2 and q.certeza == 1.0
