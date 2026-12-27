"""Abre a tela do programa."""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import traceback

from . import APP_NAME, __version__, config
from .paths import logs_dir, models_dir, resource_path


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


def run_gui(tela_teste: str = "") -> int:
    setup_logging()
    log = logging.getLogger("tf_traduz")
    log.info("%s %s iniciando", APP_NAME, __version__)
    cfg = config.load()
    if cfg.asio:
        os.environ["SD_ENABLE_ASIO"] = "1"
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .session import Session
    from .ui.main_window import MainWindow
    from .ui.style import QSS

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyleSheet(QSS)
    ico = resource_path("packaging/icone.ico")
    if ico.exists():
        app.setWindowIcon(QIcon(str(ico)))

    def hook(tp, val, tb):
        log.error("erro não tratado:\n%s", "".join(traceback.format_exception(tp, val, tb)))
        try:
            QMessageBox.critical(None, APP_NAME, f"Erro inesperado: {val}\n\nO detalhe ficou na pasta de logs.")
        except Exception:  # noqa: BLE001
            pass

    sys.excepthook = hook
    session = Session(cfg, models_dir())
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
    rc = app.exec()
    session.shutdown()
    return int(rc)
