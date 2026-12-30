"""Emenda as duas pontas de uma fala que foi cortada sem pausa.

Quem fala vários segundos sem respirar é cortado à força, e o corte às vezes cai no meio de uma palavra. O reconhecimento não deixa
palavra pela metade: completa com outra. "Passou de 50 mil ace|ssos ao mesmo tempo" virou "passou de 50 mil a 100", e o resto virou
"acesse-os ao mesmo tempo". Para isso não chegar à tradução:

1. o trecho cortado é ouvido também com o pedacinho que vem depois do corte. O que muda no fim é a palavra partida: ela sai daqui
   (`tira_a_partida`);
2. o trecho seguinte é ouvido desde um pouco antes do corte, para pegar essa palavra inteira, e o que já tinha sido dito sai do
   começo dele (`tira_o_repetido`)."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Optional

from .numeros import cardinal, suporta

SEM_ESPACO = ("zh", "ja")             # idiomas escritos sem espaço entre as palavras: aqui cada letra conta como uma


_GENERO = {"uma": "um", "duas": "dois", "una": "uno", "un": "uno"}


def _norma(p: str) -> str:
    p = unicodedata.normalize("NFKC", p).lower()
    return re.sub(r"[^\w%]", "", p)


def _ditas(p: str, lang: str) -> list[str]:
    """Como a palavra é falada, para comparar: "8" e "oito" são a mesma coisa, e "3.000" são duas palavras."""
    n = _norma(p)
    if n.isdigit() and len(n) < 10 and suporta(lang):
        try:
            return [_GENERO.get(q, q) for q in re.findall(r"\w+", cardinal(int(n), lang).lower())]
        except Exception:  # noqa: BLE001
            return [n]
    n = _GENERO.get(n, n)
    return [re.sub(r"entas$", "entos", n)] if n else []


def palavras(texto: str, lang: str) -> list[tuple[str, int, int]]:
    """[(a palavra como é falada, sem pontuação; onde começa; onde termina, com a pontuação que vem depois)]. Um número escrito
    com algarismos vira várias palavras no mesmo lugar do texto."""
    padrao = r"[A-Za-z0-9À-ÿ%.,]*[A-Za-z0-9À-ÿ%]|\w" if lang in SEM_ESPACO else r"[^\s\-–—]+"
    achou = [(m.start(), m.end()) for m in re.finditer(padrao, texto) if _norma(m.group())]
    fins = [b for _, b in achou]
    for k, (_, b) in enumerate(achou):           # a pontuação solta fica com a palavra de antes
        prox = achou[k + 1][0] if k + 1 < len(achou) else len(texto)
        fins[k] = b + len(texto[b:prox].rstrip())
    return [(q, a, f) for (a, b), f in zip(achou, fins) for q in _ditas(texto[a:b], lang)]


def _iguais(a: list[str], b: list[str]) -> tuple[int, int, int]:
    """Até onde os dois textos andam juntos: (fim em a, fim em b, quantas palavras iguais)."""
    fa = fb = n = 0
    for i, j, k in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        if not k:
            break
        # uma palavrinha igual lá na frente ("a", "de") é coincidência, a não ser que a troca seja de uma por uma (três e 3)
        if k == 1 and i - fa != j - fb:
            continue
        fa, fb, n = i + k, j + k, n + k
    return fa, fb, n


def _pontuacao(texto: str, p: tuple[str, int, int]) -> str:
    """O que vem colado depois da palavra: vírgula, ponto, reticências."""
    return re.search(r"[^\w%]*$", texto[p[1]:p[2]]).group()


def tira_a_partida(ate_o_corte: str, com_sobra: str, lang: str) -> tuple[str, str, str]:
    """Os dois textos do mesmo trecho: até o corte, e com o pedacinho seguinte. Devolve (o texto sem a palavra partida, o que foi
    tirado, as palavras que vêm em seguida). A pontuação do fim é a do texto mais comprido: cortada ali, toda frase parece ter
    acabado. Se os textos forem diferentes demais para comparar, não mexe: (o texto, "", "")."""
    pa, pb = palavras(ate_o_corte, lang), palavras(com_sobra, lang)
    a, b = [p[0] for p in pa], [p[0] for p in pb]
    fa, fb, n = _iguais(a, b)
    if not n or n < 0.5 * len(a) or len(a) - fa > (6 if lang in SEM_ESPACO else 4) or fb >= len(pb):
        return ate_o_corte, "", ""        # diferentes demais, ou o mais comprido acabou antes: não há por que duvidar deste
    if fa < len(pa) and pa[fa][1] == pa[fa - 1][1]:      # a dúvida começou no meio de um número: ele sai inteiro, e volta inteiro
        while fa and pa[fa - 1][1] == pa[fa][1]:
            fa, fb = fa - 1, fb - 1
        if not fa or fb < 1:
            return ate_o_corte, "", ""
    fim = pa[fa - 1][2] - len(_pontuacao(ate_o_corte, pa[fa - 1]))
    partida = ate_o_corte[pa[fa][1]:].strip() if fa < len(pa) else ""
    return ate_o_corte[:fim] + _pontuacao(com_sobra, pb[fb - 1]), partida, com_sobra[pb[fb][1]:].strip()


def tira_o_repetido(novo: str, dito: str, segue: str, lang: str, recuo_s: float) -> Optional[str]:
    """novo = o trecho ouvido desde recuo_s antes do corte; dito = o texto do trecho anterior; segue = as palavras que se sabe virem
    depois dele. Devolve só o que ainda não foi dito, ou None se não achar onde uma ponta encontra a outra."""
    pn, pd, ps = palavras(novo, lang), palavras(dito, lang), palavras(segue, lang)
    n, d, s = [p[0] for p in pn], [p[0] for p in pd], [p[0] for p in ps]
    if not n:
        return None
    alcance = int(recuo_s * (7 if lang in SEM_ESPACO else 4)) + 2           # quantas palavras cabem no recuo
    resto = lambda k: novo[pn[k][1]:].strip() if k < len(pn) else ""        # noqa: E731
    for k in range(min(len(d), alcance), 0, -1):                            # a maior ponta em comum; antes dela, uma palavra partida
        for j in range(0, 3):
            if n[j:j + k] == d[-k:] and (k > 1 or len(d[-1]) > 1 or not s or n[j + 1:j + 2] == s[:1]):
                return resto(j + k)
    for j in range(min(len(n), alcance + 1)):                               # ou a primeira palavra que se sabe que vem agora
        if s and (n[j] == s[0] or (len(s[0]) > 4 and SequenceMatcher(None, n[j], s[0]).ratio() >= 0.8)):
            return resto(j)
    return None


def firme_ate(inteira: str, curta: str, lang: str) -> int:
    """Duas traduções da mesma frase: com tudo o que foi ouvido e sem as últimas palavras. Devolve até que letra de `inteira` as
    duas dizem o mesmo: essa parte não depende do que ainda vem."""
    pa, pb = palavras(inteira, lang), palavras(curta, lang)
    n = 0
    while n < len(pa) and n < len(pb) and pa[n][0] == pb[n][0]:
        n += 1
    while n and n < len(pa) and pa[n][1] == pa[n - 1][1]:      # não parte um número escrito com algarismos
        n -= 1
    return pa[n - 1][2] if n else 0


def confere_a_frase(junto: str, soma: str, partida: str, lang: str) -> str:
    """A frase ouvida de novo inteira (`junto`) contra a soma dos pedaços dela (`soma`). Devolve a frase que vale, ou "" quando
    a escuta inteira não serve: veio vazia, ou curta ou comprida demais para ser a mesma fala. `partida` é a palavra que o corte
    partiu no fim do último pedaço: se a escuta inteira termina por ela, sai daqui também, e volta inteira com o próximo."""
    pj, ps = palavras(junto, lang), palavras(soma, lang)
    if not pj or not ps or not 0.6 * len(ps) <= len(pj) <= 1.5 * len(ps) + 2:
        return ""
    pp = [p[0] for p in palavras(partida, lang)]
    n = len(pp)
    if n and len(pj) > n + 2 and [p[0] for p in pj[-n:]] == pp and pj[-n][1] != pj[-n - 1][1]:
        antes = pj[-n - 1]
        junto = junto[:antes[2] - len(_pontuacao(junto, antes))]     # sem ponto: cortada ali, toda frase parece ter acabado
    return junto.strip()


def acaba_antes(junto: str, anterior: str, lang: str) -> bool:
    """`junto` é a escuta de uma frase que já estava escrita (`anterior`) mais o trecho que veio depois dela. True se, ouvindo
    junto, a frase anterior acaba mesmo onde acabava (há ponto final ali), ou se não dá para saber. False: é uma frase só."""
    pa, pj = palavras(anterior, lang), palavras(junto, lang)
    a = [p[0] for p in pa]
    fa, fb, n = _iguais(a, [p[0] for p in pj])
    if not n or n < 0.5 * len(a) or len(a) - fa > 3:
        return True                       # diferentes demais para achar onde uma termina dentro da outra
    j = fb + len(a) - fa                  # onde a frase anterior termina, dentro da escuta inteira
    if j < 1 or j >= len(pj):
        return True                       # a escuta inteira não foi além dela
    fim = _pontuacao(junto, pj[j - 1])
    return re.search(r"[.!?。！？]", fim) is not None and re.search(r"\.\.+|…", fim) is None
