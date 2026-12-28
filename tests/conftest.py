import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    from tf_traduz.ui.main_window import MainWindow
    MainWindow.pergunta_ao_fechar = False        # uma janela de pergunta prenderia os testes; quem testa a pergunta liga
except ImportError:                              # sem a tela instalada, só os testes de lógica rodam
    pass
