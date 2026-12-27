"""Números por extenso antes da voz."""
import pytest

from tf_traduz.numeros import falavel

CASOS = [
    ("pt", "O ingresso custa R$ 250,00 e temos 1.500 lugares.", "O ingresso custa duzentos e cinquenta reais e temos mil e quinhentos lugares."),
    ("pt", "Crescemos 12,5% no 3º trimestre.", "Crescemos doze vírgula cinco por cento no terceiro trimestre."),
    ("pt", "Começa às 19h30 do dia 15 de março de 2027.", "Começa às dezenove e trinta do dia quinze de março de dois mil e vinte e sete."),
    ("pt", "Foram 2h30 de palestra.", "Foram duas horas e trinta minutos de palestra."),
    ("pt", "Vieram 1.200 pessoas em 2 dias.", "Vieram mil e duzentas pessoas em dois dias."),
    ("pt", "R$ 2,5 milhões e R$ 0,99.", "dois vírgula cinco milhões de reais e noventa e nove centavos."),
    ("pt", "No dia 05/03/2027.", "No dia cinco de março de dois mil e vinte e sete."),
    ("pt", "A versão 2.0.", "A versão dois ponto zero."),
    ("pt", "Ligue para (11) 98765-4321.", "Ligue para onze, nove oito sete seis cinco, quatro três dois um."),
    ("pt", "Sem números, sala B12.", "Sem números, sala B12."),
    ("en", "We grew 12.5% in the 3rd quarter and $1,500 in sales.", "We grew twelve point five percent in the third quarter and one thousand five hundred dollars in sales."),
    ("en", "At 7:30 PM on March 15, 2027.", "At seven thirty PM on March fifteenth, twenty twenty seven."),
    ("en", "We have 2000 people and 5G.", "We have two thousand people and 5G."),
    ("es", "Son 21.000 euros y 21 personas.", "Son veintiún mil euros y veintiuna personas."),
    ("fr", "Il y a 1500 places.", "Il y a 1500 places."),
    ("zh", "我们有1500个座位。", "我们有1500个座位。"),
]


@pytest.mark.parametrize("lang,entra,sai", CASOS)
def test_por_extenso(lang, entra, sai):
    assert falavel(entra, lang) == sai


def test_sem_a_biblioteca_o_texto_segue_como_veio(monkeypatch):
    from tf_traduz import numeros
    monkeypatch.setattr(numeros, "_n2w", None)
    assert falavel("R$ 250,00", "pt") == "R$ 250,00"
