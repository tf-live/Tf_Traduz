"""O português do programa é o do Brasil: pedido de tradução, nome na tela e a conferência automática."""
from tf_traduz import selftest as st
from tf_traduz.langs import LANGS
from tf_traduz.mt import build_prompt

BR = ["Estou assistindo ao jogo no meu celular.", "O ônibus sai da estação de trem às sete.",
      "Por favor, salve o arquivo e desligue a tela.", "Nossa equipe está trabalhando neste projeto agora.",
      "Tomamos café da manhã e depois fomos ao banheiro.", "Use o mouse para registrar seu nome de usuário.",
      "As crianças estão tomando sorvete na calçada.", "Vou pegar o metrô e te ligo mais tarde."]
PT = ["Estou a ver o jogo no meu telemóvel.", "O autocarro parte da estação de comboios às sete.",
      "Por favor, guarde o ficheiro e desligue o ecrã.", "A nossa equipa está a trabalhar neste projeto agora.",
      "Tomámos o pequeno-almoço e depois fomos à casa de banho.", "Utilize o rato para registar o seu nome de utilizador.",
      "As crianças estão a comer gelado no passeio.", "Vou apanhar o metro e ligo-te mais tarde."]


class _Fixo:
    def __init__(self, respostas):
        self.respostas, self.i, self.codigos = respostas, 0, []

    def translate(self, texto, src, tgt, timeout=20.0, tgt_code=None):
        self.codigos.append(tgt_code)
        self.i += 1
        return self.respostas[(self.i - 1) % len(self.respostas)]


def test_pedido_de_traducao_e_nome_sao_do_brasil():
    p = build_prompt("Good morning.", "en", "pt")
    assert "English (en) to Portuguese (pt-BR) translator" in p and "pt-PT" not in p
    assert "Portuguese (pt-BR) to English (en) translator" in build_prompt("Bom dia.", "pt", "en")
    assert LANGS["pt"].mt_code == "pt-BR" and LANGS["pt"].nome_longo == "Português (Brasil)"


def test_conferencia_aprova_o_portugues_do_brasil_e_reprova_o_de_portugal():
    ok, resumo, det = st.confere_pt_br(_Fixo(BR))
    assert ok and "8 de 8" in resumo and "formas de Portugal: 0" in resumo
    ok, resumo, det = st.confere_pt_br(_Fixo(PT))
    assert not ok and "formas de Portugal: 8" in resumo and all(d.startswith("✗") for d in det)
    # uma única forma de Portugal no meio já reprova
    mistura = list(BR)
    mistura[2] = PT[2]
    assert not st.confere_pt_br(_Fixo(mistura))[0]
    # a comparação com pt-PT é pedida à parte e não muda o resultado
    tr = _Fixo(BR)
    ok, _, det = st.confere_pt_br(tr, com_contraste=True)
    assert ok and tr.codigos[:8] == [None] * 8 and tr.codigos[8:] == ["pt-PT"] * 5


def test_voz_padrao_do_portugues_e_a_de_sotaque_brasileiro():
    from tf_traduz.langs import vozes, voz_padrao
    assert (voz_padrao("pt", "M"), voz_padrao("pt", "F")) == (8, 2)          # M4 e F3
    assert (voz_padrao("en", "M"), voz_padrao("en", "F")) == (5, 0)          # os outros idiomas não mudam
    assert voz_padrao("pt", "M") in dict(map(reversed, vozes("pt")["M"])) and voz_padrao("pt", "F") in dict(map(reversed, vozes("pt")["F"]))


def test_mulher_diz_obrigada_e_homem_diz_obrigado():
    from tf_traduz.mt import concorda_genero as c
    assert c("Muito obrigado pelo convite.", "pt", "F") == "Muito obrigada pelo convite."
    assert c("Bom dia. Obrigado a todos, e muito obrigado.", "pt", "F") == "Bom dia. Obrigada a todos, e muito obrigada."
    assert c("Obrigada. Vamos começar.", "pt", "M") == "Obrigado. Vamos começar."
    assert c("Ele foi obrigado a sair.", "pt", "F") == "Ele foi obrigado a sair."
    assert c("Thank you.", "en", "F") == "Thank you." and c("Muito obrigado.", "pt", None) == "Muito obrigado."


def test_o_canal_portugues_fala_e_mostra_obrigada_para_palestrante_mulher():
    import numpy as np

    from test_engine import ChannelCfg, _motor, fala, run_offline, silencio

    class Tr:
        backend = "teste"
        def translate(self, texto, src, tgt, timeout=20.0, antes=("", "")):
            return "Muito obrigado pelo convite."

    for fem, esperado in ((True, "Muito obrigada pelo convite."), (False, "Muito obrigado pelo convite.")):
        eng, _ = _motor([ChannelCfg("p", "pt"), ChannelCfg("e", "en")], tr=Tr())
        run_offline(eng, np.concatenate([silencio(0.5), fala("en", 2.0, fem=fem), silencio(1.0)]))
        eng.stop()
        assert eng.channel("p").last_text == esperado


def test_traducao_em_pedacos_continua_a_frase_e_nao_perde_pedaco():
    from tf_traduz.mt import LlamaTranslator, build_prompt
    tr = LlamaTranslator("x", "y")
    pedidos = []

    def completa(prompt, letras, tgt, timeout):
        pedidos.append(prompt)
        return respostas.pop(0)
    tr._completa = completa
    antes = ("mas quem estava em casa", "but the people at home")
    respostas = [" couldn't hear anything at all."]
    assert tr.translate("não ouvia absolutamente nada.", "pt", "en", antes=antes) == "couldn't hear anything at all."
    assert pedidos == [build_prompt("mas quem estava em casa não ouvia absolutamente nada.", "pt", "en") + "but the people at home"]
    pedidos.clear()
    respostas = [".", "From beginning to end."]                       # o modelo achou que a frase já tinha acabado
    assert tr.translate("do começo até o fim.", "pt", "en", antes=antes) == "From beginning to end."
    assert pedidos[1] == build_prompt("do começo até o fim.", "pt", "en")
    pedidos.clear()
    respostas = ["Good morning."]
    assert tr.translate("Bom dia.", "pt", "en") == "Good morning." and len(pedidos) == 1


def test_quando_a_frase_continua_e_quando_comeca_outra():
    from tf_traduz.engine import Segment, _Linha
    l = _Linha("en")
    s = lambda i, texto, pausa, lang="pt": Segment(id=i, onset16=0, contiguous=False, pausa=pausa, lang=lang, text=texto)     # noqa: E731
    a = s(1, "Na sala estava tudo perfeito,", 1.0)
    assert l.frase_ate_aqui(a) == ("", "")
    l.soma(a, "In the room everything was perfect,")
    b = s(2, "mas quem estava em casa", 0.3)
    assert l.frase_ate_aqui(b) == ("Na sala estava tudo perfeito,", "In the room everything was perfect,")
    l.soma(b, "but the people at home")
    assert l.frase_ate_aqui(s(3, "não ouvia nada.", 0.1))[0] == "Na sala estava tudo perfeito, mas quem estava em casa"
    for outra in (s(3, "Olha,", 0.9), s(3, "Yes", 0.1, "en"), s(4, "pulou um", 0.1)):      # pausa de verdade, outro idioma, trecho perdido
        l.soma(b, "x")
        assert l.frase_ate_aqui(outra) == ("", "")
    c = s(5, "Acabou a frase.", 0.1)
    l.soma(c, "It is over.")
    assert l.frase_ate_aqui(s(6, "Outra", 0.1))[0]                       # ponto sem respirar: o reconhecimento põe ponto em todo pedaço
    l.soma(c, "It is over.")
    assert l.frase_ate_aqui(s(6, "Outra", 0.3)) == ("", "")
    l.fecha()
