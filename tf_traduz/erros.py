"""Erros inesperados: um aviso por vez, com texto que ajuda a achar a causa numa foto da tela."""
from __future__ import annotations

import logging
import threading
import traceback
from pathlib import Path

log = logging.getLogger("tf_traduz")


def texto_erro(e: BaseException) -> str:
    """O texto do erro; se ele vier vazio (acontece), pelo menos o tipo."""
    return str(e).strip() or type(e).__name__


def onde(tb) -> str:
    fr = traceback.extract_tb(tb) if tb is not None else []
    return f"{Path(fr[-1].filename).name}, linha {fr[-1].lineno}" if fr else "lugar desconhecido"


class Avisador:
    """Trata os erros que escaparam de todo o resto.

    Um erro que se repete várias vezes por segundo não pode abrir uma janela em cima da outra (foi o que travou a
    tela na 0.1.4): cada erro avisa uma vez só, uma janela por vez, e as repetições só contam no registro."""

    def __init__(self, mostra):
        self.mostra = mostra                 # função(resumo, detalhe): abre a janela e só volta quando ela fecha
        self.vistos: dict[tuple, int] = {}
        self._aberto = False

    def __call__(self, tp, val, tb) -> None:
        local = onde(tb)
        chave = (tp.__name__, local)
        n = self.vistos[chave] = self.vistos.get(chave, 0) + 1
        detalhe = "".join(traceback.format_exception(tp, val, tb))
        if n <= 2:
            log.error("erro não tratado:\n%s", detalhe)
        elif n in (10, 100, 1000) or n % 10000 == 0:
            log.error("o mesmo erro (%s em %s) já se repetiu %d vezes", tp.__name__, local, n)
        if n > 1 or self._aberto or threading.current_thread() is not threading.main_thread():
            return
        self._aberto = True
        try:
            texto = str(val).strip()
            self.mostra(f"{tp.__name__}{': ' + texto if texto else ''} ({local})", detalhe)
        except Exception:  # noqa: BLE001
            log.exception("não consegui mostrar o erro")
        finally:
            self._aberto = False


def erro_em_segundo_plano(args) -> None:
    """Para threading.excepthook: o erro de uma tarefa de fundo vai para o registro."""
    if args.exc_type is not SystemExit:
        log.error("erro na tarefa de fundo %s:\n%s", getattr(args.thread, "name", "?"),
                  "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
