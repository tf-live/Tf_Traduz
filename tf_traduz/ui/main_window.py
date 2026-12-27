"""Janela principal do TF Traduz."""
from __future__ import annotations

import logging
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from .. import __version__, audio_io, config
from ..config import AppConfig
from ..dsp import SR, finish_tts, resample
from ..langs import LANGS
from ..paths import logs_dir
from ..session import Session
from .cards import AddCard, ChannelCard, OriginalCard
from .dialogs import ChannelDialog, DownloadDialog, SettingsDialog, abrir_pasta

log = logging.getLogger("tf_traduz.ui")


class _Task(QObject):
    progress = Signal(str)
    done = Signal(object)

    def run(self, fn) -> None:
        def go():
            try:
                fn(self.progress.emit)
                self.done.emit(None)
            except Exception as e:  # noqa: BLE001
                log.exception("tarefa falhou")
                self.done.emit(e)
        threading.Thread(target=go, daemon=True).start()


class MainWindow(QMainWindow):
    def __init__(self, cfg: AppConfig, session: Session):
        super().__init__()
        self.cfg = cfg
        self.session = session
        self.cards: dict[str, ChannelCard] = {}
        self._busy = False
        self._task: _Task | None = None
        self._last_tick = time.time()
        self._out_devs: list = []
        self.setWindowTitle(f"TF Traduz {__version__}")
        self.resize(int(cfg.window.get("w", 1180)), int(cfg.window.get("h", 640)))

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top = QFrame()
        top.setObjectName("topbar")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(18, 10, 18, 10)
        t1 = QLabel("TF")
        t1.setObjectName("title")
        t2 = QLabel("TRADUZ")
        t2.setObjectName("titleAccent")
        tl.addWidget(t1)
        tl.addWidget(t2)
        sub = QLabel("dublagem ao vivo, offline")
        sub.setObjectName("muted")
        tl.addSpacing(10)
        tl.addWidget(sub)
        tl.addStretch(1)
        self.status = QLabel("Parado")
        self.status.setObjectName("muted")
        tl.addWidget(self.status)
        tl.addSpacing(12)
        self.b_dev = QPushButton("⟳ Dispositivos")
        self.b_dev.setToolTip("Procurar de novo os dispositivos de áudio (cabo novo, interface plugada)")
        self.b_dev.clicked.connect(self._refresh_clicked)
        tl.addWidget(self.b_dev)
        self.b_cfg = QPushButton("⚙ Ajustes")
        self.b_cfg.clicked.connect(self._settings)
        tl.addWidget(self.b_cfg)
        self.b_start = QPushButton("▶  INICIAR")
        self.b_start.setObjectName("start")
        self.b_start.setCursor(Qt.PointingHandCursor)
        self.b_start.clicked.connect(self._start_stop)
        tl.addWidget(self.b_start)
        root.addWidget(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        holder = QWidget()
        holder.setObjectName("cards")
        self.row = QHBoxLayout(holder)
        self.row.setContentsMargins(18, 16, 18, 16)
        self.row.setSpacing(14)
        self.row.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.scroll.setWidget(holder)
        root.addWidget(self.scroll, 1)
        self.setCentralWidget(central)

        self.original = OriginalCard(cfg)
        self.original.changed.connect(self._save)
        self.add_card = AddCard()
        self.add_card.clicked.connect(self._add_channel)
        self._rebuild()

        sb = self.statusBar()
        self.sb_msg = QLabel("")
        sb.addWidget(self.sb_msg, 1)
        self.sb_mt = QLabel("")
        sb.addPermanentWidget(self.sb_mt)
        self.sb_perf = QLabel("")
        sb.addPermanentWidget(self.sb_perf)
        b_logs = QPushButton("logs")
        b_logs.setObjectName("icon")
        b_logs.setToolTip("Abrir a pasta de logs (mande o arquivo se algo der errado)")
        b_logs.clicked.connect(lambda: abrir_pasta(logs_dir()))
        sb.addPermanentWidget(b_logs)
        sb.addPermanentWidget(QLabel(f"v{__version__}"))

        self._refresh_devices()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(50)

    # ------------------------------------------------------------------ cartões
    def _rebuild(self) -> None:
        while self.row.count():
            it = self.row.takeAt(0)
            w = it.widget()
            if w is not None and w not in (self.original, self.add_card):
                w.setParent(None)
                w.deleteLater()
        self.cards.clear()
        self.row.addWidget(self.original)
        for c in self.cfg.channels:
            card = ChannelCard(c)
            card.changed.connect(self._channel_changed)
            card.edit.connect(self._edit_channel)
            card.remove.connect(self._remove_channel)
            card.reload_devices(self._out_devs)
            self.cards[c.id] = card
            self.row.addWidget(card)
        self.row.addWidget(self.add_card)
        self.row.addStretch(1)

    def _refresh_devices(self) -> None:
        self._in_devs = audio_io.list_devices("input")
        self._out_devs = audio_io.list_devices("output")
        self.original.reload_devices(self._in_devs)
        for card in self.cards.values():
            card.reload_devices(self._out_devs)

    def _refresh_clicked(self) -> None:
        if self.session.running:
            QMessageBox.information(self, "Dispositivos", "Pare o programa antes de procurar dispositivos de novo.")
            return
        audio_io.refresh()
        self._refresh_devices()
        n_vac = sum(1 for d in self._out_devs if d.is_vac)
        self.sb_msg.setText(f"{len(self._in_devs)} entradas e {len(self._out_devs)} saídas encontradas"
                            + (f" ({n_vac} cabos virtuais)" if n_vac else ""))

    # ------------------------------------------------------------------ canais
    def _save(self) -> None:
        try:
            config.save(self.cfg)
        except Exception:  # noqa: BLE001
            log.exception("não salvou a configuração")

    def _channel_changed(self, cid: str) -> None:
        self._save()
        try:
            self.session.apply_channels()
        except Exception as e:  # noqa: BLE001
            log.exception("erro ao aplicar canais")
            self.sb_msg.setText(f"Erro ao aplicar: {e}")

    def _player(self):
        eng = self.session.engine
        if eng is None or eng.tts is None:
            return None

        def play(texto: str, lang: str, sid: int, dev_label: str) -> None:
            def work():
                try:
                    if not eng.tts.ready_for(lang):
                        if LANGS[lang].tts == "kokoro" and eng.tts.has_kokoro():
                            eng.tts.load_kokoro()
                        else:
                            self.sb_msg.setText("A voz deste idioma ainda não foi baixada.")
                            return
                    x, sr = eng.tts.synth(texto, lang, sid)
                    a = finish_tts(x, sr, 0.1)
                    dev = audio_io.find(dev_label, "output")
                    s = audio_io.sd()
                    if dev is not None:
                        y = resample(a, SR, dev.sr)
                        out = np.zeros((len(y), dev.n_out), np.float32)
                        out[:, : min(2, dev.n_out)] = y[:, None]
                        s.play(out, dev.sr, device=dev.index)
                    else:
                        s.play(a, SR)
                except Exception as e:  # noqa: BLE001
                    log.exception("não tocou a amostra")
                    self.sb_msg.setText(f"Não consegui tocar a amostra: {e}")
            threading.Thread(target=work, daemon=True).start()
        return play

    def _add_channel(self) -> None:
        usados = {c.lang for c in self.cfg.channels}
        d = ChannelDialog(self, None, self._out_devs, self._player())
        livre = next((code for code in ("pt", "en", "es", "zh", "fr", "it", "de") if code not in usados), "es")
        d.lang.setCurrentIndex(max(0, d.lang.findData(livre)))
        if d.exec() != QDialog.Accepted:
            return
        self.cfg.channels.append(d.cfg)
        self._after_structure_change()

    def _edit_channel(self, cid: str) -> None:
        cur = next((c for c in self.cfg.channels if c.id == cid), None)
        if cur is None:
            return
        d = ChannelDialog(self, cur, self._out_devs, self._player())
        if d.exec() != QDialog.Accepted:
            return
        if d.removed:
            self._remove_channel(cid, ask=False)
            return
        i = self.cfg.channels.index(cur)
        for campo in ("volume_db", "mute", "force_original", "bed_on", "bed_db"):     # ajustes que moram no cartão
            setattr(d.cfg, campo, getattr(cur, campo))
        self.cfg.channels[i] = d.cfg
        self._after_structure_change()

    def _remove_channel(self, cid: str, ask: bool = True) -> None:
        cur = next((c for c in self.cfg.channels if c.id == cid), None)
        if cur is None:
            return
        if ask:
            nome = LANGS[cur.lang].nome if cur.lang in LANGS else cur.lang
            if QMessageBox.question(self, "Remover idioma", f"Remover o canal {nome}?") != QMessageBox.Yes:
                return
        self.cfg.channels.remove(cur)
        self._after_structure_change()

    def _after_structure_change(self) -> None:
        self._save()
        self._rebuild()
        if self.session.running and self.session.missing_assets():
            self.sb_msg.setText("O idioma novo precisa de um download: pare e inicie de novo para baixar.")
        try:
            self.session.apply_channels()
        except Exception as e:  # noqa: BLE001
            log.exception("erro ao aplicar canais")
            self.sb_msg.setText(f"Erro ao aplicar: {e}")

    def _settings(self) -> None:
        d = SettingsDialog(self, self.cfg)
        if d.exec() == QDialog.Accepted:
            self._save()
            eng = self.session.engine
            if eng is not None:
                ecfg = self.cfg.engine_cfg()
                eng.cfg.delay_s, eng.cfg.extra_langs, eng.cfg.match_level = ecfg.delay_s, ecfg.extra_langs, ecfg.match_level
                eng.segmenter.cfg.min_silence = ecfg.seg.min_silence
                self.session.apply_channels()

    # ------------------------------------------------------------------ iniciar / parar
    def _set_running_ui(self, running: bool) -> None:
        self.b_start.setText("■  PARAR" if running else "▶  INICIAR")
        self.b_start.setProperty("running", "true" if running else "false")
        self.b_start.style().unpolish(self.b_start)
        self.b_start.style().polish(self.b_start)
        self.original.set_locked(running)
        self.status.setText("No ar" if running else "Parado")

    def _start_stop(self) -> None:
        if self._busy:
            return
        if self.session.running:
            self.session.stop()
            self._set_running_ui(False)
            self.sb_msg.setText("Parado.")
            return
        if not self.cfg.channels:
            QMessageBox.information(self, "TF Traduz", "Adicione pelo menos um idioma no botão +.")
            return
        if not self.cfg.input_file and not self.cfg.input_device:
            QMessageBox.information(self, "TF Traduz", "Escolha a entrada do Original (ou use “Testar com arquivo”).")
            return
        falta = self.session.missing_assets()
        if falta:
            dl = DownloadDialog(self, falta, self.session.models_dir)
            if dl.exec() != QDialog.Accepted:
                return
        self._busy = True
        self.b_start.setEnabled(False)
        self.b_start.setText("PREPARANDO…")
        self._task = _Task()
        self._task.progress.connect(lambda s: (self.status.setText(s), self.sb_msg.setText(s)))
        self._task.done.connect(self._prepared)
        self._task.run(self.session.prepare)

    def _prepared(self, err) -> None:
        self._busy = False
        self.b_start.setEnabled(True)
        if err is None:
            try:
                self.session.start()
            except Exception as e:  # noqa: BLE001
                log.exception("não iniciou")
                err = e
        if err is not None:
            self._set_running_ui(False)
            QMessageBox.critical(self, "Não consegui iniciar",
                                 f"{err}\n\nSe precisar de ajuda, mande o arquivo da pasta de logs (botão “logs” no rodapé).")
            self.sb_msg.setText(str(err))
            return
        self._set_running_ui(True)
        self.sb_msg.setText(self.session.mt_note or "No ar.")

    # ------------------------------------------------------------------ atualização da tela
    def _tick(self) -> None:
        now = time.time()
        dt = min(0.5, now - self._last_tick)
        self._last_tick = now
        try:
            snap = self.session.snapshot()
        except Exception:  # noqa: BLE001
            log.exception("erro ao ler o estado")
            return
        por_id = {c["id"]: c for c in snap.get("channels", [])}
        self.original.tick(snap, dt)
        for cid, card in self.cards.items():
            card.tick(snap, por_id.get(cid), dt)
        mt = snap.get("mt_backend") or ""
        self.sb_mt.setText(f"Tradução: {'placa de vídeo' if mt == 'GPU' else 'processador' if mt == 'CPU' else mt}" if mt else "")
        self.sb_mt.setToolTip(snap.get("mt_gpu") or "")
        st = snap.get("stats") or {}
        if st.get("segs"):
            self.sb_perf.setText(f"ouvir {st.get('stt_ms', 0) / 1000:.1f} s · traduzir {st.get('mt_ms', 0) / 1000:.1f} s · "
                                 f"falar {st.get('tts_ms', 0) / 1000:.1f} s".replace(".", ","))
        if snap.get("running"):
            errs = snap.get("errors") or []
            idade = snap.get("err_age")
            if errs and idade is not None and idade < 20:
                self.sb_msg.setText(errs[-1])
                self._msg_erro = True
            elif getattr(self, "_msg_erro", False):      # o aviso já passou: volta ao normal
                self._msg_erro = False
                self.sb_msg.setText(self.session.mt_note or "No ar.")
            if snap.get("file_done") and self.cfg.input_file:
                self.session.stop()
                self._set_running_ui(False)
                self.sb_msg.setText("O arquivo de teste terminou.")

    def closeEvent(self, ev: QCloseEvent) -> None:
        self.cfg.window = {"w": self.width(), "h": self.height()}
        self._save()
        self.timer.stop()
        try:
            self.session.shutdown()
        except Exception:  # noqa: BLE001
            log.exception("erro ao fechar")
        ev.accept()
