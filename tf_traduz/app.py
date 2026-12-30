"""Abre a tela do programa."""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import threading
import time

from . import APP_NAME, __version__, config
from .erros import Avisador, erro_em_segundo_plano
from .paths import data_dir, logs_dir, models_dir, resource_path
from .prioridade import som_na_frente
from .vigia import Vigia, memoria_gb


def setup_logging(console: bool = True) -> None:
    root = logging.getLogger()
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        fh = logging.handlers.RotatingFileHandler(logs_dir() / "tf-traduz.log", maxBytes=2_000_000, backupCount=4,
                                                  encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except Exception:  # noqa: BLE001
        pass
    if console and sys.stderr is not None:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)


def _sou_o_unico():
    """Um por vez: dois abertos carregariam o tradutor duas vezes na placa de vídeo e tocariam nos mesmos cabos.
    Devolve algo que precisa ficar guardado enquanto o programa viver, ou None se já houver outro aberto."""
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        h = k32.CreateMutexW(None, 0, "TF-Traduz-aberto")      # o Windows o desfaz sozinho quando o programa morre
        return None if h and ctypes.get_last_error() == 183 else (h or True)
    from PySide6.QtCore import QLockFile
    trava = QLockFile(str(data_dir() / "aberto.lock"))
    trava.setStaleLockTime(0)                  # só vale enquanto o programa que a criou estiver vivo
    return trava if trava.tryLock(0) or trava.error() != QLockFile.LockError.LockFailedError else None


def _mostra_o_que_ja_esta_aberto(titulo: str) -> bool:
    """Traz para a frente a janela do TF Traduz que já está aberta (Windows)."""
    if sys.platform != "win32":
        return False
    import ctypes
    u = ctypes.windll.user32
    u.FindWindowW.restype = ctypes.c_void_p
    for _ in range(25):                        # a outra pode estar acabando de abrir (clique duplo repetido)
        h = u.FindWindowW(None, titulo)
        if h:
            h = ctypes.c_void_p(h)
            if u.IsIconic(h):
                u.ShowWindow(h, 9)             # restaura se estiver minimizada
            u.SetForegroundWindow(h)
            return True
        time.sleep(0.2)
    return False


def run_gui(tela_teste: str = "", robo: str = "", tradutor: str = "auto", completo: bool = False, cabo: str = "") -> int:
    setup_logging()
    log = logging.getLogger("tf_traduz")
    log.info("%s %s iniciando", APP_NAME, __version__)
    som_na_frente()
    log.info("memória: %.1f GB livres de %.1f GB", *memoria_gb())
    cfg = config.AppConfig.padrao() if robo else config.load()      # o robô parte sempre do programa recém-instalado
    if cfg.asio:
        os.environ["SD_ENABLE_ASIO"] = "1"
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .session import Session
    from .ui.main_window import MainWindow
    from .ui.style import QSS

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    from .ui.style import carrega_fontes
    carrega_fontes()
    app.setStyleSheet(QSS)
    ico = resource_path("packaging/icone.ico")
    if ico.exists():
        app.setWindowIcon(QIcon(str(ico)))

    trava = True if tela_teste else _sou_o_unico()
    if trava is None:
        log.info("já existe um %s aberto", APP_NAME)
        if not _mostra_o_que_ja_esta_aberto(f"{APP_NAME} {__version__}"):
            QMessageBox.information(None, APP_NAME, f"O {APP_NAME} já está aberto neste computador.\n\nSe a janela dele "
                                    "não aparece, encerre-o no Gerenciador de Tarefas e abra de novo.")
        return 0

    def mostra(resumo: str, detalhe: str) -> None:
        box = QMessageBox(QMessageBox.Critical, APP_NAME, f"Erro inesperado:\n{resumo}")
        box.setInformativeText("O programa continua aberto. Uma foto desta janela já ajuda a achar a causa; "
                               "o detalhe também ficou na pasta de logs.")
        box.setDetailedText(detalhe)
        box.exec()

    robot = None
    sys.excepthook = Avisador(lambda r, d: robot.erro_inesperado(r, d) if robot is not None else mostra(r, d))
    threading.excepthook = erro_em_segundo_plano
    falso = None
    if robo and tradutor == "falso":
        from .selftest import FALSO, _Fuzzy
        falso = _Fuzzy(FALSO)
    vigia = Vigia()
    vigia.start()
    session = Session(cfg, models_dir(), translator=falso)
    session.vigia = vigia
    win = MainWindow(cfg, session)
    win.show()
    if tela_teste:
        # conferência automática: abre a tela, tira uma foto dela e fecha
        from PySide6.QtCore import QTimer

        def foto():
            ok = win.grab().save(tela_teste)
            log.info("foto da tela em %s: %s", tela_teste, ok)
            app.exit(0 if ok else 3)

        QTimer.singleShot(2500, foto)
    if robo:
        from pathlib import Path

        from .robo import Robo
        robot = Robo(win, Path(robo), app, completo, cabo)
    rc = app.exec()
    if win.preparo_abandonado:                 # o preparo ainda está rodando em outra tarefa: não há o que esperar
        logging.shutdown()
        os._exit(int(rc))
    session.shutdown()
    return int(rc)
