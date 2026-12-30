"""Fala cortada sem pausa: a palavra partida pelo corte não pode virar outra. Os textos são do reconhecimento de verdade."""
import numpy as np
import pytest

from tf_traduz.dsp import SR_ANA
from tf_traduz.emenda import palavras, tira_a_partida, tira_o_repetido
from tf_traduz.engine import ChannelCfg, Engine, EngineCfg
from tf_traduz.fakes import FakeGender, FakeStt, fala, silencio, vad_energia
from tf_traduz.mt import FakeTranslator
from tf_traduz.offline import run_offline
from tf_traduz.tts import FakeTts


@pytest.mark.parametrize("ate, com, lang, texto, partida, segue", [
    # "50 mil ace|ssos": saiu "a 100"
    ("E pela internet passou de 50 mil a 100.", "E pela internet passou de 50 mil acessos.", "pt",
     "E pela internet passou de 50 mil", "a 100.", "acessos."),
    ("entender como o mundo funciona através do mecanismo.", "entender como o mundo funciona através do método científico.", "pt",
     "entender como o mundo funciona através do", "mecanismo.", "método científico."),
    # algarismo ou por extenso é a mesma coisa, e a frase que segue não terminou ali
    ("o número oficial de mortos foi 8.", "o número oficial de mortos foi oito, e outros confirmam", "pt",
     "o número oficial de mortos foi 8,", "", "e outros confirmam"),
    ("the company sold 35.", "the company sold thirty-five thousand cars", "en", "the company sold 35", "", "thousand cars"),
    ("a empresa vendeu 35.", "a empresa vendeu 30 mil carros", "pt", "a empresa vendeu", "35.", "30 mil carros"),
    ("continuaram durante toda a noite.", "continuaram durante toda a noite, ao passo que não se viam.", "pt",
     "continuaram durante toda a noite,", "", "ao passo que não se viam."),
    ("在会场，大约有三千人参加，通过互联网超", "在会场，大约有三千人参加，通过互联网参与人数", "zh",
     "在会场，大约有三千人参加，通过互联网", "超", "参与人数"),
    # sem nada a mais para comparar, ou com textos que não se parecem, não mexe
    ("Bom dia.", "Bom dia.", "pt", "Bom dia.", "", ""),
    ("Bom dia a todos.", "Outra coisa completamente diferente", "pt", "Bom dia a todos.", "", ""),
    ("", "nada", "pt", "", "", ""),
])
def test_palavra_partida_sai_do_fim(ate, com, lang, texto, partida, segue):
    assert tira_a_partida(ate, com, lang) == (texto, partida, segue)


@pytest.mark.parametrize("novo, esperado", [
    ("50 mil acessos ao mesmo tempo.", "acessos ao mesmo tempo."),
    ("Quenta mil acessos ao mesmo tempo.", "acessos ao mesmo tempo."),        # o recuo começou no meio de outra palavra
    ("E acessos ao mesmo tempo.", "acessos ao mesmo tempo."),                 # nem "mil" se ouviu: vale a palavra que se sabe que vem
    ("Outra coisa qualquer.", None),                                          # as pontas não se encontram: quem chama ouve só o trecho
    ("", None),
])
def test_o_que_ja_foi_dito_sai_do_comeco(novo, esperado):
    assert tira_o_repetido(novo, "E pela internet passou de 50 mil", "acessos.", "pt", 0.6) == esperado


def test_numero_e_lido_como_se_fala():
    assert [p[0] for p in palavras("Foram 3.000 pessoas, uns 35 carros-fortes e duas motos.", "pt")] == (
        "foram três mil pessoas uns trinta e cinco carros fortes e dois motos".split())


class SttDeRoteiro(FakeStt):
    """Ouve um roteiro [(início s, fim s, palavra)] e, como o Whisper, completa com outra a palavra que o corte partiu."""

    def __init__(self, roteiro):
        super().__init__()
        self.roteiro, self.de, self.pedidos = roteiro, 0, 0

    def transcribe(self, x16, candidates=None, antes=None, vale=1.0, contexto="", lang=""):
        o = super().transcribe(x16, candidates, antes, vale, contexto, lang)
        a, b, sai = self.de / SR_ANA, (self.de + len(x16)) / SR_ANA, []
        for ini, fim, p in self.roteiro:
            dentro = (min(b, fim) - max(a, ini)) / (fim - ini)
            if dentro > 0.95:
                sai.append(p)
            elif dentro > 0.15:
                sai.append(f"in{p[:2]}" if ini < a else f"{p[:2]}xo")
        self.pedidos += 1
        o.texto = " ".join(sai) + "."
        return o


class VozQueAnota(FakeTts):
    def __init__(self):
        self.ditos = []

    def synth(self, texto, lang_code, sid, speed=1.0):
        self.ditos.append(texto)
        return super().synth(texto, lang_code, sid, speed)


@pytest.mark.parametrize("rapido", [True, False])
def test_corte_a_forca_nao_inventa_nem_repete_palavra(monkeypatch, rapido):
    """Doze segundos sem respirar. No computador rápido o público ouve todas as palavras, uma vez cada. No lento, em que ouvir de
    novo atrasaria tudo, fica como sai do corte."""
    if not rapido:
        monkeypatch.setattr("tf_traduz.engine.OUVIR_RAPIDO", -1.0)
    ditas = ("então quando gente começou fazer transmissão vivo havia nada disso agora tudo mudou muito porque chegou internet rápida "
             "câmera boa barata qualquer pessoa consegue montar estúdio casa").split()
    passo = 12.0 / len(ditas)
    stt, voz = SttDeRoteiro([(0.5 + k * passo, 0.5 + (k + 1) * passo, p) for k, p in enumerate(ditas)]), VozQueAnota()
    eng = Engine(EngineCfg(), None, translator=FakeTranslator(), stt=stt, tts=voz, gender=FakeGender(), frame_fn=vad_energia)
    eng.set_channels([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    eng.load()
    eng.start()
    ler = eng.ring16.read
    eng.ring16.read = lambda pos, n: (setattr(stt, "de", pos), ler(pos, n))[1]
    run_offline(eng, np.concatenate([silencio(0.5), fala("pt", 12.0), silencio(1.0)]))
    eng.stop()
    ouvidas = [p[0] for d in voz.ditos for p in palavras(d, "pt") if p[0] != "en"]       # "[en]" é a marca do tradutor de mentira
    assert eng.stats["segs"] >= 3 and eng.channel("e").n_perdidas == 0
    if rapido:
        assert ouvidas == ditas
    else:
        assert stt.pedidos == eng.stats["segs"] and ouvidas != ditas
