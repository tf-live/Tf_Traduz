"""Cores e estilo da tela: uma mesa de som à noite.

Painel grafite, legendas em marfim com letra de painel (DIN, a Bahnschrift do Windows) e nenhuma cor de enfeite. Cor é estado,
como nos equipamentos de transmissão: vermelho é no ar ou mudo, verde é sinal, âmbar é monitor e aviso."""

BG = "#222326"          # o painel
CARD = "#2A2B2F"        # a faixa de um canal
CARD_ALT = "#1D1E21"    # as réguas de cima e de baixo
SULCO = "#161719"       # o que é rebaixado: medidores, caixas de escolha
BORDER = "#3B3C41"      # os frisos
TEXT = "#ECE9E2"        # marfim, a cor das legendas
MUTED = "#9C9B96"
ACCENT = TEXT           # não há cor de enfeite: o destaque é o próprio marfim
GREEN = "#3CCB6C"
AMBER = "#F0A83A"
RED = "#E5352B"
BLUE = AMBER            # o monitor (ouvir no PC) é âmbar, como o PFL das mesas
OFF = "#45464B"
LETRA = '"Bahnschrift", "DIN Alternate", "Roboto Condensed", "Segoe UI", "Noto Sans", sans-serif'

QSS = f"""
* {{ font-family: {LETRA}; font-size: 13px; color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QScrollArea {{ border: none; background: {BG}; }}
QWidget#cards {{ background: {BG}; }}
QFrame#card, QFrame#cardOriginal {{ background: {CARD}; border: none; border-right: 1px solid {BORDER}; border-top: 3px solid {OFF}; }}
QFrame#card[spoken="true"] {{ border-top: 3px solid {GREEN}; }}
QFrame#cardOriginal {{ background: {CARD_ALT}; border-top: 3px solid {TEXT}; }}
QFrame#topbar {{ background: {CARD_ALT}; border-bottom: 1px solid {BORDER}; }}
QLabel#title, QLabel#titleAccent {{ font-size: 17px; font-weight: 600; letter-spacing: 0.5px; }}
QLabel#cardTitle {{ font-size: 13px; color: {MUTED}; }}
QLabel#pill {{ font-size: 34px; font-weight: 700; letter-spacing: 1px; padding: 0; }}
QLabel#muted, QLabel#small {{ color: {MUTED}; font-size: 12px; }}
QLabel#big {{ font-size: 22px; font-weight: 600; }}
QLabel#text {{ color: {MUTED}; font-size: 12px; }}
QLabel#error {{ color: {RED}; font-size: 12px; }}
QLabel#aviso {{ color: {AMBER}; font-size: 12px; }}
QLabel#badge {{ background: {SULCO}; border-left: 3px solid {OFF}; padding: 5px 9px; font-size: 13px; }}
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{ background: {SULCO}; border: 1px solid {SULCO}; border-bottom: 1px solid {BORDER};
    border-radius: 2px; padding: 5px 8px; min-height: 20px; }}
QComboBox:hover, QLineEdit:hover {{ border-bottom-color: {MUTED}; }}
QComboBox:focus, QLineEdit:focus {{ border-bottom-color: {TEXT}; }}
QPushButton:focus {{ border-color: {MUTED}; }}
QComboBox[erro="true"] {{ border: 1px solid {RED}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {SULCO}; border: 1px solid {BORDER}; selection-background-color: {BORDER}; outline: none; }}
QPushButton {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 3px; padding: 6px 12px; }}
QPushButton:hover {{ border-color: {MUTED}; }}
QPushButton:pressed {{ background: {SULCO}; }}
QPushButton:disabled {{ color: #6C6C69; border-color: #303135; }}
QFrame#cardOriginal QPushButton {{ background: {BG}; }}
QPushButton#start {{ background: {TEXT}; color: {SULCO}; border: 1px solid {TEXT}; font-size: 15px; font-weight: 600; padding: 8px 30px; }}
QPushButton#start:hover {{ background: #FFFFFF; }}
QPushButton#start[running="true"] {{ background: {RED}; color: #FFFFFF; border-color: {RED}; }}
QPushButton#start[running="true"]:hover {{ background: #F0473D; }}
QPushButton#start:disabled {{ background: {CARD}; color: #6C6C69; border-color: {BORDER}; }}
QPushButton#icon {{ padding: 3px 6px; border: none; background: transparent; color: {MUTED}; font-size: 12px; }}
QPushButton#icon:hover {{ color: {TEXT}; }}
QPushButton#mute, QPushButton#bafo, QPushButton#ouvir, QPushButton#toggle {{ padding: 6px 4px; }}
QPushButton#mute:checked {{ background: {RED}; color: #FFFFFF; border-color: {RED}; }}
QPushButton#ouvir:checked, QPushButton#toggle:checked {{ background: {AMBER}; color: {SULCO}; border-color: {AMBER}; }}
QPushButton#bafo:checked {{ background: {TEXT}; color: {SULCO}; border-color: {TEXT}; }}
QPushButton#add {{ border: none; border-radius: 0; background: transparent; color: {MUTED}; font-size: 14px; }}
QPushButton#add:hover {{ color: {TEXT}; background: {CARD}; }}
QSlider::groove:horizontal {{ height: 2px; background: {SULCO}; }}
QSlider::handle:horizontal {{ width: 8px; height: 18px; margin: -9px 0; border-radius: 1px; background: {TEXT}; }}
QSlider::sub-page:horizontal {{ background: {MUTED}; }}
QSlider[apagado="true"]::sub-page:horizontal {{ background: {OFF}; }}
QSlider[apagado="true"]::handle:horizontal {{ background: #6C6C69; }}
QProgressBar {{ background: {SULCO}; border: none; border-radius: 0; text-align: center; height: 16px; }}
QProgressBar::chunk {{ background: {TEXT}; }}
QCheckBox::indicator {{ width: 15px; height: 15px; }}
QStatusBar {{ background: {CARD_ALT}; color: {MUTED}; border-top: 1px solid {BORDER}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {MUTED}; font-size: 12px; }}
QStatusBar QLabel#mem {{ color: {AMBER}; font-weight: 600; }}
QToolTip {{ background: {SULCO}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}
QScrollBar:horizontal {{ height: 8px; background: {BG}; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; min-width: 30px; }}
QScrollBar:vertical {{ width: 8px; background: {BG}; }}
QScrollBar::handle:vertical {{ background: {BORDER}; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: {BG}; }}
"""
