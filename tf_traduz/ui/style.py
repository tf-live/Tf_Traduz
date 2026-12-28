"""Cores e estilo da tela (tema escuro, para sala de controle)."""

BG = "#111318"
CARD = "#1b1e25"
CARD_ALT = "#171a20"
BORDER = "#2b303a"
TEXT = "#e8eaee"
MUTED = "#8a92a0"
ACCENT = "#19c2d8"
GREEN = "#22c55e"
AMBER = "#f5a524"
RED = "#ef4444"
BLUE = "#4c8dff"
OFF = "#3a404b"

QSS = f"""
* {{ font-family: "Segoe UI", "Inter", "Noto Sans", sans-serif; font-size: 13px; color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QScrollArea {{ border: none; background: {BG}; }}
QWidget#cards {{ background: {BG}; }}
QFrame#card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#card[spoken="true"] {{ border: 2px solid {GREEN}; }}
QFrame#cardOriginal {{ background: {CARD}; border: 1px solid {ACCENT}; border-radius: 10px; }}
QFrame#topbar {{ background: {CARD_ALT}; border-bottom: 1px solid {BORDER}; }}
QLabel#title {{ font-size: 20px; font-weight: 800; letter-spacing: 1px; }}
QLabel#titleAccent {{ font-size: 20px; font-weight: 800; letter-spacing: 1px; color: {ACCENT}; }}
QLabel#cardTitle {{ font-size: 15px; font-weight: 700; }}
QLabel#pill {{ background: {ACCENT}; color: #06262b; font-weight: 800; border-radius: 6px; padding: 2px 8px; }}
QLabel#muted, QLabel#small {{ color: {MUTED}; font-size: 12px; }}
QLabel#big {{ font-size: 22px; font-weight: 800; }}
QLabel#text {{ color: #c9ced8; font-size: 12px; }}
QLabel#error {{ color: {RED}; font-size: 12px; }}
QLabel#aviso {{ color: {AMBER}; font-size: 12px; }}
QLabel#badge {{ border-radius: 6px; padding: 4px 8px; font-weight: 800; font-size: 12px; }}
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{ background: #12151a; border: 1px solid {BORDER}; border-radius: 6px; padding: 5px 8px; min-height: 20px; }}
QComboBox:hover, QLineEdit:hover {{ border-color: #3c4350; }}
QComboBox[erro="true"] {{ border: 1px solid {RED}; }}
QComboBox QAbstractItemView {{ background: #12151a; border: 1px solid {BORDER}; selection-background-color: #25303a; }}
QPushButton {{ background: #262b34; border: 1px solid {BORDER}; border-radius: 7px; padding: 6px 12px; font-weight: 600; }}
QPushButton:hover {{ background: #2e3440; }}
QPushButton:disabled {{ color: #5d6470; background: #1c2027; }}
QPushButton#start {{ background: {GREEN}; color: #052e13; border: none; font-size: 15px; font-weight: 800; padding: 9px 26px; }}
QPushButton#start:hover {{ background: #34d874; }}
QPushButton#start[running="true"] {{ background: {RED}; color: white; }}
QPushButton#start[running="true"]:hover {{ background: #f56565; }}
QPushButton#start:disabled {{ background: #2a3038; color: #6b7280; }}
QPushButton#icon {{ padding: 3px 7px; border: none; background: transparent; color: {MUTED}; font-size: 15px; }}
QPushButton#icon:hover {{ color: {TEXT}; background: #262b34; }}
QPushButton#toggle:checked {{ background: {AMBER}; color: #2b1a00; border-color: {AMBER}; }}
QPushButton#mute:checked {{ background: {RED}; color: white; border-color: {RED}; }}
QPushButton#mute, QPushButton#bafo, QPushButton#ouvir {{ padding: 6px 4px; }}
QPushButton#ouvir:checked {{ background: {BLUE}; color: white; border-color: {BLUE}; }}
QPushButton#toggle {{ padding: 6px 4px; }}
QPushButton#bafo:checked {{ background: {ACCENT}; color: #06262b; border-color: {ACCENT}; }}
QPushButton#add {{ border: 2px dashed #3a414d; background: transparent; color: {MUTED}; font-size: 15px; border-radius: 10px; }}
QPushButton#add:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}
QSlider::groove:horizontal {{ height: 4px; background: #2b303a; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; background: {TEXT}; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider[apagado="true"]::sub-page:horizontal {{ background: {OFF}; }}
QSlider[apagado="true"]::handle:horizontal {{ background: {MUTED}; }}
QProgressBar {{ background: #12151a; border: 1px solid {BORDER}; border-radius: 6px; text-align: center; height: 18px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 5px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; }}
QStatusBar {{ background: {CARD_ALT}; color: {MUTED}; border-top: 1px solid {BORDER}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {MUTED}; font-size: 12px; }}
QStatusBar QLabel#mem {{ color: {AMBER}; font-weight: 700; }}
QToolTip {{ background: #262b34; color: {TEXT}; border: 1px solid {BORDER}; }}
QScrollBar:horizontal {{ height: 10px; background: {BG}; }}
QScrollBar::handle:horizontal {{ background: #333a46; border-radius: 5px; min-width: 30px; }}
QScrollBar:vertical {{ width: 10px; background: {BG}; }}
QScrollBar::handle:vertical {{ background: #333a46; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: {BG}; }}
"""
