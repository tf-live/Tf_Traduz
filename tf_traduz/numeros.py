"""Números e símbolos por extenso, antes de gerar a voz.

A voz lê bem palavras, mas tropeça em "R$ 250,00", "1.500", "12,5%" e "3º". Medido em 27/12/2026: leu
"R$ 250,00 e temos 1.500 lugares" como "2,5 mil e 5 mil e temos 1 e 5 mil lugares". Aqui o texto da tradução
vira o que uma pessoa falaria: "duzentos e cinquenta reais e temos mil e quinhentos lugares".

Vale para português (do Brasil), inglês e espanhol. Nos outros idiomas o texto segue como veio.
Regra geral: na dúvida, não mexe. Qualquer erro aqui devolve o texto original.
"""
from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Callable, Optional

log = logging.getLogger("tf_traduz.numeros")

try:  # biblioteca pequena, só de texto; sem ela o programa funciona e o texto segue como veio
    from num2words import num2words as _n2w
except Exception:  # noqa: BLE001
    _n2w = None

_LOC = {"pt": "pt_BR", "en": "en", "es": "es"}
_DIG = {
    "pt": ["zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove"],
    "en": ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"],
    "es": ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve"],
}
_VIRGULA = {"pt": "vírgula", "en": "point"}

# substantivos femininos comuns depois de número ("2 pessoas" -> "duas pessoas")
_FEM = {
    "pt": {"pessoa", "pessoas", "hora", "horas", "vez", "vezes", "semana", "semanas", "empresa", "empresas",
           "vaga", "vagas", "unidade", "unidades", "cidade", "cidades", "loja", "lojas", "venda", "vendas",
           "mulher", "mulheres", "criança", "crianças", "equipe", "equipes", "página", "páginas", "casa", "casas",
           "sala", "salas", "câmera", "câmeras", "tela", "telas", "palestra", "palestras", "pergunta", "perguntas",
           "resposta", "respostas", "região", "regiões", "ação", "ações", "opção", "opções", "edição", "edições",
           "sessão", "sessões", "reunião", "reuniões", "tonelada", "toneladas", "década", "décadas", "família",
           "famílias", "parte", "partes", "etapa", "etapas", "fase", "fases", "área", "áreas", "igreja", "igrejas",
           "escola", "escolas", "turma", "turmas", "aula", "aulas", "noite", "noites", "milha", "milhas",
           "ideia", "ideias", "nova", "novas", "pequena", "pequenas", "grande", "grandes", "outra", "outras",
           "marca", "marcas", "peça", "peças", "conta", "contas", "linha", "linhas", "língua", "línguas",
           "mesa", "mesas", "cadeira", "cadeiras", "música", "músicas", "foto", "fotos", "live", "lives"},
    "es": {"persona", "personas", "hora", "horas", "vez", "veces", "semana", "semanas", "empresa", "empresas",
           "ciudad", "ciudades", "tienda", "tiendas", "venta", "ventas", "mujer", "mujeres", "página", "páginas",
           "casa", "casas", "sala", "salas", "pregunta", "preguntas", "región", "regiones", "parte", "partes",
           "familia", "familias", "iglesia", "iglesias", "escuela", "escuelas", "noche", "noches"},
}


def suporta(lang: str) -> bool:
    return _n2w is not None and lang in _LOC


# ---------------------------------------------------------------------- números
def _feminino(s: str, lang: str) -> str:
    """'dois mil e duzentos' -> 'duas mil e duzentas'. Milhão e bilhão são masculinos: o que vem antes não muda."""
    if lang == "pt":
        corte = max((m.end() for m in re.finditer(r"\b(?:milh|bilh|trilh)(?:ão|ões)\b", s)), default=0)
        cab, resto = s[:corte], s[corte:]
        resto = re.sub(r"\bum\b", "uma", resto)
        resto = re.sub(r"\bdois\b", "duas", resto)
        resto = re.sub(r"(?<=\w)entos\b", "entas", resto)
        return cab + resto
    if lang == "es":
        corte = max((m.end() for m in re.finditer(r"\b(?:mill|bill)(?:ón|ones)\b", s)), default=0)
        cab, resto = s[:corte], s[corte:]
        resto = re.sub(r"uno\b", "una", resto)
        resto = re.sub(r"\bun\b", "una", resto)
        resto = re.sub(r"ientos\b", "ientas", resto)
        return cab + resto
    return s


@lru_cache(maxsize=8192)
def cardinal(n: int, lang: str, fem: bool = False) -> str:
    s = _n2w(n, lang=_LOC[lang]).replace(",", " ").replace("-", " ")
    s = re.sub(r"\s+", " ", s).strip()
    if lang == "es":   # a biblioteca escreve "veintiuno mil"; o certo é "veintiún mil"
        s = re.sub(r"\bveintiuno (?=mil\b|mill|bill)", "veintiún ", s)
        s = re.sub(r"\buno (?=mil\b|mill|bill)", "un ", s)
    return _feminino(s, lang) if fem else s


_ORD_ES = ["", "primero", "segundo", "tercero", "cuarto", "quinto", "sexto", "séptimo", "octavo", "noveno", "décimo"]


def ordinal(n: int, lang: str, fem: bool = False) -> str:
    if lang == "es":
        if not 1 <= n <= 10:
            return cardinal(n, lang, fem)
        s = _ORD_ES[n]
        return s[:-1] + "a" if fem else s
    s = _n2w(n, lang=_LOC[lang], to="ordinal").replace(",", " ").replace("-", " ")
    s = re.sub(r"\s+", " ", s).strip()
    if lang == "pt" and fem:
        s = " ".join(w[:-1] + "a" if w.endswith("o") else w for w in s.split())
    return s


def digitos(s: str, lang: str) -> str:
    return " ".join(_DIG[lang][int(c)] for c in s if c.isdigit())


def numero(inteiro: str, frac: Optional[str], lang: str, fem: bool = False, sep: str = ",") -> str:
    """inteiro e frac são só dígitos (sem separador de milhar)."""
    if (len(inteiro) > 1 and inteiro[0] == "0") or len(inteiro) > 15:
        s = digitos(inteiro, lang)
    else:
        s = cardinal(int(inteiro), lang, fem and not frac)
    if frac:
        palavra = _VIRGULA.get(lang) or ("coma" if sep == "," else "punto")
        if lang == "en" or len(frac) > 2 or frac[0] == "0":
            f = digitos(frac, lang)
        else:
            f = cardinal(int(frac), lang)
        s = f"{s} {palavra} {f}"
    return s


def _ano_en(n: int) -> str:
    return re.sub(r"\s+", " ", _n2w(n, lang="en", to="year").replace("-", " ").replace(",", " ")).strip()


# ---------------------------------------------------------------------- peças comuns
_MESES = {
    "pt": ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
           "novembro", "dezembro"],
    "es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
           "noviembre", "diciembre"],
    "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"],
}
_MOEDA = {
    "pt": {"R$": ("real", "reais"), "US$": ("dólar", "dólares"), "U$": ("dólar", "dólares"), "U$S": ("dólar", "dólares"),
           "$": ("dólar", "dólares"), "€": ("euro", "euros"), "£": ("libra", "libras")},
    "en": {"$": ("dollar", "dollars"), "US$": ("dollar", "dollars"), "R$": ("real", "reais"), "€": ("euro", "euros"),
           "£": ("pound", "pounds")},
    "es": {"$": ("dólar", "dólares"), "US$": ("dólar", "dólares"), "R$": ("real", "reales"), "€": ("euro", "euros"),
           "£": ("libra", "libras")},
}
_CENT = {"pt": ("centavo", "centavos"), "en": ("cent", "cents"), "es": ("centavo", "centavos")}
_E = {"pt": "e", "en": "and", "es": "con"}
_UNID = {
    "pt": {"km/h": "quilômetros por hora", "km": "quilômetros", "kg": "quilos", "cm": "centímetros", "mm": "milímetros",
           "m²": "metros quadrados", "gb": "gigabytes", "mb": "megabytes", "tb": "terabytes", "min": "minutos"},
    "en": {"km/h": "kilometers per hour", "mph": "miles per hour", "km": "kilometers", "kg": "kilograms",
           "cm": "centimeters", "mm": "millimeters", "gb": "gigabytes", "mb": "megabytes", "tb": "terabytes"},
    "es": {"km/h": "kilómetros por hora", "km": "kilómetros", "kg": "kilos", "cm": "centímetros", "mm": "milímetros",
           "m²": "metros cuadrados", "gb": "gigabytes", "mb": "megabytes", "tb": "terabytes", "min": "minutos"},
}
_FRAC = {
    "pt": {"1/2": "meio", "1/3": "um terço", "2/3": "dois terços", "1/4": "um quarto", "3/4": "três quartos"},
    "en": {"1/2": "one half", "1/3": "one third", "2/3": "two thirds", "1/4": "one quarter", "3/4": "three quarters"},
    "es": {"1/2": "medio", "1/3": "un tercio", "2/3": "dos tercios", "1/4": "un cuarto", "3/4": "tres cuartos"},
}


def _limpa_int(s: str) -> str:
    return re.sub(r"[.,\s]", "", s)


def _telefone(m: re.Match, lang: str) -> str:
    s = m.group(0)
    n = sum(c.isdigit() for c in s)
    grupos = re.findall(r"\d+", s)
    if n >= 9 and len(grupos) == 1:
        return digitos(s, lang)
    if n >= 8 and len(grupos) >= 2 and ("-" in s or "(" in s or grupos[0].startswith("0")):
        partes = [digitos(g, lang) for g in grupos]
        if lang == "pt" and len(grupos[0]) == 2 and grupos[0][0] != "0":
            partes[0] = cardinal(int(grupos[0]), lang)           # DDD: "onze", não "um um"
        return ", ".join(partes)
    return s


def _fem_adiante(resto: str, lang: str) -> bool:
    """O substantivo depois do número é feminino? (olha a próxima palavra, pulando 'mil')"""
    m = re.match(r"\s+(?:mil\s+)?([a-zà-ÿ]+)", resto, re.I)
    if not m:
        return False
    w = m.group(1).lower()
    if w in _FEM.get(lang, ()):
        return True
    fins = {"pt": ("ção", "ções", "são", "sões", "dade", "dades", "agem", "agens"),
            "es": ("ción", "ciones", "sión", "siones", "dad", "dades")}.get(lang, ())
    return len(w) > 5 and w.endswith(fins)


# ---------------------------------------------------------------------- português (do Brasil) e espanhol
def _latino(texto: str, lang: str) -> str:
    """Português e espanhol: ponto separa milhar, vírgula separa decimal (o espanhol aceita os dois jeitos)."""
    pt = lang == "pt"
    INT = r"\d{1,3}(?:\.\d{3})+|\d+" if pt else r"\d{1,3}(?:[.,]\d{3})+(?![\d])|\d+"
    DEC = r",(?P<frac>\d+)" if pt else r"(?P<sep>[.,])(?P<frac>\d{1,2})(?!\d)"
    MAG = (r"mil|milhão|milhões|bilhão|bilhões|trilhão|trilhões" if pt else
           r"mil|millón|millones|billón|billones")
    CENT = "," if pt else "[.,]"
    por_cento = "por cento" if pt else "por ciento"
    hora, horas = "hora", "horas"

    def num(m: re.Match, fem: bool = False) -> str:
        d = m.groupdict()
        return numero(_limpa_int(m.group("int")), d.get("frac"), lang, fem, d.get("sep") or ",")

    def moeda(m: re.Match) -> str:
        sing, plur = _MOEDA[lang].get(m.group("moeda").upper(), ("", ""))
        if not plur:
            return m.group(0)
        d = m.groupdict()
        inteiro, cent, mag = _limpa_int(m.group("int")), d.get("cent"), d.get("mag")
        if mag:
            de = "" if mag.lower() == "mil" else " de"
            return f"{numero(inteiro, cent, lang, False, ',')} {mag}{de} {plur}"
        n = int(inteiro)
        partes = []
        if n:
            de = " de" if n >= 1_000_000 and n % 1_000_000 == 0 else ""
            partes.append(f"{cardinal(n, lang)}{de} {sing if n == 1 else plur}".replace("uno ", "un ") if lang == "es"
                          else f"{cardinal(n, lang)}{de} {sing if n == 1 else plur}")
        c = int((cent or "0").ljust(2, "0"))
        if c:
            partes.append(f"{cardinal(c, lang)} {_CENT[lang][0] if c == 1 else _CENT[lang][1]}")
        return f" {_E[lang]} ".join(partes) if partes else f"{_DIG[lang][0]} {plur}"

    def tempo(m: re.Match) -> str:
        h, mm = int(m.group("h")), m.groupdict().get("m")
        hs = cardinal(h, lang, fem=True)
        if not mm or int(mm) == 0:
            return f"{hs} {hora if h == 1 else horas}"
        relogio = ":" in m.group(0) or re.search(r"\b(?:às|as|das|à|a|las|la)\s$", m.string[:m.start()], re.I)
        if h > 23 or not relogio:        # duração ("2h30 de palestra"), não hora do relógio ("às 19h30")
            return (f"{hs} {hora if h == 1 else horas} {'e' if pt else 'y'} {cardinal(int(mm), lang)} "
                    f"{'minutos' if int(mm) != 1 else 'minuto'}")
        return f"{hs} {'e' if pt else 'y'} {cardinal(int(mm), lang)}"

    def data(m: re.Match) -> str:
        d, mes, a = int(m.group("d")), int(m.group("mes")), m.groupdict().get("a")
        dia = ("primeiro" if pt else "primero") if d == 1 else cardinal(d, lang)
        s = f"{dia} de {_MESES[lang][mes - 1]}"
        if a:
            ano = int(a) if len(a) == 4 else (2000 + int(a) if int(a) < 50 else 1900 + int(a))
            s += f" de {cardinal(ano, lang)}"
        return s

    def unidade(m: re.Match) -> str:
        nome = _UNID[lang][m.group("un").lower()]
        s = num(m)
        if _limpa_int(m.group("int")) == "1" and not m.groupdict().get("frac"):
            nome = re.sub(r"s\b", "", nome, count=1)
            s = "um" if pt else "un"
        return f"{s} {nome}"

    def generico(m: re.Match) -> str:
        fem = _fem_adiante(m.string[m.end():], lang)
        s = num(m, fem)
        if lang == "es" and not m.groupdict().get("frac") and re.match(r"\s+[a-zà-ÿ]", m.string[m.end():], re.I) \
                and not fem:
            s = re.sub(r"veintiuno$", "veintiún", s)
            s = re.sub(r"\buno$", "un", s)
        if re.match(r"[a-zà-ÿ]", m.string[m.end():], re.I):      # "5G" -> "cinco G"
            s += " "
        return s

    ate = " a "
    texto = re.sub(r"(?<![\d-])(?P<a>\d{4})-(?P<mes>0[1-9]|1[0-2])-(?P<d>0[1-9]|[12]\d|3[01])(?![\d-])", data, texto)
    texto = re.sub(r"(?<![\w,.-])(\d{1,4}(?:,\d{1,2})?)\s?[-–]\s?(\d{1,4}(?:,\d{1,2})?)(?=\s?%|\s|[.,;:!?)]|$)(?![-–]\d)",
                   lambda m: f"{m.group(1)}{ate}{m.group(2)}", texto)
    texto = re.sub(r"(?<![\w])\+(?=\d)", "mais " if pt else "más ", texto)
    texto = re.sub(r"\bn[º°]\.?\s?(?=\d)", "número ", texto, flags=re.I)
    if pt:
        texto = re.sub(r"(?<![\w,.])(\d{1,2})\.(\d{1,2})(?![.,]?\d|\w)",
                       lambda m: f"{cardinal(int(m.group(1)), lang)} ponto {digitos(m.group(2), lang)}", texto)
    simb = r"R\$|US\$|U\$S?|\$|€|£"
    passos: list[tuple[str, Callable[[re.Match], str]]] = [
        (rf"(?<![\w$])(?P<moeda>{simb})\s?(?P<int>{INT})(?:{CENT}(?P<cent>\d{{1,2}}))?(?!\d)(?:\s(?P<mag>{MAG})\b)?", moeda),
        (rf"(?<![\w,.])(?P<int>{INT})(?:{CENT}(?P<cent>\d{{1,2}}))?\s?(?P<moeda>€|£)", moeda),
        (rf"(?<![\w,.])(?P<menos>-)?(?P<int>{INT})(?:{DEC})?\s?[°º]\s?C\b",
         lambda m: f"{'menos ' if m.group('menos') else ''}{num(m)} {'graus' if pt else 'grados'}"),
        (rf"(?<![\w,.])(?P<int>{INT})(?:{DEC})?\s?%", lambda m: f"{num(m)} {por_cento}"),
        (r"(?<![\w,.:])(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?::[0-5]\d)?(?![\d:])(?:\s?h(?:s|oras)?\b)?", tempo),
        (r"(?<![\w,.:])(?P<h>\d{1,3})\s?h(?:\s?(?P<m>[0-5]\d)(?:\s?min)?)?(?![\wº])", tempo),
        (r"(?<![\d/])(?P<d>0?[1-9]|[12]\d|3[01])/(?P<mes>0?[1-9]|1[0-2])/(?P<a>\d{4}|\d{2})(?![\d/])", data),
        (r"(?<![\d/])(?P<d>0[1-9]|[12]\d|3[01])/(?P<mes>0[1-9]|1[0-2])(?![\d/])", data),
        (r"(?<![\d/,.])[1-3]/[2-4](?![\d/])", lambda m: _FRAC[lang].get(m.group(0), m.group(0))),
        (r"(?<![\w,.])(?P<n>\d{1,3})\.?(?P<g>[ºª])(?!\w)",
         lambda m: ordinal(int(m.group("n")), lang, m.group("g") == "ª")),
        (r"(?<![\w,.])\(?\d{2,5}\)?(?:[\s-]\d{2,5}){1,4}(?![\w]|[.,]\d)|(?<![\w,.])\d{9,}(?![\w]|[.,]\d)",
         lambda m: _telefone(m, lang)),
        (rf"(?<![\w,.])(?P<int>{INT})(?:{DEC})?\s?(?P<un>km/h|km|kg|cm|mm|m²|gb|mb|tb|min)(?![\w²/])", unidade),
        (rf"(?<![\w,.])(?P<int>{INT})(?:{DEC})?(?!\d|[.,]\d)", generico),
    ]
    if lang == "es":
        def ord_es(m: re.Match) -> str:
            s_ = ordinal(int(m.group("n")), lang)
            return {"primero": "primer", "tercero": "tercer"}.get(s_, s_) if m.group("suf").lower() == "er" else s_
        passos.insert(9, (r"(?<![\w,.])(?P<n>\d{1,2})\.?(?P<suf>er|ro|do|to|vo|no|mo)\b", ord_es))
    for padrao, fn in passos:
        texto = re.sub(padrao, fn, texto, flags=re.I)
    texto = re.sub(r"\s&\s", " e " if pt else " y ", texto)
    return texto


# ---------------------------------------------------------------------- inglês
def _ingles(texto: str) -> str:
    lang = "en"
    INT = r"\d{1,3}(?:,\d{3})+|\d+"
    DEC = r"\.(?P<frac>\d+)"
    mes_re = (r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|"
              r"Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?")

    def num(m: re.Match) -> str:
        return numero(_limpa_int(m.group("int")), m.groupdict().get("frac"), lang)

    def moeda(m: re.Match) -> str:
        sing, plur = _MOEDA[lang].get(m.group("moeda").upper(), ("", ""))
        if not plur:
            return m.group(0)
        d = m.groupdict()
        inteiro, cent, mag = _limpa_int(m.group("int")), d.get("cent"), d.get("mag")
        if mag:
            mag = {"k": "thousand", "m": "million", "b": "billion"}.get(mag.lower(), mag.lower())
            return f"{numero(inteiro, cent, lang)} {mag} {plur}"
        n = int(inteiro)
        partes = []
        if n:
            partes.append(f"{cardinal(n, lang)} {sing if n == 1 else plur}")
        c = int((cent or "0").ljust(2, "0"))
        if c:
            partes.append(f"{cardinal(c, lang)} {_CENT[lang][0] if c == 1 else _CENT[lang][1]}")
        return " and ".join(partes) if partes else f"zero {plur}"

    def tempo(m: re.Match) -> str:
        h, mm, ap = int(m.group("h")), m.groupdict().get("m"), m.groupdict().get("ap")
        s = cardinal(h, lang)
        if mm and int(mm):
            s += (" oh " if int(mm) < 10 else " ") + cardinal(int(mm), lang)
        elif not ap:
            s += " o'clock"
        return s + (f" {ap.upper()}M" if ap else "")

    def mes_dia(m: re.Match) -> str:
        nomes = _MESES["en"]
        mes = next(n for n in nomes if n.lower().startswith(m.group("mes")[:3].lower()))
        s = f"{mes} {ordinal(int(m.group('d')), lang)}"
        if m.groupdict().get("a"):
            s += f", {_ano_en(int(m.group('a')))}"
        return s

    def data(m: re.Match) -> str:
        a, b, ano = int(m.group("a")), int(m.group("b")), int(m.group("y"))
        mes, dia = (a, b) if a <= 12 else (b, a)
        if not (1 <= mes <= 12 and 1 <= dia <= 31):
            return m.group(0)
        return f"{_MESES['en'][mes - 1]} {ordinal(dia, lang)}, {_ano_en(ano)}"

    def unidade(m: re.Match) -> str:
        nome = _UNID[lang][m.group("un").lower()]
        if _limpa_int(m.group("int")) == "1" and not m.groupdict().get("frac"):
            nome = re.sub(r"s\b", "", nome, count=1)
        return f"{num(m)} {nome}"

    def generico(m: re.Match) -> str:
        bruto = m.group("int")
        if re.match(r"[a-z]", m.string[m.end():], re.I):          # "5G", "4K", "1990s": a voz lê melhor como está
            return m.group(0)
        if not m.groupdict().get("frac") and re.fullmatch(r"\d{4}", bruto) and 1100 <= int(bruto) <= 2099:
            antes = m.string[:m.start()].rstrip().lower()
            depois = m.string[m.end():]
            if re.search(rf"(?:\b(?:in|of|since|by|from|until|till|to|year|during|and|through|before|after|{mes_re.lower()})|,)$",
                         antes) or re.match(r"\s*(?:[.,;:!?)]|$)", depois):
                return _ano_en(int(bruto))
        return num(m)

    texto = re.sub(r"(?<![\d-])(?P<y>\d{4})-(?P<a>0[1-9]|1[0-2])-(?P<b>0[1-9]|[12]\d|3[01])(?![\d-])", data, texto)
    texto = re.sub(r"(?<![\w,.-])(\d{1,4}(?:\.\d{1,2})?)\s?[-–]\s?(\d{1,4}(?:\.\d{1,2})?)(?=\s?%|\s|[.,;:!?)]|$)(?![-–]\d)",
                   lambda m: f"{m.group(1)} to {m.group(2)}", texto)
    texto = re.sub(r"(?<![\w])\+(?=\d)", "plus ", texto)
    texto = re.sub(r"(?<![\w])#(?=\d)", "number ", texto)
    simb = r"US\$|R\$|\$|€|£"
    passos: list[tuple[str, Callable[[re.Match], str]]] = [
        (rf"(?<![\w$])(?P<moeda>{simb})\s?(?P<int>{INT})(?:\.(?P<cent>\d{{1,2}}))?(?!\d)"
         r"(?:\s?(?P<mag>thousand|million|billion|trillion|[kmb])\b)?", moeda),
        (rf"(?<![\w.,])(?P<int>{INT})(?:{DEC})?\s?%", lambda m: f"{num(m)} percent"),
        (r"(?<![\w.,:])(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?![\d:])(?:\s?(?P<ap>[ap])\.?m\b)?", tempo),
        (r"(?<![\w.,:])(?P<h>1[0-2]|0?[1-9])\s?(?P<ap>[ap])\.?m\b", tempo),
        (rf"\b(?P<mes>{mes_re})\.?\s(?P<d>[0-3]?\d)(?:st|nd|rd|th)?(?:,?\s(?P<a>\d{{4}}))?(?![\d:,.]\d)", mes_dia),
        (r"(?<![\d/])(?P<a>\d{1,2})/(?P<b>\d{1,2})/(?P<y>\d{4})(?![\d/])", data),
        (r"(?<![\d/,.])[1-3]/[2-4](?![\d/])", lambda m: _FRAC[lang].get(m.group(0), m.group(0))),
        (r"(?<![\w.,])(?P<n>\d{1,4})(?:st|nd|rd|th)\b", lambda m: ordinal(int(m.group("n")), lang)),
        (r"(?<![\w,.])\(?\d{2,5}\)?(?:[\s-]\d{2,5}){1,4}(?![\w]|[.,]\d)|(?<![\w,.])\d{9,}(?![\w]|[.,]\d)",
         lambda m: _telefone(m, lang)),
        (rf"(?<![\w.,])(?P<int>{INT})(?:{DEC})?\s?(?P<un>km/h|mph|km|kg|cm|mm|gb|mb|tb)(?![\w/])", unidade),
        (rf"(?<![\w.,])(?P<int>{INT})(?:{DEC})?(?!\d|[.,]\d)", generico),
    ]
    for padrao, fn in passos:
        texto = re.sub(padrao, fn, texto, flags=re.I)
    return re.sub(r"\s&\s", " and ", texto)


# ---------------------------------------------------------------------- entrada única
def falavel(texto: str, lang: str) -> str:
    """Devolve o texto pronto para a voz: números, dinheiro, porcentagem, horas e datas por extenso."""
    if not texto or not suporta(lang) or not re.search(r"\d|&", texto):
        return texto
    try:
        out = _ingles(texto) if lang == "en" else _latino(texto, lang)
        return re.sub(r"[ \t]{2,}", " ", out).strip()
    except Exception:  # noqa: BLE001
        log.exception("não consegui escrever os números por extenso: %r", texto)
        return texto
