"""As faixas da tela: o Original (entrada), uma por idioma (saída) e o botão de adicionar.

Cada faixa tem três partes: quem é (à esquerda), a esteira com a fala passando (no meio) e os botões do ao vivo (à direita). O
que se acerta uma vez só (cabo, canais, volumes, bafinho) fica na gaveta de baixo, aberta pelo botão Ajustar."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QSlider, QVBoxLayout, QWidget)

from .. import audio_io
from ..config import AppConfig
from ..engine import BAFINHO_FAIXA, ChannelCfg
from ..langs import LANGS, nome
from . import style
from .widgets import Badge, Esteira, LedLabel, Luz, Meter, elide

LADO_W = 216            # a coluna de quem é: igual em todas as faixas, para as esteiras começarem no mesmo lugar
CTRL_W = 292            # e a dos botões, para terminarem no mesmo lugar
BOTAO_W = 78
EDITAR, REMOVER, AJUSTAR = "Editar", "Tirar", "Ajustar"       # os botões pequenos de cada faixa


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


def _volume() -> tuple[QSlider, QLabel, QPushButton]:
    """Volume, quantos dB e o botão Mudo: igual no Original e nos idiomas."""
    vol = QSlider(Qt.Horizontal)
    vol.setRange(-30, 12)
    lbl = QLabel("0 dB")
    lbl.setObjectName("small")
    lbl.setFixedWidth(42)
    lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    mudo = QPushButton("Mudo")
    mudo.setObjectName("mute")
    mudo.setCheckable(True)
    mudo.setFixedWidth(BOTAO_W)
    return vol, lbl, mudo


def _caixa() -> QComboBox:
    """Caixa de escolha que encolhe com a janela: nome de cabo comprido não empurra os botões para fora da tela."""
    c = QComboBox()
    c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(8)
    return c


def _rotulo(t: str) -> QLabel:
    l = QLabel(t)
    l.setObjectName("rotulo")
    return l


def _pequeno(texto: str, dica: str = "", marca: bool = False) -> QPushButton:
    b = QPushButton(texto)
    b.setObjectName("icon")
    b.setCheckable(marca)
    b.setCursor(Qt.PointingHandCursor)
    if dica:
        b.setToolTip(dica)
    return b


class _Faixa(QFrame):
    """O esqueleto de uma faixa: luz, quem é, esteira com medidor, botões e a gaveta de ajustes."""

    def _monta(self, cor: str, regua: bool):
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)      # a faixa tem a altura do que há nela, nem mais
        fora = QVBoxLayout(self)
        fora.setContentsMargins(0, 0, 0, 0)
        fora.setSpacing(0)
        linha = QHBoxLayout()
        linha.setContentsMargins(0, 0, 18, 0)
        linha.setSpacing(0)
        self.luz = Luz(cor)
        linha.addWidget(self.luz)
        lado = QWidget()
        lado.setFixedWidth(LADO_W - self.luz.width())
        quem = QVBoxLayout(lado)
        quem.setContentsMargins(0, 13, 10, 12)
        quem.setSpacing(2)
        linha.addWidget(lado)
        meio = QVBoxLayout()
        meio.setContentsMargins(0, 12, 0, 10)
        meio.setSpacing(5)
        fita = QHBoxLayout()
        fita.setSpacing(3)
        self.esteira = Esteira(cor, regua)
        fita.addWidget(self.esteira, 1)
        self.meter = Meter(height=4, vertical=True, cor=cor)       # a cabeça da esteira: o nível de agora, com régua em dB
        self.meter.setFixedHeight(Esteira.ALTO)
        fita.addWidget(self.meter, 0, Qt.AlignTop)
        meio.addLayout(fita)
        linha.addLayout(meio, 1)
        linha.addSpacing(18)
        dir_ = QWidget()
        dir_.setFixedWidth(CTRL_W)
        botoes = QVBoxLayout(dir_)
        botoes.setContentsMargins(0, 13, 0, 10)
        botoes.setSpacing(6)
        linha.addWidget(dir_)
        fora.addLayout(linha, 1)
        self.gaveta = QFrame()
        self.gaveta.setObjectName("gaveta")
        fora.addWidget(self.gaveta)
        self.b_ajustar = _pequeno(AJUSTAR, "Cabo, canais e volumes desta faixa", marca=True)
        self.b_ajustar.toggled.connect(self._abre_gaveta)
        return quem, meio, botoes

    def _abre_gaveta(self, aberta: bool) -> None:
        self.gaveta.setVisible(aberta)
        self.b_ajustar.blockSignals(True)
        self.b_ajustar.setChecked(aberta)
        self.b_ajustar.blockSignals(False)
        self.b_ajustar.setText(f"{AJUSTAR} ▴" if aberta else f"{AJUSTAR} ▾")


AVISO_CABO = "Nada tocando neste cabo. No vMix: Settings → Audio Outputs → escolha este cabo no bus do original."
AVISO_ENTRADA = "Nada chegando nesta entrada. Confira o cabo e o volume dela no Windows."
AVISO_BLOQUEIO = ("O Windows está bloqueando o som para os programas. Abra Configurações → Privacidade e segurança → "
                  "Microfone e ligue o acesso para apps da área de trabalho.")
TIPOS_TESTE = ("Áudio ou vídeo (*.wav *.mp3 *.m4a *.aac *.flac *.ogg *.wma *.mp4 *.mov *.mkv *.avi *.webm *.mts *.mpg);;"
               "Todos (*.*)")


class OriginalCard(_Faixa):
    changed = Signal()                  # a entrada mudou
    rota = Signal()                     # mudou a saída do Original (dispositivo, volume ou mudo)
    ouvir = Signal(str, bool)           # botão OUVIR: (quem, ligado)

    def __init__(self, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setObjectName("cardOriginal")
        quem, meio, botoes = self._monta(style.TEXT, regua=True)

        t = QLabel("Original")
        t.setObjectName("big")
        quem.addWidget(t)
        self.sinal = LedLabel("sem sinal")
        self.sinal.label.setObjectName("small")
        quem.addWidget(self.sinal)
        quem.addStretch(1)
        quem.addWidget(_rotulo("Idioma falado agora"))
        fal = QHBoxLayout()
        fal.setSpacing(8)
        self.lang = QLabel("—")
        self.lang.setObjectName("falado")
        fal.addWidget(self.lang)
        self.gender = QLabel(" ")
        self.gender.setObjectName("rotulo")
        fal.addWidget(self.gender, 1, Qt.AlignBottom)
        quem.addLayout(fal)

        self.text = QLabel("")
        self.text.setObjectName("text")
        self.text.setWordWrap(True)
        self.text.setFixedHeight(34)
        self.text.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        meio.addWidget(self.text)
        self.aviso = QLabel("")               # junto da esteira: é ali que a pessoa olha quando o som não chega
        self.aviso.setObjectName("aviso")
        self.err = QLabel("")
        self.err.setObjectName("error")
        self.err_saida = QLabel("")
        self.err_saida.setObjectName("error")
        for l in (self.aviso, self.err, self.err_saida):
            l.setWordWrap(True)
            l.setVisible(False)
            meio.addWidget(l)

        self.vol, self.vol_lbl, self.mute = _volume()
        self.mute.setToolTip("Cala a saída do Original (o cabo escolhido em Ajustar). Os idiomas continuam ouvindo.")
        linha = QHBoxLayout()
        linha.setSpacing(6)
        self.b_ouvir = _botao_ouvir()
        self.b_ouvir.toggled.connect(lambda on: self.ouvir.emit("original", on))
        linha.addWidget(self.b_ouvir)
        linha.addWidget(self.mute)
        linha.addStretch(1)
        botoes.addLayout(linha)
        botoes.addStretch(1)
        linha = QHBoxLayout()
        linha.setSpacing(0)
        self.rota_lbl = QLabel("")
        self.rota_lbl.setObjectName("rotulo")
        linha.addWidget(self.rota_lbl, 1)
        linha.addWidget(self.b_ajustar)
        botoes.addLayout(linha)

        # a gaveta: o que se acerta uma vez
        g = QGridLayout(self.gaveta)
        g.setContentsMargins(self.luz.width(), 10, 18, 12)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(7)
        g.addWidget(_rotulo("Entrada"), 0, 0)
        self.dev = _caixa()
        self.dev.setToolTip("O que os idiomas escutam")
        self.dev.currentIndexChanged.connect(self._dev_changed)
        g.addWidget(self.dev, 0, 1)
        self.ch = _caixa()
        self.ch.currentIndexChanged.connect(self._ch_changed)
        g.addWidget(self.ch, 0, 2)
        self.file_btn = QPushButton("Testar com arquivo…")
        self.file_btn.setToolTip("Toca uma gravação (áudio ou vídeo) como se fosse a entrada, para ouvir o resultado.\n"
                                 "Usa no máximo os primeiros 20 minutos.")
        self.file_btn.clicked.connect(self._pick_file)
        g.addWidget(self.file_btn, 0, 3)
        self.file_clear = _pequeno("Tirar", "Voltar a usar a entrada de áudio")
        self.file_clear.clicked.connect(self._clear_file)
        g.addWidget(self.file_clear, 0, 4)
        so = _rotulo("Saída")
        dica = ("Leva o original para outro cabo. Ele passa direto e em estéreo, sem o atraso dos idiomas,\n"
                "desde que o programa abre: não depende de Iniciar.")
        so.setToolTip(dica)
        g.addWidget(so, 1, 0)
        self.out_dev = _caixa()
        self.out_dev.setToolTip(dica)
        self.out_dev.currentIndexChanged.connect(self._saida_mudou)
        g.addWidget(self.out_dev, 1, 1)
        self.out_ch = _caixa()
        self.out_ch.currentIndexChanged.connect(self._canais_da_saida)
        g.addWidget(self.out_ch, 1, 2)
        v = QHBoxLayout()
        v.setSpacing(6)
        v.addWidget(self.vol, 1)
        v.addWidget(self.vol_lbl)
        g.addLayout(v, 1, 3, 1, 2)
        self.file_lbl = QLabel("")
        self.file_lbl.setObjectName("small")
        g.addWidget(self.file_lbl, 2, 1, 1, 4)
        g.setColumnMinimumWidth(0, LADO_W - self.luz.width() - 8)
        g.setColumnStretch(1, 3)
        g.setColumnStretch(2, 2)
        g.setColumnMinimumWidth(3, 190)

        self.vol.setValue(int(round(cfg.orig_db)))
        self.vol_lbl.setText(f"{int(round(cfg.orig_db)):+d} dB")
        self.mute.setChecked(cfg.orig_mudo)
        self.vol.valueChanged.connect(self._vol_changed)
        self.mute.toggled.connect(self._mute_changed)
        self._sync_file()
        self._abre_gaveta(not (cfg.input_device or cfg.input_file))      # sem entrada escolhida, a gaveta já vem aberta
        self._resumo()

    def _resumo(self) -> None:
        """Em uma linha, de onde vem e para onde vai: dá para conferir a ligação sem abrir a gaveta."""
        de = os.path.basename(self.cfg.input_file) if self.cfg.input_file else self.cfg.input_device
        self.rota_lbl.setText(elide(de or "escolha a entrada", 26))
        self.rota_lbl.setToolTip(f"Entrada: {de or '—'}\nSaída: {self.cfg.orig_device or '—'}")

    def reload_devices(self, devs: list, saidas: list) -> None:
        self._devs = {d.label: d for d in devs}
        self._saidas = {d.label: d for d in saidas}
        _combo_devices(self.dev, devs, self.cfg.input_device, "— escolha a entrada —")
        self._reload_ch()
        _combo_devices(self.out_dev, saidas, self.cfg.orig_device, "— sem saída —")
        self._reload_out_ch()
        self._resumo()

    # ---- a saída do Original
    def _reload_out_ch(self) -> None:
        d = getattr(self, "_saidas", {}).get(self.cfg.orig_device)
        _fill(self.out_ch, out_channel_options(d.n_out if d else 2), self.cfg.orig_ch)

    def _saida_mudou(self) -> None:
        self.cfg.orig_device = self.out_dev.currentData() or ""
        self._reload_out_ch()
        self.cfg.orig_ch = self.out_ch.currentData() or "LR"
        self._resumo()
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
        self._resumo()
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
        self._resumo()

    def set_locked(self, locked: bool) -> None:
        tem = bool(self.cfg.input_file)
        self.dev.setEnabled(not locked and not tem)
        self.ch.setEnabled(not locked and not tem)
        self.file_btn.setEnabled(not locked)
        self.file_clear.setEnabled(not locked)

    def tick(self, snap: dict, dt: float) -> None:
        lvl = snap.get("in_level", 0.0)       # vale também com o programa parado: ele escuta desde que abre
        self.meter.feed(lvl, dt)
        self.esteira.feed(lvl, True, dt)
        self.luz.feed(lvl, dt)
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
        if lang != getattr(self, "_falado", ""):
            self._falado = lang
            self.lang.setStyleSheet(f"color: {style.cor_do_idioma(lang) if lang else style.MUTED};")
        g = snap.get("gender")
        self.gender.setText({"M": "Voz masculina", "F": "Voz feminina"}.get(g, " "))
        self.text.setText(elide(snap.get("text", ""), 190))
        self.err.setText(snap.get("in_err", ""))
        self.err.setVisible(bool(snap.get("in_err")))
        self.err_saida.setText(snap.get("rota_err", ""))
        self.err_saida.setVisible(bool(snap.get("rota_err")))


class ChannelCard(_Faixa):
    changed = Signal(str)
    edit = Signal(str)
    remove = Signal(str)
    ouvir = Signal(str, bool)           # botão OUVIR: (id do canal, ligado)

    def __init__(self, cfg: ChannelCfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setObjectName("card")
        self._spoken = None
        self._cor = style.cor_do_idioma(cfg.lang)
        quem, meio, botoes = self._monta(self._cor, regua=False)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.pill = QLabel("")                # a sigla, na cor do idioma
        self.pill.setObjectName("pill")
        top.addWidget(self.pill)
        self.spoken = LedLabel("Falado agora", style.GREEN)
        self.spoken.label.setObjectName("small")
        self.spoken.hide()
        top.addWidget(self.spoken)
        top.addStretch(1)
        quem.addLayout(top)
        self.title = QLabel("")               # o nome do idioma, grande e leve: é por ele que se acha a faixa
        self.title.setObjectName("cardTitle")
        quem.addWidget(self.title)
        est = QHBoxLayout()
        est.setSpacing(8)
        self.badge = Badge(cor=self._cor)
        est.addWidget(self.badge)
        self.info = QLabel("")
        self.info.setObjectName("small")
        est.addWidget(self.info, 1)
        quem.addLayout(est)
        quem.addStretch(1)
        self.feed = LedLabel("Recebendo o original", style.GREEN)
        self.feed.label.setObjectName("rotulo")
        quem.addWidget(self.feed)
        self.puladas = QLabel("")             # frase pulada chama o olho: âmbar, no lugar da linha de cima
        self.puladas.setObjectName("aviso")
        self.puladas.hide()
        quem.addWidget(self.puladas)

        self.text = QLabel("")
        self.text.setObjectName("text")
        self.text.setWordWrap(True)
        self.text.setFixedHeight(34)
        self.text.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        meio.addWidget(self.text)
        self.err = QLabel("")
        self.err.setObjectName("error")
        self.err.setWordWrap(True)
        self.err.setVisible(False)
        meio.addWidget(self.err)

        self.vol, self.vol_lbl, self.mute = _volume()
        self.vol.valueChanged.connect(self._vol_changed)
        self.mute.toggled.connect(self._mute_changed)
        self.force = QPushButton("Forçar original")
        self.force.setObjectName("toggle")
        self.force.setCheckable(True)
        self.force.setToolTip("Botão de pânico: este canal passa o áudio original direto, sem tradução, até você soltar.")
        self.force.toggled.connect(self._force_changed)
        linha = QHBoxLayout()
        linha.setSpacing(6)
        self.b_ouvir = _botao_ouvir()
        self.b_ouvir.toggled.connect(lambda on: self.ouvir.emit(self.cfg.id, on))
        linha.addWidget(self.b_ouvir)
        linha.addWidget(self.mute)
        linha.addWidget(self.force, 1)
        botoes.addLayout(linha)
        botoes.addStretch(1)
        linha = QHBoxLayout()
        linha.setSpacing(0)
        self.rota_lbl = QLabel("")
        self.rota_lbl.setObjectName("rotulo")
        linha.addWidget(self.rota_lbl, 1)
        linha.addWidget(self.b_ajustar)
        b_edit = _pequeno(EDITAR, "Idioma e vozes desta faixa")
        b_edit.clicked.connect(lambda: self.edit.emit(self.cfg.id))
        linha.addWidget(b_edit)
        b_del = _pequeno(REMOVER, "Tirar este idioma da tela")
        b_del.clicked.connect(lambda: self.remove.emit(self.cfg.id))
        linha.addWidget(b_del)
        botoes.addLayout(linha)

        # a gaveta: o que se acerta uma vez
        g = QGridLayout(self.gaveta)
        g.setContentsMargins(self.luz.width(), 10, 18, 12)
        g.setHorizontalSpacing(8)
        g.addWidget(_rotulo("Saída"), 0, 0)
        self.dev = _caixa()
        self.dev.currentIndexChanged.connect(self._dev_changed)
        g.addWidget(self.dev, 0, 1)
        self.ch = _caixa()
        self.ch.currentIndexChanged.connect(self._ch_changed)
        g.addWidget(self.ch, 0, 2)
        g.addWidget(_rotulo("Volume"), 0, 3)
        self.vol.setFixedWidth(100)
        g.addWidget(self.vol, 0, 4)
        g.addWidget(self.vol_lbl, 0, 5)
        self.bed_on = QPushButton("Bafinho")
        self.bed_on.setObjectName("bafo")
        self.bed_on.setCheckable(True)
        self.bed_on.setFixedWidth(BOTAO_W)
        self.bed_on.setToolTip("Deixa o original baixinho por baixo da tradução, fazendo a base.\n"
                               "Liga, desliga e muda de volume no ar, sem estalo.")
        self.bed_on.toggled.connect(self._bed_toggled)
        g.addWidget(self.bed_on, 0, 6)
        self.bed = QSlider(Qt.Horizontal)
        self.bed.setRange(*BAFINHO_FAIXA)
        self.bed.setFixedWidth(84)
        self.bed.setToolTip("Volume do bafinho. 0 dB é o original em volume normal.")
        self.bed.valueChanged.connect(self._bed_changed)
        g.addWidget(self.bed, 0, 7)
        self.bed_lbl = QLabel("")
        self.bed_lbl.setObjectName("small")
        self.bed_lbl.setFixedWidth(42)
        self.bed_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        g.addWidget(self.bed_lbl, 0, 8)
        g.setColumnMinimumWidth(0, LADO_W - self.luz.width() - 8)
        g.setColumnStretch(1, 3)
        g.setColumnStretch(2, 2)
        self._abre_gaveta(not cfg.device)     # sem saída escolhida, a gaveta já vem aberta
        self.sync_from_cfg()

    def _resumo(self) -> None:
        """Em uma linha, para onde vai o som: dá para conferir a ligação sem abrir a gaveta."""
        self.rota_lbl.setText(elide(self.cfg.device or "sem saída", 14))
        self.rota_lbl.setToolTip(f"Saída: {self.cfg.device or '—'}")

    def sync_from_cfg(self) -> None:
        lang = LANGS.get(self.cfg.lang)
        self._cor = style.cor_do_idioma(self.cfg.lang)
        self.pill.setText(lang.sigla if lang else "??")
        self.pill.setStyleSheet(f"color: {self._cor};")
        self.title.setText(lang.nome if lang else self.cfg.lang)
        for w in (self.luz, self.esteira, self.meter, self.badge):
            w.set_cor(self._cor)
        self._resumo()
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
        self._resumo()

    def _reload_ch(self) -> None:
        d = getattr(self, "_devs", {}).get(self.cfg.device)
        _fill(self.ch, out_channel_options(d.n_out if d else 2), self.cfg.out_ch)

    def _dev_changed(self) -> None:
        self.cfg.device = self.dev.currentData() or ""
        self._reload_ch()
        self.cfg.out_ch = self.ch.currentData() or "LR"
        self._resumo()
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
        if snap.get("in_level", 0.0) > 0.003:      # o Original já chega aqui antes do Iniciar
            self._sinal_ate = time.monotonic() + 1.2
        self.feed.set_on(time.monotonic() < getattr(self, "_sinal_ate", 0.0))
        spoken = bool(running and ch and ch.get("spoken"))
        self.spoken.set_on(spoken)
        if spoken != self._spoken:
            self._spoken = spoken
            self.spoken.setVisible(spoken)
        if not running or ch is None:
            self.badge.set_state("parado")
            self.meter.feed(0.0, dt)
            self.esteira.feed(0.0, False, dt)      # o que já passou termina de sair
            self.luz.feed(0.0, dt)
            self.info.setText("")
            if getattr(self, "_n_puladas", 0):     # parou: a conta volta ao zero junto com o programa
                self._n_puladas = 0
                self.puladas.hide()
                self.feed.show()
        else:
            modo, nivel = ch.get("mode", "livre"), ch.get("level", 0.0)
            self.badge.set_state(modo)
            self.meter.feed(nivel, dt)
            self.esteira.feed(nivel, modo == "original", dt)
            self.luz.feed(nivel if modo == "traducao" else 0.0, dt)
            lag = ch.get("lag", 0.0)
            self.info.setText(f"atraso {lag:.1f} s".replace(".", ",") if lag > 0.05 else "")
            n = int(ch.get("n_perdidas") or 0)
            if n != getattr(self, "_n_puladas", 0):
                self._n_puladas = n
                self.puladas.setText(f"{n} frase{'s' if n > 1 else ''} pulada{'s' if n > 1 else ''}")
                self.puladas.setVisible(n > 0)
                self.feed.setVisible(n == 0)
            self.text.setText(elide(ch.get("text", ""), 190))
        e = (snap.get("out_err") or {}).get(self.cfg.id, "")
        self.err.setText(e)
        self.err.setVisible(bool(e))


class AddCard(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(26, 12, 18, 12)
        b = QPushButton("+  Adicionar idioma")
        b.setObjectName("add")
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(self.clicked.emit)
        lay.addWidget(b)
