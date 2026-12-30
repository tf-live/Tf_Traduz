"""Peças da tela: a esteira (a fala passando), a luz da faixa, o medidor de nível e as etiquetas de estado."""
from __future__ import annotations

import math
import time
from collections import deque

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from . import style


def _cor(hexa: str, alfa: float = 1.0) -> QColor:
    c = QColor(hexa)
    c.setAlphaF(max(0.0, min(1.0, alfa)))
    return c


class Esteira(QWidget):
    """A fala passando. Cada risco é o nível do canal num instante; o agora fica na direita e o que passou corre para a esquerda,
    apagando. Todas as faixas usam a mesma régua de tempo: dá para ver o original entrar e, segundos depois, sair traduzido.

    Leve de propósito: os riscos são desenhados uma vez a cada 50 ms, numa imagem guardada, e entre um e outro a imagem só
    desliza. Parada (só silêncio na janela), não redesenha nada."""

    PASSO_S = 0.05                       # um risco a cada 50 ms
    LARGO = 5.0                          # de um risco ao outro (px)
    ALTO = 54                            # altura da esteira (px); a do Original tem a régua de tempo embaixo
    GRADE_S = 2.0                        # uma marca fina a cada 2 s

    def __init__(self, cor: str = style.TEXT, regua: bool = False, parent=None):
        super().__init__(parent)
        self._cor = cor
        self._regua = regua              # só a faixa do Original escreve os segundos
        self._riscos: deque[tuple[float, bool]] = deque(maxlen=900)      # (altura de 0 a 1, é o som original?)
        self._resto = 0.0
        self._brilho = 0.0               # a luz do agora: acende depressa, apaga devagar
        self._vazia = True
        self._imagem: QPixmap | None = None
        self._quando = 0.0               # quando entrou o último risco: é dali que a imagem desliza
        self.setFixedHeight(self.ALTO + (13 if regua else 0))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(420, self.height())

    def set_cor(self, cor: str) -> None:
        if cor != self._cor:
            self._cor, self._imagem = cor, None
            self.update()

    def limpa(self) -> None:
        if not self._vazia:
            self._riscos.clear()
            self._brilho, self._vazia, self._imagem = 0.0, True, None
            self.update()

    def resizeEvent(self, ev) -> None:
        self._imagem = None
        super().resizeEvent(ev)

    def feed(self, linear: float, original: bool = False, dt: float = 0.05) -> None:
        """O nível de agora (0 a 1, linear). original=True: o que passa é o som original, não a tradução."""
        db = 20.0 * math.log10(max(float(linear), 1e-5))
        alto = max(0.0, min(1.0, (db + 46.0) / 40.0)) ** 1.5   # -46 dB some; -6 dB enche; a curva deixa ver as sílabas
        self._resto += max(0.0, dt)
        n = min(10, int(self._resto / self.PASSO_S))           # a tela engasgou: os riscos que faltam entram juntos
        if n < 1:
            return
        sobra = self._resto - n * self.PASSO_S
        self._resto = sobra if sobra < self.PASSO_S else 0.0   # travada grande: o que passou de dez riscos não volta depois
        for _ in range(n):
            self._riscos.append((alto, original))
        alvo = alto if alto > 0.08 else 0.0
        self._brilho = alvo if alvo > self._brilho else max(0.0, self._brilho - 1.6 * n * self.PASSO_S)
        cabem = int(self.width() / self.LARGO) + 2
        vazia = self._brilho <= 0.0 and not any(a > 0.0 for a, _ in list(self._riscos)[-cabem:])
        if not (vazia and self._vazia):
            self._imagem = None
            self._quando = time.monotonic()
            self.update()
        self._vazia = vazia

    def desliza(self) -> None:
        """Entre um risco e o seguinte, a esteira anda: chamada umas 30 vezes por segundo, só custa uma cópia de imagem."""
        if not self._vazia:
            self.update()

    def _desenha_riscos(self, base: float) -> QPixmap:
        w, escala = float(self.width()), self.devicePixelRatioF()
        img = QPixmap(int(math.ceil(w * escala)), int(math.ceil(base * escala)))
        img.setDevicePixelRatio(escala)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        meio = base / 2.0
        cabem = int(w / self.LARGO) + 1
        x = w - self.LARGO
        for alto, original in list(self._riscos)[-1:-cabem - 1:-1]:
            if alto > 0.0:
                longe = 1.0 - (w - x) / w                        # 1 no agora, 0 na borda esquerda
                a = 0.18 + 0.82 * longe * longe
                meia = max(1.0, alto * (meio - 3.0))
                p.setBrush(_cor(style.TEXT, 0.62 * a) if original else _cor(self._cor, a))
                p.drawRoundedRect(QRectF(x, meio - meia, self.LARGO - 2.0, 2.0 * meia), 1.5, 1.5)
            x -= self.LARGO
        p.end()
        return img

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        w, h = float(self.width()), float(self.height())
        base = h - (13.0 if self._regua else 0.0)              # a régua de tempo fica embaixo, na faixa do Original
        meio = base / 2.0
        # a grade de tempo: fina, igual em todas as faixas, para o olho descer de uma à outra
        passo = self.GRADE_S / self.PASSO_S * self.LARGO
        p.setPen(Qt.NoPen)
        k, x = 1, w - passo
        while x > 0:
            p.fillRect(QRectF(x, 0, 1, base), _cor(style.BORDER, 0.55))
            if self._regua:
                p.setPen(_cor(style.MUTED, 0.8))
                f = QFont(self.font())
                f.setPixelSize(10)
                p.setFont(f)
                p.drawText(QRectF(x - 30, base, 60, 13), Qt.AlignHCenter | Qt.AlignVCenter, f"{int(k * self.GRADE_S)} s")
                p.setPen(Qt.NoPen)
            k, x = k + 1, x - passo
        p.fillRect(QRectF(0, meio, w, 1), _cor(style.BORDER, 0.9))
        if not self._vazia:
            if self._brilho > 0.0:                                # a luz acende onde o som está chegando
                g = QLinearGradient(w - 150.0, 0, w, 0)
                g.setColorAt(0.0, _cor(self._cor, 0.0))
                g.setColorAt(1.0, _cor(self._cor, 0.20 * self._brilho))
                p.fillRect(QRectF(w - 150.0, 0, 150.0, base), g)
            if self._imagem is None:
                self._imagem = self._desenha_riscos(base)
            andou = min(1.0, max(0.0, (time.monotonic() - self._quando) / self.PASSO_S)) * self.LARGO
            p.setClipRect(QRectF(0, 0, w, base))
            p.drawPixmap(QPointF(-andou, 0.0), self._imagem)
            p.setClipping(False)
        p.fillRect(QRectF(w - 1, 0, 1, base), _cor(style.TEXT, 0.35))      # o agora
        p.end()


class Luz(QWidget):
    """A luz da faixa: um friso na cor do idioma, que acende quando a voz dele sai e apaga devagar."""

    def __init__(self, cor: str, parent=None):
        super().__init__(parent)
        self._cor, self._v, self._des = cor, 0.0, -1
        self.setFixedWidth(26)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)

    def set_cor(self, cor: str) -> None:
        if cor != self._cor:
            self._cor, self._des = cor, -1
            self.update()

    def feed(self, linear: float, dt: float = 0.05) -> None:
        db = 20.0 * math.log10(max(float(linear), 1e-5))
        alvo = max(0.0, min(1.0, (db + 46.0) / 34.0))
        self._v = alvo if alvo > self._v else max(0.0, self._v - 1.4 * dt)
        des = round(self._v * 24)
        if des != self._des:                 # só redesenha quando o brilho muda de degrau
            self._des = des
            self.update()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        w, h = float(self.width()), float(self.height())
        v = max(0, self._des) / 24.0
        if v > 0.0:
            g = QLinearGradient(0, 0, w, 0)
            g.setColorAt(0.0, _cor(self._cor, 0.30 * v))
            g.setColorAt(1.0, _cor(self._cor, 0.0))
            p.fillRect(QRectF(0, 0, w, h), g)
        p.fillRect(QRectF(0, 0, 3, h), _cor(self._cor, 0.38 + 0.62 * v))
        p.end()


class Tally(QWidget):
    """A luz de no ar, como a das câmeras: apagada com o programa parado, vermelha e respirando no ar."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._on, self._t, self._des = False, 0.0, -1
        self.setFixedSize(18, 18)

    def set_on(self, on: bool, dt: float = 0.05) -> None:
        self._t = (self._t + dt) % 2.4 if on else 0.0
        des = round(8 * (0.5 - 0.5 * math.cos(2 * math.pi * self._t / 2.4))) if on else -1
        if on != self._on or des != self._des:
            self._on, self._des = on, des
            self.update()

    def isOn(self) -> bool:
        return self._on

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        c = QPointF(self.width() / 2.0, self.height() / 2.0)
        if self._on:
            v = self._des / 8.0
            g = QRadialGradient(c, 9.0)
            g.setColorAt(0.0, _cor(style.RED, 0.55 * (0.35 + 0.65 * v)))
            g.setColorAt(1.0, _cor(style.RED, 0.0))
            p.setBrush(g)
            p.drawEllipse(c, 9.0, 9.0)
            p.setBrush(_cor(style.RED))
        else:
            p.setBrush(_cor(style.OFF))
        p.drawEllipse(c, 4.0, 4.0)
        p.end()


class Marca(QWidget):
    """A marca do programa: quatro riscos de esteira, um de cada cor."""

    RISCOS = ((0.45, "pt"), (1.0, "en"), (0.7, "es"), (0.3, "zh"))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(22, 20)

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        meio = self.height() / 2.0
        for k, (alto, lang) in enumerate(self.RISCOS):
            meia = alto * (meio - 1.0)
            p.setBrush(_cor(style.cor_do_idioma(lang)))
            p.drawRoundedRect(QRectF(1 + k * 5.5, meio - meia, 3.0, 2 * meia), 1.5, 1.5)
        p.end()


class Meter(QWidget):
    """Medidor de nível, de -60 a 0 dBFS, com queda suave e marca de pico. Deitado ou em pé, como na régua de uma mesa de som."""

    def __init__(self, parent=None, height: int = 10, vertical: bool = False, cor: str = ""):
        super().__init__(parent)
        self._cor = cor or style.GREEN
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

    def set_cor(self, cor: str) -> None:
        if cor != self._cor:
            self._cor = cor
            self.update()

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
            for a, b, cor in ((-60, -18, self._cor), (-18, -6, style.AMBER), (-6, 0, style.RED)):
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


BADGES = {                               # o que o canal está fazendo: (texto, cor)
    "original": ("Original", style.TEXT),
    "traducao": ("Traduzindo", ""),       # na cor do próprio idioma
    "aguardando": ("Preparando", style.AMBER),
    "livre": ("Em silêncio", style.MUTED),
    "parado": ("Parado", style.MUTED),
}


class Badge(QLabel):
    """O que o canal está fazendo, numa palavra."""

    def __init__(self, parent=None, cor: str = ""):
        super().__init__(parent)
        self.setObjectName("badge")
        self._key = None
        self._cor = cor or style.TEXT
        self.set_state("parado")

    def set_cor(self, cor: str) -> None:
        if cor != self._cor:
            self._cor = cor
            k, self._key = self._key, None
            self.set_state(k or "parado")

    def set_state(self, key: str) -> None:
        if key == self._key:
            return
        self._key = key
        text, cor = BADGES.get(key, BADGES["livre"])
        self.setText(text)
        self.setStyleSheet(f"color: {cor or self._cor};")


def elide(text: str, n: int = 110) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"
