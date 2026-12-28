"""Peças da tela: medidor de nível, luz indicadora e etiqueta de estado."""
from __future__ import annotations

import math

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from . import style


class Meter(QWidget):
    """Medidor de nível horizontal, de -60 a 0 dBFS, com queda suave e marca de pico."""

    def __init__(self, parent=None, height: int = 10):
        super().__init__(parent)
        self._db = -90.0
        self._peak = -90.0
        self._peak_hold = 0
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(160, self.height())

    def feed(self, linear: float, dt: float = 0.05) -> None:
        v = 20.0 * math.log10(max(float(linear), 1e-5))
        self._db = v if v > self._db else max(v, self._db - 26.0 * dt)
        if v >= self._peak:
            self._peak, self._peak_hold = v, 20
        elif self._peak_hold > 0:
            self._peak_hold -= 1
        else:
            self._peak = max(-90.0, self._peak - 20.0 * dt)
        self.update()

    @staticmethod
    def _x(db: float, w: float) -> float:
        return max(0.0, min(1.0, (db + 60.0) / 60.0)) * w

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = float(self.width()), float(self.height())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0d0f13"))
        p.drawRoundedRect(QRectF(0, 0, w, h), 3, 3)
        x = self._x(self._db, w)
        if x > 0:
            for a, b, cor in ((-60, -18, style.GREEN), (-18, -6, style.AMBER), (-6, 0, style.RED)):
                xa, xb = self._x(a, w), min(x, self._x(b, w))
                if xb > xa:
                    p.setBrush(QColor(cor))
                    p.drawRect(QRectF(xa, 1, xb - xa, h - 2))
        if self._peak > -59:
            p.setBrush(QColor("#f2f4f7"))
            p.drawRect(QRectF(self._x(self._peak, w) - 1, 0, 2, h))
        p.end()


class Led(QWidget):
    def __init__(self, color: str = style.GREEN, size: int = 14, parent=None):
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
        c = QColor(self._color if self._on else style.OFF)
        if self._on:
            glow = QColor(c)
            glow.setAlpha(70)
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(QRectF(0, 0, d, d))
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawEllipse(QRectF(2, 2, d - 4, d - 4))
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
        self.label.setStyleSheet(f"color: {style.TEXT if on else style.MUTED}; font-weight: {700 if on else 500};")

    def isOn(self) -> bool:
        return bool(self._on)


BADGES = {
    "original": ("ORIGINAL", style.GREEN, "#052e13"),
    "traducao": ("TRADUZINDO", style.BLUE, "#ffffff"),
    "aguardando": ("PREPARANDO", style.AMBER, "#2b1a00"),
    "livre": ("EM SILÊNCIO", "#2a2f39", style.MUTED),
    "parado": ("PARADO", "#22262e", "#6b7280"),
}


class Badge(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("badge")
        self.setAlignment(Qt.AlignCenter)
        self._key = None
        self.set_state("parado")

    def set_state(self, key: str) -> None:
        if key == self._key:
            return
        self._key = key
        text, bg, fg = BADGES.get(key, BADGES["livre"])
        self.setText(text)
        self.setStyleSheet(f"background: {bg}; color: {fg};")


def elide(text: str, n: int = 110) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"
