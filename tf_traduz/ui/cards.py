"""Cartões da tela: o Original (entrada), um por idioma (saída) e o botão + de adicionar."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QVBoxLayout, QWidget)

from .. import audio_io
from ..config import AppConfig
from ..engine import BAFINHO_FAIXA, ChannelCfg
from ..langs import LANGS, nome
from . import style
from .widgets import Badge, LedLabel, Meter, elide

CARD_W = 264
BOTAO_W = 84            # Mudo e Bafinho com a mesma largura: os dois volumes ficam alinhados
EDITAR, REMOVER = "Editar", "Tirar"       # os dois botões pequenos do alto de cada idioma


def _combo_devices(combo: QComboBox, devs: list, atual: str, vazio: str) -> None:
    combo.blockSignals(True)
    combo.clear()
    combo.addItem(vazio, "")
    achou = not atual
    for d in devs:
        combo.addItem(d.label, d.label)
        if d.label == atual:
            achou = True
    if not achou:
        combo.addItem(f"Ausente: {atual}", atual)
    i = combo.findData(atual)
    combo.setCurrentIndex(max(0, i))
    combo.blockSignals(False)


def out_channel_options(n_out: int) -> list[tuple[str, str]]:
    ops = [("Estéreo (1+2)", "LR")]
    if n_out >= 2:
        ops += [("Só canal 1 (esquerdo)", "1"), ("Só canal 2 (direito)", "2")]
    for a in range(3, n_out, 2):
        ops.append((f"Canais {a}+{a + 1}", f"{a}-{a + 1}"))
    return ops


def in_channel_options(n_in: int) -> list[tuple[str, str]]:
    ops = []
    if n_in >= 2:
        ops.append(("Canais 1+2 somados", "1+2"))
    for a in range(1, min(n_in, 16) + 1):
        ops.append((f"Só canal {a}", str(a)))
    return ops or [("Canal 1", "1")]


def _fill(combo: QComboBox, ops: list[tuple[str, str]], atual: str) -> None:
    combo.blockSignals(True)
    combo.clear()
    for texto, valor in ops:
        combo.addItem(texto, valor)
    i = combo.findData(atual)
    combo.setCurrentIndex(i if i >= 0 else 0)
    combo.blockSignals(False)


DICA_OUVIR = ("Ouve este canal no fone ou na caixa do PC (escolha qual no alto da tela).\n"
              "Não muda nada no que sai para os cabos e funciona até com o canal no MUDO.")


def _botao_ouvir() -> QPushButton:
    b = QPushButton("Ouvir")
    b.setObjectName("ouvir")
    b.setCheckable(True)
    b.setFixedWidth(BOTAO_W)
    b.setToolTip(DICA_OUVIR)
    return b


def _linha_volume() -> tuple[QHBoxLayout, QSlider, QLabel, QPushButton]:
    """Volume, quantos dB e o botão MUDO: igual no Original e nos idiomas."""
    row = QHBoxLayout()
    vol = QSlider(Qt.Horizontal)
    vol.setRange(-30, 12)
    row.addWidget(vol, 1)
    lbl = QLabel("0 dB")
    lbl.setObjectName("small")
    lbl.setFixedWidth(44)
    lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    row.addWidget(lbl)
    mudo = QPushButton("Mudo")
    mudo.setObjectName("mute")
    mudo.setCheckable(True)
    mudo.setFixedWidth(BOTAO_W)
    row.addWidget(mudo)
    return row, vol, lbl, mudo


AVISO_CABO = "Nada tocando neste cabo. No vMix: Settings → Audio Outputs → escolha este cabo no bus do original."
AVISO_ENTRADA = "Nada chegando nesta entrada. Confira o cabo e o volume dela no Windows."
AVISO_BLOQUEIO = ("O Windows está bloqueando o som para os programas. Abra Configurações → Privacidade e segurança → "
                  "Microfone e ligue o acesso para apps da área de trabalho.")
TIPOS_TESTE = ("Áudio ou vídeo (*.wav *.mp3 *.m4a *.aac *.flac *.ogg *.wma *.mp4 *.mov *.mkv *.avi *.webm *.mts *.mpg);;"
               "Todos (*.*)")


class OriginalCard(QFrame):
    changed = Signal()                  # a entrada mudou
    rota = Signal()                     # mudou a saída do Original (dispositivo, volume ou mudo)
    ouvir = Signal(str, bool)           # botão OUVIR: (quem, ligado)

    def __init__(self, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setObjectName("cardOriginal")
        self.setFixedWidth(CARD_W)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(7)

        top = QHBoxLayout()
        t = QLabel("Original")
        t.setObjectName("big")
        top.addWidget(t)
        top.addStretch(1)
        self.sinal = LedLabel("sem sinal")
        top.addWidget(self.sinal)
        lay.addLayout(top)
        lay.addWidget(self._lbl("Entrada (o que os idiomas escutam)"))
        self.dev = QComboBox()
        self.dev.currentIndexChanged.connect(self._dev_changed)
        lay.addWidget(self.dev)
        self.ch = QComboBox()
        self.ch.currentIndexChanged.connect(self._ch_changed)
        lay.addWidget(self.ch)

        self.meter = Meter(height=12)
        lay.addWidget(self.meter)
        self.aviso = QLabel("")               # colado no medidor: é ali que a pessoa olha quando o som não chega
        self.aviso.setObjectName("aviso")
        self.err = QLabel("")
        self.err.setObjectName("error")
        for l in (self.aviso, self.err):
            l.setWordWrap(True)
            l.setVisible(False)
            lay.addWidget(l)

        lay.addSpacing(2)
        so = self._lbl("Saída (leva o original para outro cabo)")
        so.setToolTip("O original passa direto e em estéreo, sem o atraso dos idiomas,\n"
                      "desde que o programa abre: não depende de Iniciar.")
        lay.addWidget(so)
        self.out_dev = QComboBox()
        self.out_dev.currentIndexChanged.connect(self._saida_mudou)
        lay.addWidget(self.out_dev)
        self.out_ch = QComboBox()
        self.out_ch.currentIndexChanged.connect(self._canais_da_saida)
        lay.addWidget(self.out_ch)
        vrow, self.vol, self.vol_lbl, self.mute = _linha_volume()
        self.vol.setValue(int(round(cfg.orig_db)))
        self.vol_lbl.setText(f"{int(round(cfg.orig_db)):+d} dB")
        self.mute.setChecked(cfg.orig_mudo)
        self.vol.valueChanged.connect(self._vol_changed)
        self.mute.toggled.connect(self._mute_changed)
        lay.addLayout(vrow)
        self.err_saida = QLabel("")
        self.err_saida.setObjectName("error")
        self.err_saida.setWordWrap(True)
        self.err_saida.setVisible(False)
        lay.addWidget(self.err_saida)
        orow = QHBoxLayout()
        self.b_ouvir = _botao_ouvir()
        self.b_ouvir.toggled.connect(lambda on: self.ouvir.emit("original", on))
        orow.addWidget(self.b_ouvir)
        orow.addStretch(1)
        lay.addLayout(orow)

        lay.addSpacing(4)
        lay.addWidget(self._lbl("Idioma falado agora"))
        self.lang = QLabel("—")
        self.lang.setObjectName("big")
        lay.addWidget(self.lang)
        self.gender = QLabel(" ")
        self.gender.setObjectName("muted")
        lay.addWidget(self.gender)

        self.text = QLabel("")
        self.text.setObjectName("text")
        self.text.setWordWrap(True)
        self.text.setMinimumHeight(48)
        self.text.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        lay.addWidget(self.text)
        lay.addStretch(1)

        self.file_lbl = QLabel("")
        self.file_lbl.setObjectName("small")
        self.file_lbl.setWordWrap(True)
        lay.addWidget(self.file_lbl)
        row = QHBoxLayout()
        self.file_btn = QPushButton("Testar com arquivo…")
        self.file_btn.setToolTip("Toca uma gravação (áudio ou vídeo) como se fosse a entrada, para ouvir o resultado.\n"
                                 "Usa no máximo os primeiros 20 minutos.")
        self.file_btn.clicked.connect(self._pick_file)
        row.addWidget(self.file_btn, 1)
        self.file_clear = QPushButton("Tirar")
        self.file_clear.setObjectName("icon")
        self.file_clear.setToolTip("Voltar a usar a entrada de áudio")
        self.file_clear.clicked.connect(self._clear_file)
        row.addWidget(self.file_clear)
        lay.addLayout(row)
        self._sync_file()

    @staticmethod
    def _lbl(t: str) -> QLabel:
        l = QLabel(t)
        l.setObjectName("small")
        return l

    def reload_devices(self, devs: list, saidas: list) -> None:
        self._devs = {d.label: d for d in devs}
        self._saidas = {d.label: d for d in saidas}
        _combo_devices(self.dev, devs, self.cfg.input_device, "— escolha a entrada —")
        self._reload_ch()
        _combo_devices(self.out_dev, saidas, self.cfg.orig_device, "— sem saída —")
        self._reload_out_ch()

    # ---- a saída do Original
    def _reload_out_ch(self) -> None:
        d = getattr(self, "_saidas", {}).get(self.cfg.orig_device)
        _fill(self.out_ch, out_channel_options(d.n_out if d else 2), self.cfg.orig_ch)

    def _saida_mudou(self) -> None:
        self.cfg.orig_device = self.out_dev.currentData() or ""
        self._reload_out_ch()
        self.cfg.orig_ch = self.out_ch.currentData() or "LR"
        self.rota.emit()

    def _canais_da_saida(self) -> None:
        self.cfg.orig_ch = self.out_ch.currentData() or "LR"
        self.rota.emit()

    def _vol_changed(self, v: int) -> None:
        self.cfg.orig_db = float(v)
        self.vol_lbl.setText(f"{v:+d} dB")
        self.rota.emit()

    def _mute_changed(self, on: bool) -> None:
        self.cfg.orig_mudo = bool(on)
        self.rota.emit()

    # ---- a entrada
    def _reload_ch(self) -> None:
        d = getattr(self, "_devs", {}).get(self.cfg.input_device)
        _fill(self.ch, in_channel_options(d.n_in if d else 2), self.cfg.input_ch)

    def _dev_changed(self) -> None:
        self.cfg.input_device = self.dev.currentData() or ""
        self._reload_ch()
        self.cfg.input_ch = self.ch.currentData() or "1"
        self.changed.emit()

    def _ch_changed(self) -> None:
        self.cfg.input_ch = self.ch.currentData() or "1"
        self.changed.emit()

    def _pick_file(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Gravação para teste", "", TIPOS_TESTE)
        if f:
            self.cfg.input_file = f
            self._sync_file()
            self.changed.emit()

    def _clear_file(self) -> None:
        self.cfg.input_file = ""
        self._sync_file()
        self.changed.emit()

    def _sync_file(self) -> None:
        tem = bool(self.cfg.input_file)
        self.file_lbl.setText(f"Teste com arquivo: {os.path.basename(self.cfg.input_file)}" if tem else "")
        self.file_lbl.setVisible(tem)
        self.file_clear.setVisible(tem)
        self.dev.setEnabled(not tem)
        self.ch.setEnabled(not tem)

    def set_locked(self, locked: bool) -> None:
        tem = bool(self.cfg.input_file)
        self.dev.setEnabled(not locked and not tem)
        self.ch.setEnabled(not locked and not tem)
        self.file_btn.setEnabled(not locked)
        self.file_clear.setEnabled(not locked)

    def tick(self, snap: dict, dt: float) -> None:
        lvl = snap.get("in_level", 0.0)       # vale também com o programa parado: ele escuta desde que abre
        self.meter.feed(lvl, dt)
        if lvl > 0.003:                       # a luz segura 1,2 s para não piscar nas pausas entre palavras
            self._sinal_ate = time.monotonic() + 1.2
        tem_sinal = time.monotonic() < getattr(self, "_sinal_ate", 0.0)
        self.sinal.set_on(tem_sinal, "com sinal" if tem_sinal else "sem sinal")
        mudo = snap.get("silencio_s", 0.0) > 5.0
        if mudo != self.aviso.isVisibleTo(self):
            d = getattr(self, "_devs", {}).get(self.cfg.input_device)
            self.aviso.setText(AVISO_BLOQUEIO if audio_io.microfone_bloqueado() else
                               AVISO_CABO if d is not None and d.is_vac else AVISO_ENTRADA)
            self.aviso.setVisible(mudo)
        lang = snap.get("lang")
        self.lang.setText(nome(lang) if lang else "—")
        self.lang.setStyleSheet(f"color: {style.GREEN if lang else style.MUTED};")
        g = snap.get("gender")
        self.gender.setText({"M": "Voz masculina", "F": "Voz feminina"}.get(g, " "))
        self.text.setText(elide(snap.get("text", ""), 150))
        self.err.setText(snap.get("in_err", ""))
        self.err.setVisible(bool(snap.get("in_err")))
        self.err_saida.setText(snap.get("rota_err", ""))
        self.err_saida.setVisible(bool(snap.get("rota_err")))


class ChannelCard(QFrame):
    changed = Signal(str)
    edit = Signal(str)
    remove = Signal(str)
    ouvir = Signal(str, bool)           # botão OUVIR: (id do canal, ligado)

    def __init__(self, cfg: ChannelCfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setObjectName("card")
        self.setFixedWidth(CARD_W)
        self._spoken = None
        faixa = QHBoxLayout(self)             # como a régua de uma mesa: os controles e, na borda, o medidor em pé
        faixa.setContentsMargins(14, 10, 0, 12)
        faixa.setSpacing(12)
        lay = QVBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)
        faixa.addLayout(lay, 1)

        top = QHBoxLayout()
        top.setSpacing(2)
        self.pill = QLabel("")                # a sigla do idioma, grande: é por ela que se acha o canal de longe
        self.pill.setObjectName("pill")
        top.addWidget(self.pill, 1)
        b_edit = QPushButton(EDITAR)
        b_edit.setObjectName("icon")
        b_edit.setToolTip("Voz e saída deste idioma")
        b_edit.clicked.connect(lambda: self.edit.emit(self.cfg.id))
        top.addWidget(b_edit, 0, Qt.AlignTop)
        b_del = QPushButton(REMOVER)
        b_del.setObjectName("icon")
        b_del.setToolTip("Tirar este idioma da tela")
        b_del.clicked.connect(lambda: self.remove.emit(self.cfg.id))
        top.addWidget(b_del, 0, Qt.AlignTop)
        lay.addLayout(top)
        self.title = QLabel("")
        self.title.setObjectName("cardTitle")
        lay.addWidget(self.title)

        self.spoken = LedLabel("Sendo falado agora", style.GREEN, self)
        self.spoken.hide()                    # quem mostra é o friso verde no alto da faixa
        row = QHBoxLayout()
        row.setSpacing(8)
        self.feed = LedLabel("Recebendo o original", style.GREEN)
        row.addWidget(self.feed, 1)
        self.feed_meter = Meter(height=6)
        self.feed_meter.setFixedWidth(64)
        row.addWidget(self.feed_meter)
        lay.addLayout(row)

        self.badge = Badge()
        lay.addWidget(self.badge)

        lbl = QLabel("Saída")
        lbl.setObjectName("small")
        lay.addWidget(lbl)
        self.dev = QComboBox()
        self.dev.currentIndexChanged.connect(self._dev_changed)
        lay.addWidget(self.dev)
        self.ch = QComboBox()
        self.ch.currentIndexChanged.connect(self._ch_changed)
        lay.addWidget(self.ch)

        self.meter = Meter(height=9, vertical=True)
        faixa.addWidget(self.meter)

        vrow, self.vol, self.vol_lbl, self.mute = _linha_volume()
        self.vol.valueChanged.connect(self._vol_changed)
        self.mute.toggled.connect(self._mute_changed)
        lay.addLayout(vrow)

        brow = QHBoxLayout()
        self.bed = QSlider(Qt.Horizontal)
        self.bed.setRange(*BAFINHO_FAIXA)
        self.bed.setToolTip("Volume do bafinho. 0 dB é o original em volume normal.")
        self.bed.valueChanged.connect(self._bed_changed)
        brow.addWidget(self.bed, 1)
        self.bed_lbl = QLabel("")
        self.bed_lbl.setObjectName("small")
        self.bed_lbl.setFixedWidth(44)
        self.bed_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        brow.addWidget(self.bed_lbl)
        self.bed_on = QPushButton("Bafinho")
        self.bed_on.setObjectName("bafo")
        self.bed_on.setCheckable(True)
        self.bed_on.setFixedWidth(BOTAO_W)
        self.bed_on.setToolTip("Deixa o original baixinho por baixo da tradução, fazendo a base.\n"
                               "Liga, desliga e muda de volume no ar, sem estalo.")
        self.bed_on.toggled.connect(self._bed_toggled)
        brow.addWidget(self.bed_on)
        lay.addLayout(brow)

        self.force = QPushButton("Forçar original")
        self.force.setObjectName("toggle")
        self.force.setCheckable(True)
        self.force.setToolTip("Botão de pânico: este canal passa o áudio original direto, sem tradução, até você soltar.")
        self.force.toggled.connect(self._force_changed)
        frow = QHBoxLayout()
        self.b_ouvir = _botao_ouvir()
        self.b_ouvir.toggled.connect(lambda on: self.ouvir.emit(self.cfg.id, on))
        frow.addWidget(self.b_ouvir)
        frow.addWidget(self.force, 1)
        lay.addLayout(frow)

        self.text = QLabel("")
        self.text.setObjectName("text")
        self.text.setWordWrap(True)
        self.text.setMinimumHeight(54)
        self.text.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        lay.addWidget(self.text)
        lay.addStretch(1)
        self.info = QLabel("")
        self.info.setObjectName("small")
        lay.addWidget(self.info)
        self.err = QLabel("")
        self.err.setObjectName("error")
        self.err.setWordWrap(True)
        lay.addWidget(self.err)
        self.sync_from_cfg()

    def sync_from_cfg(self) -> None:
        lang = LANGS.get(self.cfg.lang)
        self.pill.setText(lang.sigla if lang else "??")
        self.title.setText(lang.nome if lang else self.cfg.lang)
        for w, v in ((self.vol, self.cfg.volume_db), (self.bed, self.cfg.bed_db)):
            w.blockSignals(True)
            w.setValue(int(round(v)))
            w.blockSignals(False)
        self.vol_lbl.setText(f"{int(round(self.cfg.volume_db)):+d} dB")
        for b, v in ((self.mute, self.cfg.mute), (self.force, self.cfg.force_original), (self.bed_on, self.cfg.bed_on)):
            b.blockSignals(True)
            b.setChecked(bool(v))
            b.blockSignals(False)
        self._bed_visual()

    def reload_devices(self, devs: list) -> None:
        self._devs = {d.label: d for d in devs}
        _combo_devices(self.dev, devs, self.cfg.device, "— sem saída —")
        self._reload_ch()

    def _reload_ch(self) -> None:
        d = getattr(self, "_devs", {}).get(self.cfg.device)
        _fill(self.ch, out_channel_options(d.n_out if d else 2), self.cfg.out_ch)

    def _dev_changed(self) -> None:
        self.cfg.device = self.dev.currentData() or ""
        self._reload_ch()
        self.cfg.out_ch = self.ch.currentData() or "LR"
        self.changed.emit(self.cfg.id)

    def _ch_changed(self) -> None:
        self.cfg.out_ch = self.ch.currentData() or "LR"
        self.changed.emit(self.cfg.id)

    def _vol_changed(self, v: int) -> None:
        self.cfg.volume_db = float(v)
        self.vol_lbl.setText(f"{v:+d} dB")
        self.changed.emit(self.cfg.id)

    def _mute_changed(self, on: bool) -> None:
        self.cfg.mute = bool(on)
        self.changed.emit(self.cfg.id)

    def _bed_visual(self) -> None:
        self.bed_lbl.setText(f"{self.bed.value()} dB")
        self.bed.setProperty("apagado", "false" if self.cfg.bed_on else "true")
        self.bed.style().unpolish(self.bed)
        self.bed.style().polish(self.bed)

    def _bed_changed(self, v: int) -> None:
        self.cfg.bed_db = float(v)           # dá para acertar o volume antes de ligar
        self.bed_lbl.setText(f"{v} dB")
        self.changed.emit(self.cfg.id)

    def _bed_toggled(self, on: bool) -> None:
        self.cfg.bed_on = bool(on)
        self._bed_visual()
        self.changed.emit(self.cfg.id)

    def _force_changed(self, on: bool) -> None:
        self.cfg.force_original = bool(on)
        self.changed.emit(self.cfg.id)

    def tick(self, snap: dict, ch: dict | None, dt: float) -> None:
        running = bool(snap.get("running"))
        in_lvl = snap.get("in_level", 0.0)    # o Original já chega aqui antes do INICIAR
        self.feed_meter.feed(in_lvl, dt)
        if in_lvl > 0.003:
            self._sinal_ate = time.monotonic() + 1.2
        self.feed.set_on(time.monotonic() < getattr(self, "_sinal_ate", 0.0))
        spoken = bool(running and ch and ch.get("spoken"))
        self.spoken.set_on(spoken)
        if spoken != self._spoken:
            self._spoken = spoken
            self.setProperty("spoken", "true" if spoken else "false")
            self.style().unpolish(self)
            self.style().polish(self)
        if not running or ch is None:
            self.badge.set_state("parado")
            self.meter.feed(0.0, dt)
            self.info.setText("")
        else:
            self.badge.set_state(ch.get("mode", "livre"))
            self.meter.feed(ch.get("level", 0.0), dt)
            lag = ch.get("lag", 0.0)
            partes = [f"atraso {lag:.1f} s".replace(".", ",")] if lag > 0.05 else []
            if ch.get("n_perdidas"):
                n = ch["n_perdidas"]
                partes.append(f"{n} frase{'s' if n > 1 else ''} pulada{'s' if n > 1 else ''}")
            self.info.setText("  ·  ".join(partes))
            self.text.setText(elide(ch.get("text", ""), 150))
        e = (snap.get("out_err") or {}).get(self.cfg.id, "")
        self.err.setText(e)
        self.err.setVisible(bool(e))


class AddCard(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(150)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        b = QPushButton("Adicionar idioma")
        b.setObjectName("add")
        b.setMinimumHeight(220)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(self.clicked.emit)
        lay.addWidget(b)
        lay.addStretch(1)
