"""Cores e estilo da tela: a esteira.

Cada voz é uma faixa de luz correndo sobre a mesma régua de tempo: o Original em cima, em marfim, e cada idioma embaixo, na sua
cor. Fundo de cabine à noite, para não ofuscar ninguém no evento. A luz acende onde há som; o que não tem som fica quieto.

Vermelho é só no ar e mudo. Âmbar é aviso e o que foge do normal (forçar original). As cores dos idiomas nunca são essas duas."""
from __future__ import annotations

from pathlib import Path

BG = "#0B0E13"          # a noite: o fundo da janela
CARD = "#11151C"        # uma faixa
CARD_ALT = "#0E1218"    # as réguas de cima e de baixo, e a faixa do Original
SULCO = "#1A202B"       # botões e caixas de escolha
BORDER = "#252C39"      # frisos
TEXT = "#EDF0F4"        # giz
MUTED = "#808A9A"       # névoa
ACCENT = TEXT
GREEN = "#34D17B"       # há sinal
AMBER = "#FFB02E"       # aviso
RED = "#FF3B30"         # no ar, mudo
BLUE = TEXT             # ouvir no PC: o botão aceso é claro, não colorido
OFF = "#39414F"

# cada idioma tem a sua cor, sempre a mesma: é por ela que se acha a faixa de longe
CORES = {"pt": "#2EE6A6", "en": "#4DA3FF", "es": "#B18CFF", "zh": "#FF6FA8", "fr": "#F2D45C", "de": "#B6F23A",
         "it": "#49E0F0", "ja": "#FF9A76", "ko": "#7C8CFF", "ru": "#F78FD6", "ar": "#8FE3B0", "hi": "#E6B8FF"}
_RESERVA = ["#5AD1C8", "#9AA8FF", "#E0C36A", "#F29BB7", "#B7A3F5", "#A9DB6E"]


def cor_do_idioma(lang: str) -> str:
    return CORES.get(lang) or _RESERVA[sum(map(ord, lang or "?")) % len(_RESERVA)]


# a letra vai junto com o programa (Sora, licença OFL): a tela é igual em qualquer Windows
FONTES = ("Sora-Light.ttf", "Sora-Regular.ttf", "Sora-SemiBold.ttf")
LETRA = '"Sora", "Segoe UI Variable", "Segoe UI", "Noto Sans", sans-serif'
LEVE = '"Sora Light", ' + LETRA          # conforme o sistema, a leve aparece como família própria ou como peso da Sora
FORTE = '"Sora SemiBold", ' + LETRA


def carrega_fontes() -> int:
    """Registra as letras do programa. Chamar depois de criar o QApplication. Devolve quantas entraram."""
    from PySide6.QtGui import QFontDatabase

    from ..paths import resource_path
    n = 0
    for f in FONTES:
        arq = Path(resource_path(f"packaging/fontes/{f}"))
        if arq.exists() and QFontDatabase.addApplicationFont(str(arq)) >= 0:
            n += 1
    return n


QSS = f"""
* {{ font-family: {LETRA}; font-size: 13px; color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QScrollArea {{ border: none; background: {BG}; }}
QWidget#cards {{ background: {BG}; }}

QFrame#topbar {{ background: {CARD_ALT}; border-bottom: 1px solid {BORDER}; }}
QLabel#title {{ font-family: {FORTE}; font-size: 18px; font-weight: 600; }}
QLabel#titleAccent {{ font-family: {LEVE}; font-size: 18px; font-weight: 300; }}
QLabel#status {{ color: {MUTED}; font-size: 12px; }}
QLabel#status[noar="true"] {{ color: {RED}; font-family: {FORTE}; font-weight: 600; }}

QFrame#card, QFrame#cardOriginal {{ background: {CARD}; border: none; border-bottom: 1px solid {BG}; }}
QFrame#cardOriginal {{ background: {CARD_ALT}; border-bottom: 1px solid {BORDER}; }}
QFrame#gaveta {{ background: transparent; border: none; border-top: 1px solid {BORDER}; }}
QLabel#big {{ font-family: {LEVE}; font-size: 25px; font-weight: 300; }}
QLabel#cardTitle {{ font-family: {LEVE}; font-size: 25px; font-weight: 300; }}
QLabel#pill {{ font-family: {FORTE}; font-size: 11px; font-weight: 600; letter-spacing: 0.8px; padding: 2px 6px;
    border-radius: 3px; background: {SULCO}; }}
QLabel#falado {{ font-family: {FORTE}; font-size: 13px; font-weight: 600; }}
QLabel#muted, QLabel#small {{ color: {MUTED}; font-size: 12px; }}
QLabel#rotulo {{ color: {MUTED}; font-size: 11px; }}
QLabel#text {{ color: {TEXT}; font-size: 13px; }}
QLabel#error {{ color: {RED}; font-size: 12px; }}
QLabel#aviso {{ color: {AMBER}; font-size: 12px; }}
QLabel#badge {{ font-family: {FORTE}; font-size: 12px; font-weight: 600; }}

QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{ background: {SULCO}; border: 1px solid {SULCO}; border-radius: 6px;
    padding: 5px 9px; min-height: 20px; }}
QComboBox:hover, QLineEdit:hover {{ border-color: {OFF}; }}
QComboBox:focus, QLineEdit:focus {{ border-color: {MUTED}; }}
QComboBox[erro="true"] {{ border: 1px solid {RED}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {SULCO}; border: 1px solid {BORDER}; selection-background-color: {OFF};
    outline: none; }}

QPushButton {{ background: {SULCO}; border: 1px solid {SULCO}; border-radius: 6px; padding: 6px 13px; }}
QPushButton:hover {{ border-color: {OFF}; background: #202735; }}
QPushButton:focus {{ border-color: {MUTED}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled {{ color: #586172; }}
QPushButton#start {{ font-family: {FORTE}; background: {TEXT}; color: {BG}; border: 1px solid {TEXT}; border-radius: 17px;
    font-size: 14px; font-weight: 600; padding: 7px 30px; min-height: 18px; }}
QPushButton#start:hover {{ background: #FFFFFF; }}
QPushButton#start[running="true"] {{ background: {RED}; color: #FFFFFF; border-color: {RED}; }}
QPushButton#start[running="true"]:hover {{ background: #FF574D; }}
QPushButton#start:disabled {{ background: {SULCO}; color: #586172; border-color: {SULCO}; }}
QPushButton#icon {{ padding: 3px 7px; border: none; background: transparent; color: {MUTED}; font-size: 12px; }}
QPushButton#icon:hover {{ color: {TEXT}; }}
QPushButton#icon:checked {{ color: {TEXT}; }}
QPushButton#mute, QPushButton#bafo, QPushButton#ouvir, QPushButton#toggle {{ padding: 6px 6px; }}
QPushButton#mute:checked {{ background: {RED}; color: #FFFFFF; border-color: {RED}; }}
QPushButton#ouvir:checked {{ background: {TEXT}; color: {BG}; border-color: {TEXT}; }}
QPushButton#toggle:checked {{ background: {AMBER}; color: {BG}; border-color: {AMBER}; }}
QPushButton#bafo:checked {{ background: {OFF}; border-color: {MUTED}; }}
QPushButton#add {{ border: 1px dashed {BORDER}; border-radius: 8px; background: transparent; color: {MUTED}; font-size: 13px;
    padding: 9px; }}
QPushButton#add:hover {{ color: {TEXT}; border-color: {MUTED}; background: {CARD}; }}

QSlider::groove:horizontal {{ height: 3px; border-radius: 1px; background: {SULCO}; }}
QSlider::handle:horizontal {{ width: 12px; height: 12px; margin: -5px 0; border-radius: 6px; background: {TEXT}; }}
QSlider::sub-page:horizontal {{ border-radius: 1px; background: {MUTED}; }}
QSlider[apagado="true"]::sub-page:horizontal {{ background: {OFF}; }}
QSlider[apagado="true"]::handle:horizontal {{ background: #586172; }}
QProgressBar {{ background: {SULCO}; border: none; border-radius: 3px; text-align: center; height: 16px; }}
QProgressBar::chunk {{ background: {TEXT}; border-radius: 3px; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border-radius: 4px; background: {SULCO}; border: 1px solid {OFF}; }}
QCheckBox::indicator:hover {{ border-color: {MUTED}; }}
QCheckBox::indicator:checked {{ background: {TEXT}; border: 4px solid {SULCO}; width: 8px; height: 8px; }}
QCheckBox::indicator:checked:disabled {{ background: {MUTED}; }}
QCheckBox:disabled {{ color: {MUTED}; }}
QStatusBar {{ background: {CARD_ALT}; color: {MUTED}; border-top: 1px solid {BORDER}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {MUTED}; font-size: 12px; }}
QStatusBar QLabel#mem {{ color: {AMBER}; font-family: {FORTE}; font-weight: 600; }}
QToolTip {{ background: {SULCO}; color: {TEXT}; border: 1px solid {BORDER}; padding: 5px; }}
QScrollBar:horizontal {{ height: 8px; background: {BG}; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 4px; min-width: 30px; }}
QScrollBar:vertical {{ width: 8px; background: {BG}; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: {BG}; }}
"""
