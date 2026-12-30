"""Janelas: adicionar/editar idioma, ajustes e download dos modelos."""
from __future__ import annotations

import copy
import logging
import os
import subprocess
import sys
import threading
import time

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QHBoxLayout,
                               QLabel, QMessageBox, QProgressBar, QPushButton, QSlider, QVBoxLayout, QWidget)

from .. import models
from ..config import AppConfig, novo_id
from ..engine import ChannelCfg
from ..erros import texto_erro
from ..langs import LANGS, ORDEM, vozes, voz_padrao
from ..paths import data_dir, logs_dir, modelos_do_instalador, models_dir
from .cards import _combo_devices, _fill, out_channel_options

log = logging.getLogger("tf_traduz.ui")

AMOSTRA = {
    "pt": "Olá. Esta é a voz que vai falar a tradução neste canal.",
    "en": "Hello. This is the voice that will speak the translation on this channel.",
    "es": "Hola. Esta es la voz que va a decir la traducción en este canal.",
    "zh": "大家好。这是这个频道用来播放翻译的声音。",
    "fr": "Bonjour. Voici la voix qui dira la traduction sur ce canal.",
    "it": "Ciao. Questa è la voce che dirà la traduzione su questo canale.",
    "de": "Hallo. Das ist die Stimme, die auf diesem Kanal die Übersetzung spricht.",
}


def abrir_pasta(path) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:  # noqa: BLE001
        pass


OUVIR_VOZ = "Ouvir esta voz"

class ChannelDialog(QDialog):
    """Adicionar ou editar um idioma (mesmo jeito de cadastrar uma câmera no TF PTZ)."""

    def __init__(self, parent, cfg: ChannelCfg | None, out_devs: list, play_sample=None):
        super().__init__(parent)
        self.novo = cfg is None
        self.cfg = copy.deepcopy(cfg) if cfg else ChannelCfg(id=novo_id(), lang="es")
        self.removed = False
        self._devs = {d.label: d for d in out_devs}
        self._play = play_sample
        self.setWindowTitle("Adicionar idioma" if self.novo else "Editar idioma")
        self.setMinimumWidth(540)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.setVerticalSpacing(10)

        self.lang = QComboBox()
        for code in ORDEM:
            l = LANGS[code]
            self.lang.addItem(l.nome_longo + ("" if l.testado else "  (voz ainda não conferida)"), code)
        self.lang.setCurrentIndex(max(0, self.lang.findData(self.cfg.lang)))
        self.lang.currentIndexChanged.connect(self._lang_changed)
        form.addRow("Idioma", self.lang)

        self.dev = QComboBox()
        _combo_devices(self.dev, out_devs, self.cfg.device, "— sem saída —")
        self.dev.currentIndexChanged.connect(self._dev_changed)
        form.addRow("Saída", self.dev)
        self.ch = QComboBox()
        form.addRow("Canais da saída", self.ch)
        self._dev_changed()

        self.mode = QComboBox()
        self.mode.addItem("Acompanhar o palestrante (recomendado)", "auto")
        self.mode.addItem("Sempre voz masculina", "M")
        self.mode.addItem("Sempre voz feminina", "F")
        self.mode.setCurrentIndex(max(0, self.mode.findData(self.cfg.voice_mode)))
        self.mode.setToolTip("Acompanhar: homem falando, tradução com voz masculina; mulher falando, voz feminina.")
        form.addRow("Voz da tradução", self.mode)

        self.vm = QComboBox()
        self.vf = QComboBox()
        for combo, g in ((self.vm, "M"), (self.vf, "F")):
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(combo, 1)
            b = QPushButton(OUVIR_VOZ)
            b.setEnabled(self._play is not None)
            b.setToolTip("Toca só no PC, no fone escolhido no alto da tela. Não vai para a saída deste canal."
                         if self._play is not None else
                         "As vozes ainda estão carregando. Quando o rodapé disser “Tudo pronto”, abra esta janela de novo.")
            b.clicked.connect(lambda _=False, g=g: self._ouvir(g))
            h.addWidget(b)
            form.addRow("Voz masculina" if g == "M" else "Voz feminina", w)
        self._fill_voices()

        lay.addLayout(form)

        self.aviso = QLabel("")
        self.aviso.setObjectName("small")
        self.aviso.setWordWrap(True)
        lay.addWidget(self.aviso)
        self._avisa()

        bb = QDialogButtonBox()
        ok = bb.addButton("Salvar", QDialogButtonBox.AcceptRole)
        ok.setDefault(True)
        bb.addButton("Cancelar", QDialogButtonBox.RejectRole)
        if not self.novo:
            rem = bb.addButton("Remover idioma", QDialogButtonBox.DestructiveRole)
            rem.clicked.connect(self._remove)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _fill_voices(self) -> None:
        code = self.lang.currentData()
        vz = vozes(code)
        for combo, g, atual in ((self.vm, "M", self.cfg.voice_m), (self.vf, "F", self.cfg.voice_f)):
            padrao = voz_padrao(code, g)
            ops = [(f"{n}" + ("  (padrão)" if sid == padrao else ""), sid) for n, sid in vz[g]]
            combo.blockSignals(True)
            combo.clear()
            for t, sid in ops:
                combo.addItem(t, sid)
            alvo = atual if atual is not None and combo.findData(atual) >= 0 else padrao
            combo.setCurrentIndex(max(0, combo.findData(alvo)))
            combo.blockSignals(False)

    def _lang_changed(self) -> None:
        code = self.lang.currentData()
        if code != self.cfg.lang:            # voz é do idioma: trocou o idioma, volta para a voz padrão dele
            self.cfg.lang = code
            self.cfg.voice_m = None
            self.cfg.voice_f = None
        self._fill_voices()
        self._avisa()

    def _avisa(self) -> None:
        l = LANGS[self.lang.currentData()]
        notas = []
        if l.tts == "kokoro" and not models.installed(models.ASSETS["voz_zh"], models_dir()):
            notas.append("O mandarim usa um pacote de vozes à parte (350 MB), baixado na próxima partida.")
        if not l.testado:
            notas.append("A voz deste idioma ainda não passou pela conferência automática: ouça antes de usar em evento.")
        self.aviso.setText(" ".join(notas))

    def _dev_changed(self) -> None:
        d = self._devs.get(self.dev.currentData() or "")
        _fill(self.ch, out_channel_options(d.n_out if d else 2), self.cfg.out_ch)

    def _ouvir(self, g: str) -> None:
        if self._play is None:
            return
        code = self.lang.currentData()
        sid = (self.vm if g == "M" else self.vf).currentData()
        self._play(AMOSTRA.get(code, AMOSTRA["en"]), code, sid, self.aviso.setText)

    def _save(self) -> None:
        c = self.cfg
        c.lang = self.lang.currentData()
        c.device = self.dev.currentData() or ""
        c.out_ch = self.ch.currentData() or "LR"
        c.voice_mode = self.mode.currentData()
        vm, vf = self.vm.currentData(), self.vf.currentData()
        c.voice_m = None if vm == voz_padrao(c.lang, "M") else vm
        c.voice_f = None if vf == voz_padrao(c.lang, "F") else vf
        self.accept()

    def _remove(self) -> None:
        self.removed = True
        self.accept()


class SettingsDialog(QDialog):
    def __init__(self, parent, cfg: AppConfig):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("Ajustes")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setVerticalSpacing(10)

        self.delay = QSlider(Qt.Horizontal)
        self.delay.setRange(15, 60)
        self.delay.setValue(int(round(cfg.delay_s * 10)))
        self.delay_lbl = QLabel("")
        self.delay.valueChanged.connect(self._sync)
        form.addRow("Atraso dos canais", self._row(self.delay, self.delay_lbl))
        d1 = QLabel("Tempo que o programa segura o áudio para descobrir o idioma antes de decidir quem recebe o "
                    "original. Menos que 2 s pode deixar escapar o começo de uma troca de idioma.")
        d1.setObjectName("small")
        d1.setWordWrap(True)
        form.addRow("", d1)

        self.pause = QSlider(Qt.Horizontal)
        self.pause.setRange(25, 100)
        self.pause.setValue(int(round(cfg.pause_s * 100)))
        self.pause_lbl = QLabel("")
        self.pause.valueChanged.connect(self._sync)
        form.addRow("Pausa que fecha a frase", self._row(self.pause, self.pause_lbl))
        d2 = QLabel("Pausa menor: a tradução sai mais cedo, em pedaços menores. Pausa maior: frases mais completas, "
                    "com mais atraso.")
        d2.setObjectName("small")
        d2.setWordWrap(True)
        form.addRow("", d2)

        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        self.extra: dict[str, QCheckBox] = {}
        dos_canais = set(cfg.langs())
        for i, code in enumerate(ORDEM):
            cb = QCheckBox(LANGS[code].nome_longo)
            if code in dos_canais:
                cb.setChecked(True)
                cb.setEnabled(False)
                cb.setToolTip("Já é idioma de um canal")
            else:
                cb.setChecked(code in cfg.extra_langs)
            self.extra[code] = cb
            grid.addWidget(cb, i // 3, i % 3)
        form.addRow("Idiomas que podem\nser falados", box)
        d3 = QLabel("Marque só o que pode aparecer no evento: quanto menos opções, mais certeira a detecção do idioma.")
        d3.setObjectName("small")
        d3.setWordWrap(True)
        form.addRow("", d3)

        self.mt = QComboBox()
        self.mt.addItem("Automático (placa NVIDIA se houver)", "auto")
        self.mt.addItem("Só o processador", "cpu")
        self.mt.addItem("Placa de vídeo via Vulkan (AMD/Intel)", "vulkan")
        self.mt.setCurrentIndex(max(0, self.mt.findData(cfg.mt_pref)))
        form.addRow("Motor de tradução", self.mt)

        self.match = QCheckBox("Igualar o volume da tradução ao da fala original")
        self.match.setChecked(cfg.match_level)
        form.addRow("", self.match)
        self.auto = QCheckBox("Começar a traduzir sozinho ao abrir o programa")
        self.auto.setChecked(cfg.auto_iniciar)
        form.addRow("", self.auto)
        self.asio = QCheckBox("Mostrar dispositivos ASIO (reabra o programa)")
        self.asio.setChecked(cfg.asio)
        form.addRow("", self.asio)
        lay.addLayout(form)

        row = QHBoxLayout()
        b1 = QPushButton("Abrir pasta de logs")
        b1.clicked.connect(lambda: abrir_pasta(logs_dir()))
        b2 = QPushButton("Abrir pasta de dados")
        b2.clicked.connect(lambda: abrir_pasta(data_dir()))
        row.addWidget(b1)
        row.addWidget(b2)
        row.addStretch(1)
        lay.addLayout(row)

        bb = QDialogButtonBox()
        bb.addButton("Salvar", QDialogButtonBox.AcceptRole)
        bb.addButton("Cancelar", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._sync()

    @staticmethod
    def _row(slider, label) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(slider, 1)
        label.setFixedWidth(56)
        h.addWidget(label)
        return w

    def _sync(self) -> None:
        self.delay_lbl.setText(f"{self.delay.value() / 10:.1f} s".replace(".", ","))
        self.pause_lbl.setText(f"{self.pause.value() / 100:.2f} s".replace(".", ","))

    def _save(self) -> None:
        c = self.cfg
        c.delay_s = self.delay.value() / 10
        c.pause_s = self.pause.value() / 100
        c.extra_langs = [code for code, cb in self.extra.items() if cb.isEnabled() and cb.isChecked()]
        c.mt_pref = self.mt.currentData()
        c.match_level = self.match.isChecked()
        c.auto_iniciar = self.auto.isChecked()
        c.asio = self.asio.isChecked()
        self.accept()


class _DlSignals(QObject):
    # Vai pronto para a tela, em texto e em milésimos. Tamanho em bytes não pode passar por aqui: o número inteiro
    # dos sinais do Qt só vai até 2.147.483.647 (2 GB), e o download tem 4 GB. Foi o defeito da 0.1.4.
    progress = Signal(str, str, int)
    done = Signal(object)


def _gb(n: float) -> str:
    return (f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB").replace(".", ",")


class Andamento:
    """Transforma bytes em (texto do item, texto geral com o tempo que falta, milésimos da barra)."""
    ETAPAS = {"baixando": "baixando", "conferindo": "conferindo o arquivo", "descompactando": "descompactando",
              "pronto": "pronto"}

    def __init__(self, relogio=time.monotonic):
        self._t = relogio
        self._amostras: list[tuple[float, int]] = []

    def __call__(self, nome: str, etapa: str, feito: int, total: int, geral: int, geral_total: int) -> tuple[str, str, int]:
        item = f"{nome}: {self.ETAPAS.get(etapa, etapa)}"
        if etapa == "baixando" and total:
            item += f" ({_gb(feito)} de {_gb(total)})"
        agora = self._t()
        if etapa == "baixando":
            self._amostras = [(t, g) for t, g in self._amostras if agora - t < 20] + [(agora, geral)]
        tudo = f"{_gb(geral)} de {_gb(geral_total)}"
        if len(self._amostras) > 1:
            (t0, g0), (t1, g1) = self._amostras[0], self._amostras[-1]
            if t1 - t0 >= 2 and g1 > g0:
                vel = (g1 - g0) / (t1 - t0)
                falta = max(0, geral_total - geral) / vel
                tudo += f"  ·  {vel / 1e6:.1f} MB/s".replace(".", ",")
                tudo += "  ·  falta menos de 1 minuto" if falta < 60 else f"  ·  faltam uns {int(round(falta / 60))} min"
        mil = int(1000 * geral / geral_total) if geral_total else 0
        return item, tudo, max(0, min(1000, mil))


class DownloadDialog(QDialog):
    """Baixa o que falta (modelos e motor de tradução), com barra de progresso e opção de cancelar."""

    def __init__(self, parent, assets: list, models_dir):
        super().__init__(parent)
        self.assets = assets
        self.models_dir = models_dir
        self.error: Exception | None = None
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._fechada = False
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        total = _gb(models.total_size(assets))
        if modelos_do_instalador() is not None:      # o instalador traz tudo: se falta, a instalação ficou pela metade
            self.setWindowTitle("Faltam arquivos do programa")
            t = QLabel("Esta instalação está incompleta. O certo é <b>instalar de novo</b> pelo TF-Traduz-Instalador.<br>"
                       f"Se preferir, dá para baixar aqui o que falta ({total}).")
        else:
            self.setWindowTitle("Preparar para uso offline")
            t = QLabel(f"O TF Traduz precisa baixar <b>{total}</b> uma única vez.<br>Depois disso ele funciona sem internet.")
        t.setWordWrap(True)
        lay.addWidget(t)
        lista = QLabel("<br>".join(f"• {a.nome} — " + f"{a.size / 1e6:,.0f}".replace(",", ".") + " MB" for a in assets))
        lista.setObjectName("small")
        lay.addWidget(lista)
        self.item = QLabel(" ")
        self.item.setWordWrap(True)
        lay.addWidget(self.item)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        lay.addWidget(self.bar)
        self.tudo = QLabel(" ")
        self.tudo.setObjectName("small")
        lay.addWidget(self.tudo)
        self.bb = QDialogButtonBox()
        self.go = self.bb.addButton("Baixar agora", QDialogButtonBox.AcceptRole)
        self.cancel = self.bb.addButton("Cancelar", QDialogButtonBox.RejectRole)
        self.go.clicked.connect(self._start)
        self.cancel.clicked.connect(self._on_cancel)
        lay.addWidget(self.bb)
        self.sig = _DlSignals()
        self.sig.progress.connect(self._on_progress)
        self.sig.done.connect(self._on_done)

    def _start(self) -> None:
        self.go.setEnabled(False)
        self.item.setText("Começando…")
        self._cancel.clear()
        andamento = Andamento()

        def work():
            try:
                models.install_all(self.assets, self.models_dir,
                                   lambda a, etapa, d, t, fg, tg: self.sig.progress.emit(*andamento(a.nome, etapa, d, t, fg, tg)),
                                   self._cancel)
                self.sig.done.emit(None)
            except Exception as e:  # noqa: BLE001
                self.sig.done.emit(e)

        self._thread = threading.Thread(target=work, daemon=True, name="download")
        self._thread.start()

    def _on_progress(self, item: str, tudo: str, mil: int) -> None:
        self.item.setText(item)
        self.tudo.setText(tudo)
        self.bar.setValue(mil)

    def _on_done(self, err) -> None:
        if self._fechada:                    # cancelou e a janela já fechou: o download só estava terminando de parar
            return
        if err is None:
            self.accept()
            return
        self.error = err
        if isinstance(err, models.Cancelled):
            self.reject()
            return
        log.error("download falhou: %s", texto_erro(err), exc_info=err)
        QMessageBox.warning(self, "Download", f"{texto_erro(err)}\n\nO que já foi baixado fica guardado: é só tentar de novo.")
        self.go.setEnabled(True)
        self.go.setText("Tentar de novo")

    def _on_cancel(self) -> None:
        self.reject()                        # fecha na hora; o que já foi baixado fica guardado para continuar depois

    def reject(self) -> None:
        self._cancel.set()
        self._fechada = True
        super().reject()
