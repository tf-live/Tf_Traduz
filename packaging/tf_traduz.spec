# -*- mode: python ; coding: utf-8 -*-
# Monta a pasta "TF Traduz" com dois executáveis:
#   TF Traduz.exe        -> o programa (sem janela preta)
#   tf-traduz-diag.exe   -> o mesmo programa com janela de texto, para conferências (--selftest etc.)
import os
import sys

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

root = os.path.abspath(os.path.join(SPECPATH, ".."))
ico = os.path.join(root, "packaging", "icone.ico")

binaries = collect_dynamic_libs("sherpa_onnx")
hidden = collect_submodules("sherpa_onnx") + collect_submodules("tf_traduz") + collect_submodules("num2words")
datas = [(ico, "packaging")] + [(os.path.join(root, "packaging", f), "packaging") for f in ("icone.png", "prova.wav", "voz_genero.npz")]
datas += [(os.path.join(root, "packaging", "fontes", f), "packaging/fontes")           # a letra da tela (Sora, OFL)
          for f in ("Sora-Light.ttf", "Sora-Regular.ttf", "Sora-SemiBold.ttf", "OFL-Sora.txt")]
if sys.platform == "win32":
    # o reconhecimento na placa de vídeo, montado antes daqui (nativo/ouvido). Vai como dado: as bibliotecas dele são as do
    # tradutor, que ficam na pasta dos modelos
    exe = os.path.join(root, "nativo", "tf-ouvido.exe")
    if not os.path.isfile(exe):
        raise SystemExit("falta nativo/tf-ouvido.exe")
    datas.append((exe, "nativo"))

a = Analysis(
    [os.path.join(root, "packaging", "entrada.py")],
    pathex=[root],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "onnxruntime", "torch", "matplotlib", "scipy", "PIL", "pytest", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)
utf8 = [("X utf8", None, "OPTION")]
gui = EXE(pyz, a.scripts, utf8, exclude_binaries=True, name="TF Traduz", console=False, icon=ico, upx=False)
diag = EXE(pyz, a.scripts, utf8, exclude_binaries=True, name="tf-traduz-diag", console=True, icon=ico, upx=False)
coll = COLLECT(gui, diag, a.binaries, a.datas, strip=False, upx=False, name="TF Traduz")
