"""Pastas do programa (dados, modelos, logs) e recursos empacotados."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional


def data_dir() -> Path:
    env = os.environ.get("TF_TRADUZ_HOME")
    if env:
        p = Path(env)
    elif sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        p = Path(base) / "TF Traduz"
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        p = Path(base) / "tf-traduz"
    p.mkdir(parents=True, exist_ok=True)
    return p


def modelos_do_instalador() -> Optional[Path]:
    """Pasta "modelos" ao lado do executável: é onde o instalador completo põe tudo."""
    if not getattr(sys, "frozen", False):
        return None
    p = Path(sys.executable).resolve().parent / "modelos"
    try:
        return p if any(p.glob(".ok-*")) else None
    except OSError:
        return None


def models_dir() -> Path:
    junto = modelos_do_instalador()
    if junto is not None:
        return junto
    p = data_dir() / "modelos"
    p.mkdir(parents=True, exist_ok=True)
    return p


def logs_dir() -> Path:
    p = data_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    return data_dir() / "config.json"


def resource_path(rel: str) -> Path:
    """Arquivo que viaja junto com o programa (ícone etc.), no código ou no executável."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / rel
    return Path(__file__).resolve().parent.parent / rel
