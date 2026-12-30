"""A frase em construção: a tradução acompanha a frase enquanto ela cresce e só é dito o que não muda mais."""
import numpy as np
import pytest

from tf_traduz.emenda import firme_ate, palavras
from tf_traduz.engine import ChannelCfg, Engine, EngineCfg
from tf_traduz.fakes import FakeGender, FakeStt, fala, silencio, vad_energia
from tf_traduz.mt import FakeTranslator
from tf_traduz.offline import run_offline
from tf_traduz.tts import FakeTts


@pytest.mark.parametrize("inteira, curta, lang, firme", [
    ("After that, we moved on.", "After that, we passed.", "en", "After that, we"),
    ("Depois disso, passamos a ter sempre", "Depois disso, passamos a", "pt", "Depois disso, passamos a"),
    ("Tudo diferente aqui", "Nada igual", "pt", ""),
    ("vendeu 35 mil carros", "vendeu 30 carros", "pt", "vendeu"),           # o número não fica pela metade
    ("我们去年在伦敦也遇到了", "我们去年在巴黎", "zh", "我们去年在"),
    ("", "qualquer coisa", "pt", ""),
])
def test_ate_onde_duas_traducoes_dizem_o_mesmo(inteira, curta, lang, firme):
    assert inteira[:firme_ate(inteira, curta, lang)] == firme


class VozQueAnota(FakeTts):
    def __init__(self):
        self.ditos = []

    def synth(self, texto, lang_code, sid, speed=1.0):
        self.ditos.append(texto)
        return super().synth(texto, lang_code, sid, speed)


class SttDeTexto(FakeStt):
    """Diz as palavras do roteiro na proporção do tempo ouvido. O ponto final só vem com a frase inteira."""

    def __init__(self, texto, dur):
        super().__init__()
        self.pal, self.dur, self.de = texto.split(), dur, 0

    def transcribe(self, x16, candidates=None, antes=None, vale=1.0, contexto="", lang=""):
        o = super().transcribe(x16, candidates, antes, vale, contexto, lang)
        a, b = (self.de / 16000 - 0.5) / self.dur, ((self.de + len(x16)) / 16000 - 0.5) / self.dur
        i, j = max(0, round(a * len(self.pal))), min(len(self.pal), round(b * len(self.pal)))
        o.texto = " ".join(self.pal[i:j]) + ("." if j == len(self.pal) else "")
        return o


class TradutorApressado(FakeTranslator):
    """Como o tradutor de verdade diante de uma frase pela metade: inventa um fim para ela."""

    def translate(self, texto, src, tgt, timeout=20.0, antes=("", "")):
        self.calls.append((texto, src, tgt))
        t = texto.strip()
        return t.upper() if t.endswith(".") else f"{t.upper()} FIM INVENTADO."


def _motor(stt, tr, voz, cfg=None):
    eng = Engine(cfg or EngineCfg(), None, translator=tr, stt=stt, tts=voz, gender=FakeGender(), frame_fn=vad_energia)
    eng.set_channels([ChannelCfg("p", "pt"), ChannelCfg("e", "en")])
    eng.load()
    eng.start()
    ler = eng.ring16.read
    eng.ring16.read = lambda pos, n: (setattr(stt, "de", pos), ler(pos, n))[1]
    return eng


FRASE = "depois disso a gente passou a ter sempre uma pessoa ouvindo a transmissão com fone do começo até o fim do evento"


def test_fim_inventado_pelo_tradutor_nunca_e_dito_quando_a_frase_continua():
    """Oito segundos sem respirar: o primeiro pedaço para no meio da oração. Até a 0.2.2 o público ouvia o fim que o tradutor
    inventava para ele ("After that, we moved on."). Agora esse fim espera, e o que se ouve é a frase certa, inteira, uma vez."""
    stt, tr, voz = SttDeTexto(FRASE, 8.0), TradutorApressado(), VozQueAnota()
    eng = _motor(stt, tr, voz)
    run_offline(eng, np.concatenate([silencio(0.5), fala("pt", 8.0), silencio(1.5)]))
    eng.stop()
    dito = " ".join(voz.ditos)
    assert len(voz.ditos) >= 2 and "INVENTADO" not in dito
    assert [p[0] for p in palavras(dito, "en")] == [p[0] for p in palavras(FRASE, "pt")]
    assert eng.channel("e").n_perdidas == 0 and eng.channel("e").n_tts == len(voz.ditos)


def test_quem_fala_para_no_meio_da_frase_e_o_fim_guardado_e_dito_como_esta():
    """A pessoa parou sem terminar. Depois de 0,7 s de silêncio o que estava guardado sai, na ordem, e nada conta como pulado."""
    class SttSemPonto(FakeStt):
        def transcribe(self, x16, candidates=None, antes=None, vale=1.0, contexto="", lang=""):
            o = super().transcribe(x16, candidates, antes, vale, contexto, lang)
            o.texto = "um dois tres quatro cinco seis"
            return o
    tr, voz = FakeTranslator(), VozQueAnota()
    eng = _motor(SttSemPonto(), tr, voz)
    outs, _ = run_offline(eng, np.concatenate([silencio(0.5), fala("pt", 3.0), silencio(3.0)]))
    eng.stop()
    assert voz.ditos == ["[en] um dois tres quatro", "cinco seis"]
    assert eng.channel("e").n_tts == 2 and eng.channel("e").n_perdidas == 0
    assert len(tr.calls) == 2                                          # a frase toda, e sem as duas últimas palavras


def test_reticencias_do_reconhecimento_querem_dizer_que_a_frase_nao_acabou():
    """"Ela não é uma cerveja elaborada, mas..." e a pessoa continua: o fim espera, e as reticências não vão para o tradutor."""
    from tf_traduz.engine import Segment, _Linha
    tr = FakeTranslator()
    eng, linha = Engine(EngineCfg(), None, translator=tr), _Linha("en")
    a = Segment(id=1, onset16=0, contiguous=False, pausa=1.0, lang="pt", text="Ela não é uma cerveja elaborada, mas...")
    b = Segment(id=2, onset16=0, contiguous=False, pausa=0.1, lang="pt", text="é prazerosa e refrescante.")
    solta, guarda = eng._firme(a, linha)
    assert solta == "[en] Ela não é uma cerveja" and guarda == "elaborada, mas"        # as reticências não vão para o tradutor
    assert not linha.nova(b)
    assert eng._firme(b, linha) == ("elaborada, mas é prazerosa e refrescante.", "")
    assert tr.calls[-1][0] == "Ela não é uma cerveja elaborada, mas é prazerosa e refrescante."
    linha.fecha()


def test_computador_lento_nao_traduz_duas_vezes(monkeypatch):
    monkeypatch.setattr("tf_traduz.engine.TRADUZIR_RAPIDO", -1.0)       # como se cada tradução levasse segundos
    stt, tr, voz = SttDeTexto(FRASE, 8.0), FakeTranslator(), VozQueAnota()
    eng = _motor(stt, tr, voz)
    run_offline(eng, np.concatenate([silencio(0.5), fala("pt", 8.0), silencio(1.5)]))
    eng.stop()
    assert len(tr.calls) == eng.stats["segs"]                           # uma tradução por trecho, dita inteira, como até a 0.2.2
    assert [p[0] for p in palavras(" ".join(voz.ditos), "en") if p[0] != "en"] == [p[0] for p in palavras(FRASE, "pt")]


def test_outra_pessoa_entra_e_o_fim_guardado_da_primeira_sai_antes():
    class SttDois(FakeStt):
        def transcribe(self, x16, candidates=None, antes=None, vale=1.0, contexto="", lang=""):
            o = super().transcribe(x16, candidates, antes, vale, contexto, lang)
            o.texto = "primeira pessoa falando sem terminar" if o.lang == "pt" else "second person here."
            return o
    tr, voz = FakeTranslator(), VozQueAnota()
    eng = _motor(SttDois(), tr, voz)
    # ela para sem terminar e, meio segundo depois, um homem responde em inglês
    run_offline(eng, np.concatenate([silencio(0.5), fala("pt", 3.0, fem=True), silencio(0.5), fala("en", 2.5), silencio(2.0)]))
    eng.stop()
    assert voz.ditos[:2] == ["[en] primeira pessoa falando", "sem terminar"] and "[pt] second person here." in voz.ditos
    assert eng.channel("e").n_perdidas == 0 and eng.channel("p").n_perdidas == 0


# ---------------------------------------------------------------------- a frase ouvida de novo inteira
class SttDasPontas(SttDeTexto):
    """Como o reconhecimento de verdade: ouvindo só um pedaço do meio da frase, erra a primeira palavra dele. Ouvindo desde o
    começo da frase, acerta todas."""

    def __init__(self, texto, dur):
        super().__init__(texto, dur)
        self.janelas = []

    def transcribe(self, x16, candidates=None, antes=None, vale=1.0, contexto="", lang=""):
        o = super().transcribe(x16, candidates, antes, vale, contexto, lang)
        self.janelas.append(len(x16) / 16000)
        pal = o.texto.split()
        if pal and pal[0] != self.pal[0]:
            pal[0] = "errada"
        o.texto = " ".join(pal)
        return o


class TradutorQueContinua(FakeTranslator):
    """Palavra por palavra, e continua de onde o público parou de ouvir, como o de verdade é obrigado a fazer."""

    def continua(self, fonte, dito, src, tgt, timeout=20.0):
        self.calls.append((fonte, src, tgt))
        return " ".join(fonte.split()[len(dito.split()):])


@pytest.mark.parametrize("rapido", [True, False])
def test_frase_em_pedacos_e_ouvida_de_novo_inteira(monkeypatch, rapido):
    """Oito segundos sem respirar chegam em pedaços, e o reconhecimento erra na ponta de cada um. Com folga no computador a frase
    é ouvida de novo desde o começo, e a tradução sai do texto certo. Sem folga, fica a soma dos pedaços, como até a 0.3.0."""
    if not rapido:
        monkeypatch.setattr("tf_traduz.engine.OUVIR_RAPIDO", -1.0)
    stt, tr, voz = SttDasPontas(FRASE, 8.0), TradutorQueContinua(), VozQueAnota()
    eng = _motor(stt, tr, voz)
    run_offline(eng, np.concatenate([silencio(0.5), fala("pt", 8.0), silencio(1.5)]))
    eng.stop()
    dito = [p[0] for p in palavras(" ".join(voz.ditos), "pt")]
    assert eng.stats["segs"] >= 2 and eng.channel("e").n_perdidas == 0
    if rapido:
        assert dito == [p[0] for p in palavras(FRASE, "pt")] and eng.stats["junto"] == eng.stats["segs"] - 1
        assert max(stt.janelas) > 7.5                                   # ouviu a frase toda de uma vez
    else:
        assert "errada" in dito and eng.stats["junto"] == 0 and max(stt.janelas) < 6.5


def test_escuta_inteira_que_nao_serve_fica_de_fora():
    """A escuta da frase inteira voltou com meia dúzia de palavras a menos (acontece com música ou palmas no meio): vale a soma dos
    pedaços, e nada se perde."""
    class SttQueEncolhe(SttDeTexto):
        def transcribe(self, x16, candidates=None, antes=None, vale=1.0, contexto="", lang=""):
            o = super().transcribe(x16, candidates, antes, vale, contexto, lang)
            if len(x16) > 7.0 * 16000:
                o.texto = "obrigado."
            return o
    stt, tr, voz = SttQueEncolhe(FRASE, 8.0), TradutorQueContinua(), VozQueAnota()
    eng = _motor(stt, tr, voz)
    run_offline(eng, np.concatenate([silencio(0.5), fala("pt", 8.0), silencio(1.5)]))
    eng.stop()
    assert [p[0] for p in palavras(" ".join(voz.ditos), "pt")] == [p[0] for p in palavras(FRASE, "pt")]
    assert eng.channel("e").n_perdidas == 0


def test_escuta_inteira_cara_demais_da_folga_aos_proximos(monkeypatch):
    """Num computador em que ouvir a frase de novo leva mais de um segundo, ele para de fazer isso por um tempo."""
    monkeypatch.setattr("tf_traduz.engine.JUNTO_CARO", -1.0)
    stt, tr, voz = SttDeTexto(FRASE + " e depois disso tudo ficou bem mais simples para toda a equipe da casa", 13.0), TradutorQueContinua(), VozQueAnota()
    eng = _motor(stt, tr, voz)
    run_offline(eng, np.concatenate([silencio(0.5), fala("pt", 13.0), silencio(1.5)]))
    eng.stop()
    assert eng.stats["segs"] >= 3 and eng.stats["junto"] == 1 and eng.channel("e").n_perdidas == 0


@pytest.mark.parametrize("junto, soma, partida, lang, vale", [
    ("O parque tem 14 zonas, cada uma com a sua fauna.", "O parque tem duas. 14 zonas, usa a fauna.", "", "pt",
     "O parque tem 14 zonas, cada uma com a sua fauna."),
    ("Hoje tivemos cinquenta mil aces.", "Hoje tivemos cinquenta mil", "aces", "pt", "Hoje tivemos cinquenta mil"),
    ("Hoje tivemos cinquenta mil acessos", "Hoje tivemos cinquenta mil", "aces", "pt", "Hoje tivemos cinquenta mil acessos"),
    ("Obrigado.", "Hoje tivemos cinquenta mil acessos e mais de cem mil visitas", "", "pt", ""),
    ("Hoje tivemos " + "muitos acessos " * 12, "Hoje tivemos muitos acessos", "", "pt", ""),
    ("", "Hoje", "", "pt", ""),
])
def test_quando_a_escuta_inteira_vale(junto, soma, partida, lang, vale):
    from tf_traduz.emenda import confere_a_frase
    assert confere_a_frase(junto, soma, partida, lang) == vale


def test_placa_de_video_e_lida_do_driver_e_nunca_derruba_nada(monkeypatch):
    from types import SimpleNamespace
    from tf_traduz import vigia
    monkeypatch.setattr(vigia.shutil, "which", lambda nome: None)
    assert vigia.placa_de_video() is None                               # sem placa NVIDIA
    monkeypatch.setattr(vigia.shutil, "which", lambda nome: "nvidia-smi")
    monkeypatch.setattr(vigia.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="7421, 8188, 93\n"))
    usada, total, ocupada = vigia.placa_de_video()
    assert (round(usada, 1), round(total, 1), ocupada) == (7.2, 8.0, 93)
    monkeypatch.setattr(vigia.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="erro qualquer"))
    assert vigia.placa_de_video() is None


def test_resumo_de_um_minuto_vai_para_o_registro(caplog):
    """Uma linha por minuto, com os tempos e o que cada canal fez: é por ela que se vê depois o que houve num evento."""
    import logging
    stt, tr, voz = SttDeTexto(FRASE, 8.0), TradutorQueContinua(), VozQueAnota()
    eng = _motor(stt, tr, voz)
    with caplog.at_level(logging.INFO, logger="tf_traduz.engine"):
        run_offline(eng, np.concatenate([silencio(0.5), fala("pt", 8.0), silencio(53.0)]))
        eng.stop()
    resumo = [r.getMessage() for r in caplog.records if r.getMessage().startswith("resumo:")]
    assert len(resumo) == 1 and "frase inteira" in resumo[0] and "en: " in resumo[0] and "0 puladas" in resumo[0]


# ---------------------------------------------------------------------- pausa curta depois de um ponto: a frase acabou?
class SttComPonto(SttDeTexto):
    """Como o reconhecimento de verdade: põe ponto final em todo trecho que termina em pausa. Ouvindo a frase inteira, o ponto
    só fica onde a frase acaba mesmo (as palavras do roteiro que já vêm com ponto)."""

    def transcribe(self, x16, candidates=None, antes=None, vale=1.0, contexto="", lang=""):
        o = super().transcribe(x16, candidates, antes, vale, contexto, lang)
        o.texto = o.texto.rstrip(".") + "."
        return o


def _duas_metades(stt, tr, voz, monkeypatch=None, rapido=True):
    if not rapido:
        monkeypatch.setattr("tf_traduz.engine.OUVIR_RAPIDO", -1.0)
    eng = _motor(stt, tr, voz)
    # a pessoa respira 0,4 s no meio: o detector fecha o trecho ali
    run_offline(eng, np.concatenate([silencio(0.5), fala("pt", 3.0), silencio(0.4), fala("pt", 3.0), silencio(1.5)]))
    eng.stop()
    return eng


@pytest.mark.parametrize("rapido", [True, False])
def test_respiro_no_meio_da_frase_nao_parte_a_traducao_em_duas(monkeypatch, rapido):
    """“…com fone do começo. | até o fim do evento.”: o ponto do meio é do reconhecimento, não de quem fala. Ouvindo os dois
    trechos juntos ele some, e o segundo é traduzido como continuação da frase, não como frase solta."""
    stt, tr, voz = SttComPonto(FRASE, 6.4), TradutorQueContinua(), VozQueAnota()
    eng = _duas_metades(stt, tr, voz, monkeypatch, rapido)
    assert eng.stats["segs"] == 2 and eng.channel("e").n_perdidas == 0
    inteira = [p[0] for p in palavras(FRASE, "pt")]
    assert [p[0] for p in palavras(" ".join(voz.ditos), "pt")] == inteira          # tudo dito, uma vez só, na ordem
    ultima = [p[0] for p in palavras(tr.calls[-1][0], "pt")]
    if rapido:
        assert ultima == inteira and eng.stats["junto"] == 1                        # o tradutor recebeu a frase inteira
    else:
        assert len(ultima) < len(inteira) and eng.stats["junto"] == 0              # sem folga, o segundo trecho vai sozinho


def test_frase_que_acabou_mesmo_nao_e_emendada_na_seguinte():
    """Duas frases com um respiro entre elas. Ouvindo junto, o ponto continua no lugar: a segunda é outra frase."""
    duas = "a primeira frase termina exatamente aqui no meio. e depois dela vem outra frase bem diferente assim"
    stt, tr, voz = SttComPonto(duas, 6.4), TradutorQueContinua(), VozQueAnota()
    eng = _duas_metades(stt, tr, voz)
    assert eng.stats["segs"] == 2 and eng.stats["junto"] == 1 and eng.channel("e").n_perdidas == 0
    assert [p[0] for p in palavras(tr.calls[-1][0], "pt")] == [p[0] for p in palavras(duas.split(". ")[1], "pt")]
    assert [p[0] for p in palavras(" ".join(voz.ditos), "pt")] == [p[0] for p in palavras(duas, "pt")]


@pytest.mark.parametrize("junto, anterior, acabou", [
    ("Você pode ver as pirâmides no escuro e no silêncio antes de o show começar.", "Você pode ver as pirâmides no escuro e no silêncio.", False),
    ("Você pode ver as pirâmides no escuro e no silêncio. Antes de o show começar, sente-se.", "Você pode ver as pirâmides no escuro e no silêncio.", True),
    ("e por muitas técnicas do Yoga indiano.", "e por muitas técnicas do I.", False),          # a ponta mal ouvida não engana
    ("O parque tem 14 zonas... e muitas espécies.", "O parque tem 14 zonas.", False),          # reticências: não acabou
    ("Você pode ver as pirâmides.", "Você pode ver as pirâmides.", True),                      # não foi além: não dá para saber
    ("Outra coisa totalmente diferente aqui agora.", "Você pode ver as pirâmides.", True),
])
def test_ouvindo_junto_se_sabe_se_a_frase_acabou(junto, anterior, acabou):
    from tf_traduz.emenda import acaba_antes
    assert acaba_antes(junto, anterior, "pt") is acabou


def test_primeiro_trecho_curto_nao_faz_o_seguinte_sair_com_fim_inventado():
    """“Esquiar é uma atividade” é curto demais para se saber o que fica firme, e espera. O trecho seguinte ainda é medido (sem as
    duas últimas palavras): não sai inteiro, com o fim que o tradutor inventa, só porque o anterior esperou."""
    from tf_traduz.engine import Segment, _Linha
    tr = TradutorApressado()
    eng, linha = Engine(EngineCfg(), None, translator=tr), _Linha("en")
    a = Segment(id=1, onset16=0, contiguous=False, pausa=1.0, lang="pt", text="esquiar é uma atividade", cortado=True)
    b = Segment(id=2, onset16=0, contiguous=True, pausa=0.0, lang="pt", text="importante na viagem para muitos entusiastas", cortado=True)
    c = Segment(id=3, onset16=0, contiguous=True, pausa=0.0, lang="pt", text="conhecidos como ski bums.")
    assert eng._firme(a, linha) == ("", "ESQUIAR É UMA ATIVIDADE FIM INVENTADO.")
    solta, guarda = eng._firme(b, linha)
    assert solta == "ESQUIAR É UMA ATIVIDADE IMPORTANTE NA VIAGEM PARA" and "INVENTADO" in guarda
    assert "INVENTADO" not in eng._firme(c, linha)[0]
    linha.fecha()


def test_ponto_final_ja_ouvido_nao_faz_o_tradutor_parar_quando_a_frase_continua():
    """“…sobre a política relacionada.” foi dito com ponto, e a frase continuava: “ao Oriente Médio”. O tradutor é obrigado a
    seguir de “…policy”, sem o ponto; com o ponto ele dava a frase por terminada e o resto era traduzido solto, sem contexto."""
    from tf_traduz.engine import Segment, _Linha

    class TradutorQueParaNoPonto(FakeTranslator):
        def continua(self, fonte, dito, src, tgt, timeout=20.0):
            self.calls.append((fonte, dito))
            if dito.endswith("."):
                return ""                                               # como o de verdade: depois de um ponto, não há o que continuar
            return " ".join(fonte.upper().split()[len(dito.split()):])
    tr = TradutorQueParaNoPonto()
    eng, linha = Engine(EngineCfg(), None, translator=tr), _Linha("en")
    a = Segment(id=1, onset16=0, contiguous=False, pausa=1.0, lang="pt", text="um consenso sobre a política relacionada.")
    b = Segment(id=2, onset16=0, contiguous=True, pausa=0.0, lang="pt", text="ao Oriente Médio.")
    linha.de = b.de = 1
    b.junto = "um consenso sobre a política relacionada ao Oriente Médio."
    assert eng._firme(a, linha) == ("UM CONSENSO SOBRE A POLÍTICA RELACIONADA.", "")
    assert not linha.nova(b)
    assert eng._firme(b, linha) == ("AO ORIENTE MÉDIO.", "")
    assert tr.calls[-1] == (b.junto, "UM CONSENSO SOBRE A POLÍTICA RELACIONADA")     # a frase inteira, e o que foi dito sem o ponto
    linha.fecha()


def test_frase_que_acabou_mesmo_ganha_o_ponto_de_volta():
    """Duas frases seguidas sem pausa: o tradutor é quem põe o ponto entre elas, e ele não é dito como palavra."""
    from tf_traduz.engine import Segment, _Linha
    tr = FakeTranslator()
    eng, linha = Engine(EngineCfg(), None, translator=tr), _Linha("en")
    a = Segment(id=1, onset16=0, contiguous=False, pausa=1.0, lang="pt", text="A primeira acabou.")
    b = Segment(id=2, onset16=0, contiguous=True, pausa=0.0, lang="pt", text="A segunda também.")
    assert eng._firme(a, linha) == ("[en] A primeira acabou.", "")
    assert eng._firme(b, linha) == ("A segunda também.", "")
    assert linha.dito == "[en] A primeira acabou. A segunda também."
    linha.fecha()


def test_trecho_com_ponto_nao_e_dito_inteiro_se_a_frase_ouvida_junto_ainda_esta_pela_metade():
    """O trecho sozinho soou como “…patient and understanding,” (oração fechada). A frase ouvida inteira termina em “…patient in
    understanding the” (pela metade). O tradutor inventa um fim para ela, e esse fim não pode ser dito."""
    from tf_traduz.engine import Segment, _Linha
    tr = TradutorApressado()
    eng, linha = Engine(EngineCfg(), None, translator=tr), _Linha("pt")
    a = Segment(id=1, onset16=0, contiguous=False, pausa=1.0, lang="en", text="When you went abroad at first,")
    b = Segment(id=2, onset16=0, contiguous=True, pausa=0.0, lang="en", text="people were probably patient and understanding,")
    linha.de = b.de = 1
    b.junto = "When you went abroad at first, people were probably patient in understanding the"
    eng._firme(a, linha)
    solta, guarda = eng._firme(b, linha)
    assert "INVENTADO" not in solta and "INVENTADO" in guarda
    linha.fecha()
