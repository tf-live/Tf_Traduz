"""Entrada do programa. Sem argumentos abre a tela; com argumentos roda conferências sem tela."""
from __future__ import annotations

import argparse
import sys


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):      # acentos e símbolos no console do Windows
        try:
            if stream is not None:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    p = argparse.ArgumentParser(prog="tf-traduz", description="TF Traduz — dublagem ao vivo, offline")
    p.add_argument("--version", action="store_true", help="mostra a versão")
    p.add_argument("--dispositivos", action="store_true", help="lista os dispositivos de áudio")
    p.add_argument("--baixar", action="store_true", help="baixa os modelos que faltam e sai")
    p.add_argument("--tudo", action="store_true", help="com --baixar: baixa tudo o que vai no instalador completo")
    p.add_argument("--robo", default="", help="abre a tela, clica nos botões sozinho e grava o resultado nesta pasta")
    p.add_argument("--robo-completo", action="store_true", help="com --robo: falha se faltar baixar alguma coisa")
    p.add_argument("--selftest", action="store_true", help="confere a instalação inteira, sem tela")
    p.add_argument("--e2e", action="store_true", help="teste completo com uma conversa de teste em vários idiomas")
    p.add_argument("--conversa", action="store_true", help="conversa sem pausa, com vários idiomas ao mesmo tempo, no ritmo do relógio")
    p.add_argument("--ritmo", type=float, default=1.0, help="com --conversa: 1 = tempo real; 0.1 = câmera lenta, 10 vezes mais devagar; 0 = escolhe pela máquina")
    p.add_argument("--arquivo", help="passa um áudio pelo programa e grava um WAV por idioma")
    p.add_argument("--idiomas", default="pt,en", help="idiomas dos canais, separados por vírgula")
    p.add_argument("--falados", default="", help="idiomas extras que podem ser falados")
    p.add_argument("--saida", default="tf-traduz-saida", help="pasta dos resultados")
    p.add_argument("--tradutor", default="auto", choices=["auto", "cpu", "vulkan", "falso"])
    p.add_argument("--tempo-real", action="store_true", help="roda no ritmo do relógio (mostra o atraso real)")
    p.add_argument("--modelos", default="", help="pasta dos modelos (padrão: pasta de dados do programa)")
    p.add_argument("--tela-teste", default="", help="abre a tela, grava uma foto dela neste arquivo e fecha")
    p.add_argument("--cabos", action="store_true", help="prova com cabos virtuais (dispositivos de verdade)")
    p.add_argument("--cabo-a", default="", help="cabo do Original: nome, ou 'nome para tocar|nome para gravar'")
    p.add_argument("--cabo-b", default="", help="cabo do Português (opcional; com B e C a prova usa os três)")
    p.add_argument("--cabo-c", default="", help="cabo do Inglês (opcional)")
    p.add_argument("--gravar-cabo", default="", help=argparse.SUPPRESS)      # usado pelas provas: grava em outro processo
    p.add_argument("--cabos-modo", default="logica", choices=["logica", "real"])
    a = p.parse_args(argv)

    if a.version:
        from . import __version__
        print(__version__)
        return 0
    if a.gravar_cabo:
        from .cabos import gravar_cabo
        return gravar_cabo(a.gravar_cabo, a.saida)
    if (a.dispositivos or a.baixar or a.selftest or a.e2e or a.conversa or a.arquivo or a.cabos) and not a.robo:
        from . import selftest
        return selftest.run(a)
    from .app import run_gui
    return run_gui(a.tela_teste, a.robo, a.tradutor, a.robo_completo, a.cabo_a)


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
