"""Peças da tela: medidor de nível, luz indicadora e etiqueta de estado."""
from __future__ import annotations

import math

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from . import style


class Meter(QWidget):
    """Medidor de nível, de -60 a 0 dBFS, com queda suave e marca de pico. Deitado ou em pé, como na régua de uma mesa de som."""

    def __init__(self, parent=None, height: int = 10, vertical: bool = False):
        super().__init__(parent)
        self._db = -90.0
        self._peak = -90.0
        self._peak_hold = 0
        self._em_pe = vertical
        if vertical:
            self.setFixedWidth(height)
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        else:
            self.setFixedHeight(height)
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(self.width(), 160) if self._em_pe else QSize(160, self.height())

    def feed(self, linear: float, dt: float = 0.05) -> None:
        v = 20.0 * math.log10(max(float(linear), 1e-5))
        antes = (round(self._db), round(self._peak))
        self._db = v if v > self._db else max(v, self._db - 26.0 * dt)
        if v >= self._peak:
            self._peak, self._peak_hold = v, 20
        elif self._peak_hold > 0:
            self._peak_hold -= 1
        else:
            self._peak = max(-90.0, self._peak - 20.0 * dt)
        if antes != (round(self._db), round(self._peak)):      # parado, não redesenha: a tela fica leve
            self.update()

    @staticmethod
    def _x(db: float, w: float) -> float:
        return max(0.0, min(1.0, (db + 60.0) / 60.0)) * w

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        w, h = float(self.width()), float(self.height())
        if self._em_pe:                      # desenha deitado e gira: o zero fica em cima
            p.translate(0, h)
            p.rotate(-90)
            w, h = h, w
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(style.SULCO))
        p.drawRect(QRectF(0, 0, w, h))
        x = self._x(self._db, w)
        if x > 0:
            for a, b, cor in ((-60, -18, style.GREEN), (-18, -6, style.AMBER), (-6, 0, style.RED)):
                xa, xb = self._x(a, w), min(x, self._x(b, w))
                if xb > xa:
                    p.setBrush(QColor(cor))
                    p.drawRect(QRectF(xa, 0, xb - xa, h))
        p.setBrush(QColor(style.CARD))       # as marcas de -18 e de -6 dB
        for marca in (-18, -6):
            p.drawRect(QRectF(self._x(marca, w), 0, 1, h))
        if self._peak > -59:
            p.setBrush(QColor(style.TEXT))
            p.drawRect(QRectF(self._x(self._peak, w) - 1, 0, 2, h))
        p.end()


class Led(QWidget):
    """Uma luz de painel: acesa ou apagada, sem brilho em volta."""

    def __init__(self, color: str = style.GREEN, size: int = 10, parent=None):
        super().__init__(parent)
        self._on = False
        self._color = color
        self.setFixedSize(size, size)

    def set_on(self, on: bool, color: str | None = None) -> None:
        if color is not None and color != self._color:
            self._color = color
            self.update()
        if on != self._on:
            self._on = on
            self.update()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        d = float(min(self.width(), self.height()))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self._color if self._on else style.OFF))
        p.drawEllipse(QRectF(1, 1, d - 2, d - 2))
        p.end()


class LedLabel(QWidget):
    """Luz + texto. Aceso: texto claro; apagado: texto cinza."""

    def __init__(self, text: str, color: str = style.GREEN, parent=None):
        super().__init__(parent)
        self.led = Led(color)
        self.label = QLabel(text)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)
        lay.addWidget(self.led)
        lay.addWidget(self.label, 1)
        self._on = None
        self.set_on(False)

    def set_on(self, on: bool, text: str | None = None) -> None:
        if text is not None:
            self.label.setText(text)
        if on == self._on:
            return
        self._on = on
        self.led.set_on(on)
        self.label.setStyleSheet(f"color: {style.TEXT if on else style.MUTED};")

    def isOn(self) -> bool:
        return bool(self._on)


BADGES = {                               # o que o canal está fazendo: (texto, cor do friso)
    "original": ("Original", style.GREEN),
    "traducao": ("Traduzindo", style.TEXT),
    "aguardando": ("Preparando", style.AMBER),
    "livre": ("Em silêncio", style.OFF),
    "parado": ("Parado", style.OFF),
}


class Badge(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("badge")
        self._key = None
        self.set_state("parado")

    def set_state(self, key: str) -> None:
        if key == self._key:
            return
        self._key = key
        text, cor = BADGES.get(key, BADGES["livre"])
        self.setText(text)
        self.setStyleSheet(f"border-left-color: {cor}; color: {style.MUTED if cor == style.OFF else style.TEXT};")


def elide(text: str, n: int = 110) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"
