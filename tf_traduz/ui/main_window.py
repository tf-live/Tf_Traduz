"""Janela principal do TF Traduz."""
from __future__ import annotations

import logging
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton,
                               QScrollArea, QSlider, QVBoxLayout, QWidget)

from .. import __version__, audio_io, config
from ..config import AppConfig
from ..dsp import finish_tts
from ..erros import texto_erro
from ..langs import LANGS
from ..paths import logs_dir
from ..session import Session
from ..vigia import BASTA_GB, POUCA_GB, memoria_gb
from .cards import AddCard, ChannelCard, OriginalCard, _combo_devices
from .dialogs import ChannelDialog, DownloadDialog, SettingsDialog, abrir_pasta
from .widgets import Marca, Tally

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
    pergunta_ao_fechar = True    # no ar, fechar sem querer calaria os canais (o robô e os testes desligam)
    amostra = Signal(object)     # voz pronta para experimentar: gerada no fundo, tocada pela tarefa da tela

    def __init__(self, cfg: AppConfig, session: Session):
        super().__init__()
        self.cfg = cfg
        self.session = session
        self.cards: dict[str, ChannelCard] = {}
        self._busy = False                    # preparando para entrar no ar (a pessoa clicou em INICIAR)
        self._aquecendo = False               # preparando em segundo plano, sem ninguém ter clicado
        self._pronto = False                  # já preparou uma vez: INICIAR entra no ar na hora
        self.preparo_abandonado = False       # fechou a janela no meio do preparo
        self._task: _Task | None = None
        self._last_tick = time.time()
        self._out_devs: list = []
        self.setWindowTitle(f"TF Traduz {__version__}")
        tela = self.screen().availableGeometry() if self.screen() is not None else None
        h = max(int(cfg.window.get("h", 0)), 760)          # altura em que o Original e quatro idiomas cabem inteiros
        self.resize(int(cfg.window.get("w", 1180)), min(h, tela.height() - 40) if tela is not None else h)

        self.setMinimumWidth(1000)            # abaixo disso a esteira fica curta demais para mostrar o atraso
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top = QFrame()
        top.setObjectName("topbar")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(26, 11, 18, 11)
        tl.setSpacing(8)
        tl.addWidget(Marca())
        tl.addSpacing(2)
        t1 = QLabel("TF")
        t1.setObjectName("title")
        t2 = QLabel("Traduz")
        t2.setObjectName("titleAccent")
        tl.addWidget(t1)
        tl.addSpacing(-3)
        tl.addWidget(t2)
        tl.addStretch(1)
        # onde se ouve no PC: vale para o botão Ouvir de qualquer faixa
        f = QLabel("Fone do PC")
        f.setObjectName("muted")
        tl.addWidget(f)
        self.fone_dev = QComboBox()
        self.fone_dev.setMinimumWidth(150)
        self.fone_dev.setMaximumWidth(260)
        self.fone_dev.setToolTip("O fone ou a caixa onde VOCÊ ouve o canal do botão OUVIR.\n"
                                 "É só para o PC: não interfere no que sai para os cabos.")
        self.fone_dev.currentIndexChanged.connect(self._fone_mudou)
        tl.addWidget(self.fone_dev, 4)
        self.fone_vol = QSlider(Qt.Horizontal)
        self.fone_vol.setRange(-40, 6)
        self.fone_vol.setValue(int(round(cfg.fone_db)))
        self.fone_vol.setFixedWidth(80)
        self.fone_vol.setToolTip("Volume do que você ouve no PC")
        self.fone_vol.valueChanged.connect(self._fone_mudou)
        tl.addWidget(self.fone_vol)
        tl.addSpacing(10)
        self.b_dev = QPushButton("Dispositivos")
        self.b_dev.setToolTip("Procurar de novo os dispositivos de áudio (cabo novo, interface plugada)")
        self.b_dev.clicked.connect(self._refresh_clicked)
        tl.addWidget(self.b_dev)
        self.b_cfg = QPushButton("Ajustes")
        self.b_cfg.clicked.connect(self._settings)
        tl.addWidget(self.b_cfg)
        tl.addSpacing(14)
        self.tally = Tally()                  # a luz de no ar
        tl.addWidget(self.tally)
        self.status = QLabel("Parado")
        self.status.setObjectName("status")
        self.status.setMinimumWidth(96)
        tl.addWidget(self.status)
        self.b_start = QPushButton("Iniciar")
        self.b_start.setObjectName("start")
        self.b_start.setCursor(Qt.PointingHandCursor)
        self.b_start.clicked.connect(self._start_stop)
        tl.addWidget(self.b_start)
        root.addWidget(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        holder.setObjectName("cards")
        self.row = QVBoxLayout(holder)        # uma faixa embaixo da outra, todas na mesma régua de tempo
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(0)
        self.row.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(holder)
        root.addWidget(self.scroll, 1)
        self.setCentralWidget(central)

        self.original = OriginalCard(cfg)
        self.original.changed.connect(self._entrada_mudou)
        self.original.rota.connect(self._entrada_mudou)
        self.original.ouvir.connect(self._ouvir)
        self.add_card = AddCard()
        self.add_card.clicked.connect(self._add_channel)
        self._rebuild()

        sb = self.statusBar()
        self.sb_msg = QLabel("")
        self.amostra.connect(self._toca_amostra)
        sb.addWidget(self.sb_msg, 1)
        self.sb_mem = QLabel("")
        self.sb_mem.setObjectName("mem")
        self.sb_mem.setToolTip("Com a memória cheia, o Windows usa o disco no lugar dela e o som pode falhar em qualquer "
                               "programa. Feche o que não estiver usando.")
        self.sb_mem.hide()
        sb.addPermanentWidget(self.sb_mem)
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
        self.b_start.setFocus()               # o Enter é do botão principal, não de uma caixa de escolha
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(50)
        self.desliza = QTimer(self)           # entre um risco e o outro, as esteiras andam: é só uma cópia de imagem por faixa
        self.desliza.timeout.connect(self._desliza)
        self.desliza.start(33)
        self._n_tick = 0
        self.session.escuta()                 # já abre escutando a entrada escolhida, sem INICIAR
        QTimer.singleShot(800, self._auto_inicia if cfg.auto_iniciar else self._aquece)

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
            card.ouvir.connect(self._ouvir)
            card.reload_devices(self._out_devs)
            self.cards[c.id] = card
            self.row.addWidget(card)
        self.row.addWidget(self.add_card)
        self.row.addStretch(1)
        if self.session.ouvindo not in ("", "original", *self.cards):      # o canal que se ouvia foi removido
            self.session.ouve("")
        self._mostra_ouvindo()

    # ------------------------------------------------------------------ ouvir no PC
    def _ouvir(self, quem: str, ligado: bool) -> None:
        """Um canal por vez: ligar outro desliga o anterior; clicar de novo no mesmo desliga tudo."""
        self.session.ouve(quem if ligado else "" if quem == self.session.ouvindo else self.session.ouvindo)
        self._mostra_ouvindo()
        if not ligado:
            return
        if self.session.fone.erro:
            self.sb_msg.setText(f"Ouvir no PC: {self.session.fone.erro}")
        elif quem != "original" and not self.session.running:
            self.sb_msg.setText("Os idiomas só têm som depois de Iniciar.")

    def _mostra_ouvindo(self) -> None:
        for quem, b in (("original", self.original.b_ouvir), *((cid, c.b_ouvir) for cid, c in self.cards.items())):
            b.blockSignals(True)
            b.setChecked(quem == self.session.ouvindo)
            b.blockSignals(False)

    def _fone_mudou(self) -> None:
        self.cfg.fone_device = self.fone_dev.currentData() or ""
        self.cfg.fone_db = float(self.fone_vol.value())
        self._save()
        self.session.escuta()

    def _refresh_devices(self) -> None:
        self._in_devs = audio_io.list_devices("input")
        self._out_devs = audio_io.list_devices("output")
        padrao = audio_io.saida_padrao()
        _combo_devices(self.fone_dev, self._out_devs, self.cfg.fone_device,
                       f"Padrão: {padrao.name}" if padrao is not None else "Padrão do Windows")
        self.original.reload_devices(self._in_devs, self._out_devs)
        for card in self.cards.values():
            card.reload_devices(self._out_devs)

    def _refresh_clicked(self) -> None:
        if self.session.running:
            QMessageBox.information(self, "Dispositivos", "Pare o programa antes de procurar dispositivos de novo.")
            return
        if self.session.rota.ativo() and QMessageBox.question(
                self, "Dispositivos", "A saída do Original vai ficar muda por um instante. Continuar?") != QMessageBox.Yes:
            return
        self.session.solta_audio()            # nada pode estar aberto enquanto os dispositivos são relidos
        audio_io.refresh()
        self._refresh_devices()
        self.session.escuta()
        n_vac = sum(1 for d in self._out_devs if d.is_vac)
        self.sb_msg.setText(f"{len(self._in_devs)} entradas e {len(self._out_devs)} saídas encontradas"
                            + (f" ({n_vac} cabos virtuais)" if n_vac else ""))

    def _entrada_mudou(self) -> None:
        self._save()
        self.session.escuta()                 # escolheu a entrada: o medidor já mexe

    def _auto_inicia(self) -> None:
        """Ajuste "começar sozinho ao abrir": só quando está tudo no lugar, para não abrir aviso sem ninguém pedir."""
        if self.session.running or self._busy or self.cfg.input_file or not self.cfg.channels:
            return
        if audio_io.find(self.cfg.input_device, "input") is None or self.session.missing_assets():
            self.sb_msg.setText("Não comecei sozinho: confira a entrada do Original e clique em Iniciar.")
            self._aquece()
            return
        self._start_stop()

    def _aquece(self) -> None:
        """Liga o tradutor e carrega as vozes em segundo plano assim que o programa abre. A primeira partida numa
        placa de vídeo nova pode levar minutos: melhor que passe enquanto a pessoa ainda está escolhendo os cabos."""
        if self.session.running or self._busy or self._aquecendo or not self.cfg.channels or self.session.missing_assets():
            return
        self._aquecendo = True
        self._pronto = False
        self._roda_preparo()

    def _roda_preparo(self) -> None:
        self._task = _Task()
        self._task.progress.connect(self._andamento)
        self._task.done.connect(self._prepared)
        self._task.run(self.session.prepare)

    def _andamento(self, texto: str) -> None:
        if self._busy:
            self.status.setText(texto)
        self.sb_msg.setText(texto if self._busy else f"Preparando em segundo plano: {texto}")

    # ------------------------------------------------------------------ canais
    def _save(self) -> None:
        try:
            config.save(self.cfg)
        except Exception:  # noqa: BLE001
            log.exception("não salvou a configuração")

    def _channel_changed(self, cid: str) -> None:
        self._save()
        saidas = [c.device for c in self.cfg.channels]
        if self.session.ouvindo and saidas != getattr(self, "_saidas_vistas", None):
            self._saidas_vistas = saidas
            self.session.escuta()             # se o fone virou saída de um canal, solta antes de o canal abrir nela
        try:
            self.session.apply_channels()
        except Exception as e:  # noqa: BLE001
            log.exception("erro ao aplicar canais")
            self.sb_msg.setText(f"Erro ao aplicar: {e}")

    def _player(self):
        eng = self.session.engine
        if eng is None or eng.tts is None:
            return None

        def play(texto: str, lang: str, sid: int, diz) -> None:
            """Gera a amostra numa tarefa de fundo e toca no fone do PC. diz(texto): mostra o andamento na janela do idioma."""
            diz("Preparando a amostra…")

            def work():
                try:
                    if not eng.tts.ready_for(lang):
                        if LANGS[lang].tts == "kokoro" and eng.tts.has_kokoro():
                            eng.tts.load_kokoro()
                        else:
                            self.amostra.emit((None, "A voz deste idioma ainda não foi baixada.", diz))
                            return
                    x, sr = eng.tts.synth(texto, lang, sid)
                    self.amostra.emit((finish_tts(x, sr, 0.1), "", diz))
                except Exception as e:  # noqa: BLE001
                    log.exception("não gerou a amostra")
                    self.amostra.emit((None, f"Não consegui gerar a amostra: {texto_erro(e)}", diz))
            threading.Thread(target=work, daemon=True, name="amostra").start()
        return play

    def _toca_amostra(self, pacote) -> None:
        som, motivo, diz = pacote
        if som is not None:
            motivo = self.session.toca_amostra(som) or "Tocando só no PC, no fone escolhido no alto da tela."
        try:
            diz(motivo)
        except RuntimeError:                  # a janela do idioma já foi fechada
            self.sb_msg.setText(motivo)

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
        elif not self.session.running and self._pronto:
            self._aquece()                    # idioma novo com o programa parado: já deixa a voz dele pronta
        try:
            self.session.apply_channels()
        except Exception as e:  # noqa: BLE001
            log.exception("erro ao aplicar canais")
            self.sb_msg.setText(f"Erro ao aplicar: {e}")

    def _settings(self) -> None:
        motor = self.cfg.mt_pref
        d = SettingsDialog(self, self.cfg)
        if d.exec() == QDialog.Accepted:
            self._save()
            eng = self.session.engine
            if eng is not None and self.session.running:      # parado ou preparando: a partida aplica tudo
                ecfg = self.cfg.engine_cfg()
                eng.cfg.delay_s, eng.cfg.extra_langs, eng.cfg.match_level = ecfg.delay_s, ecfg.extra_langs, ecfg.match_level
                eng.segmenter.cfg.min_silence = ecfg.seg.min_silence
                self.session.apply_channels()
            if self.cfg.mt_pref != motor:
                if self.session.running:
                    self.sb_msg.setText("O motor de tradução novo vale a partir da próxima partida.")
                else:
                    self._aquece()

    # ------------------------------------------------------------------ iniciar / parar
    def _set_running_ui(self, running: bool) -> None:
        self.b_start.setText("Parar" if running else "Iniciar")
        self.b_start.setProperty("running", "true" if running else "false")
        self.b_start.style().unpolish(self.b_start)
        self.b_start.style().polish(self.b_start)
        self.original.set_locked(running)
        self.status.setText("No ar" if running else "Parado")
        self.status.setProperty("noar", "true" if running else "false")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        if not running:
            self.session.escuta()

    def _start_stop(self) -> None:
        if self._busy:
            return
        if self.session.running:
            self.session.stop()
            self._set_running_ui(False)
            self.sb_msg.setText("Parado.")
            return
        if not self.cfg.channels:
            QMessageBox.information(self, "TF Traduz", "Adicione pelo menos um idioma em “Adicionar idioma”.")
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
        self.b_start.setText("Preparando…")
        self.status.setText("Preparando…")
        if not self._aquecendo:               # se já estava preparando em segundo plano, é só esperar terminar
            self._roda_preparo()

    def _prepared(self, err) -> None:
        aquecia, self._aquecendo = self._aquecendo, False
        self._pronto = err is None
        if aquecia and not self._busy:
            if err is None:
                self.sb_msg.setText(self.session.mt_note or "Tudo pronto: Iniciar entra no ar na hora.")
            else:
                self.sb_msg.setText(f"O preparo não terminou ({texto_erro(err)}). Vou tentar de novo em Iniciar.")
            return
        if aquecia:
            self._roda_preparo()              # clicou no meio do preparo: confere o que mudou (rápido) e entra no ar
            return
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
                                 f"{texto_erro(err)}\n\nSe precisar de ajuda, mande uma foto desta janela ou o arquivo da "
                                 "pasta de logs (botão “logs” no rodapé).")
            self.sb_msg.setText(texto_erro(err))
            return
        self._set_running_ui(True)
        self.sb_msg.setText(self.session.mt_note or "No ar.")

    # ------------------------------------------------------------------ atualização da tela
    def _desliza(self) -> None:
        if self.isMinimized() or not self.isVisible():
            return                            # ninguém está vendo: nada se desenha
        self.original.esteira.desliza()
        for card in self.cards.values():
            card.esteira.desliza()

    def _tick(self) -> None:
        now = time.time()
        dt = min(0.5, now - self._last_tick)
        self._last_tick = now
        self._n_tick += 1
        if self._n_tick % 20 == 0:
            self.session.escuta()             # reabre sozinho se um cabo sumiu e voltou
            self._confere_a_memoria()
        try:
            snap = self.session.snapshot()
        except Exception:  # noqa: BLE001
            log.exception("erro ao ler o estado")
            return
        por_id = {c["id"]: c for c in snap.get("channels", [])}
        if not snap.get("running") and not self._busy:
            self.status.setText("Escutando" if self.session.entrada.ativo() else
                                "Escolha a entrada" if not (self.cfg.input_device or self.cfg.input_file) else "Parado")
        fe = snap.get("fone_err", "") if snap.get("ouvindo") else ""
        if fe != getattr(self, "_fone_err", ""):
            self._fone_err = fe
            self.sb_msg.setText(f"Ouvir no PC: {fe}" if fe else "")
            self.fone_dev.setProperty("erro", "true" if fe else "false")      # contorno vermelho: é ali que se resolve
            self.fone_dev.style().unpolish(self.fone_dev)
            self.fone_dev.style().polish(self.fone_dev)
        self.tally.set_on(bool(snap.get("running")), dt)
        self.original.tick(snap, dt)
        for cid, card in self.cards.items():
            card.tick(snap, por_id.get(cid), dt)
        mt = snap.get("mt_backend") or ""
        onde = {"GPU": "placa de vídeo", "gpu": "placa de vídeo", "igpu": "placa de vídeo", "CPU": "processador", "cpu": "processador"}
        ouve, traduz = onde.get(snap.get("stt_onde") or "", ""), onde.get(mt, mt)
        self.sb_mt.setText(f"Ouvir e traduzir: {ouve}" if ouve and ouve == traduz else
                           "  ·  ".join([f"Ouvir: {ouve}"] * bool(ouve) + [f"Traduzir: {traduz}"] * bool(traduz)))
        self.sb_mt.setToolTip(snap.get("mt_gpu") or snap.get("stt_nome") or "")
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
            if snap.get("file_done"):
                self.session.stop()
                self._set_running_ui(False)
                self.sb_msg.setText("O arquivo de teste terminou.")

    def _confere_a_memoria(self) -> None:
        livre, total = memoria_gb()
        pouca = total > 0 and livre < (BASTA_GB if self.sb_mem.isVisibleTo(self) else POUCA_GB)
        if pouca:
            self.sb_mem.setText(f"Memória quase cheia: sobram {livre:.1f} GB. Feche outros programas.".replace(".", ",", 1))
        self.sb_mem.setVisible(pouca)

    def closeEvent(self, ev: QCloseEvent) -> None:
        if self.pergunta_ao_fechar and (self.session.running or self.session.rota.ativo()):
            r = QMessageBox.question(self, "TF Traduz", "O programa está no ar: os canais de idioma e a saída do Original "
                                     "vão ficar mudos.\n\nFechar mesmo assim?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                ev.ignore()
                return
        self.cfg.window = {"w": self.width(), "h": self.height()}
        self._save()
        self.timer.stop()
        self.desliza.stop()
        if self._busy or self._aquecendo:
            # fechou no meio do preparo: ele segura a sessão e pode levar minutos. Não espera: derruba o tradutor que
            # estiver subindo, e quem abriu a tela (app.py) encerra o processo em seguida
            log.info("fechado durante o preparo")
            self.preparo_abandonado = True
            self.session.solta_audio()
            self.session.desiste()
            ev.accept()
            return
        try:
            self.session.shutdown()
        except Exception:  # noqa: BLE001
            log.exception("erro ao fechar")
        ev.accept()
