"""Tradução local com o TranslateGemma (modelo aberto do Google), servido pelo llama.cpp.

O llama-server roda como um processo à parte, só na própria máquina (127.0.0.1). Com placa NVIDIA
usa a placa; sem ela, usa o processador (funciona, porém mais lento).
"""
from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from .langs import LANGS

log = logging.getLogger("tf_traduz.mt")

MODEL_FILE = "translategemma-4b-it-Q4_K_M.gguf"


def build_prompt(texto: str, src: str, tgt: str) -> str:
    """Formato com que o TranslateGemma foi treinado (duas linhas em branco antes do texto)."""
    s, t = LANGS[src], LANGS[tgt]
    return (
        "<start_of_turn>user\n"
        f"You are a professional {s.mt_name} ({s.mt_code}) to {t.mt_name} ({t.mt_code}) translator. "
        f"Your goal is to accurately convey the meaning and nuances of the original {s.mt_name} text "
        f"while adhering to {t.mt_name} grammar, vocabulary, and cultural sensitivities.\n"
        f"Produce only the {t.mt_name} translation, without any additional explanations or commentary. "
        f"Please translate the following {s.mt_name} text into {t.mt_name}:\n\n\n"
        f"{texto.strip()}<end_of_turn>\n"
        "<start_of_turn>model\n"
    )


def _limpa_saida(texto: str) -> str:
    t = (texto or "").replace("<end_of_turn>", "").strip()
    t = t.split("\n\n")[0].strip() if "\n\n" in t else t
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'“”":
        t = t[1:-1].strip()
    return " ".join(t.split())


def find_server(bin_dir: str | Path) -> Optional[Path]:
    exe = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    d = Path(bin_dir)
    if not d.exists():
        return None
    for p in sorted(d.rglob(exe)):
        if p.is_file():
            return p
    return None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def has_nvidia() -> bool:
    """Tem placa NVIDIA com driver? (procura a biblioteca do driver, sem depender de programa externo)"""
    if sys.platform == "win32":
        root = os.environ.get("SystemRoot", r"C:\Windows")
        return (Path(root) / "System32" / "nvcuda.dll").exists()
    return any(Path(p).exists() for p in ("/usr/lib/x86_64-linux-gnu/libcuda.so.1", "/usr/lib64/libcuda.so.1"))


class LlamaTranslator:
    """Sobe o llama-server e traduz frase a frase."""

    def __init__(self, server_exe: str | Path, model_path: str | Path, log_path: Optional[str | Path] = None,
                 parallel: int = 4, device: str = "auto", threads: int = 0,
                 cmd_prefix: Optional[list[str]] = None):
        self.server_exe = Path(server_exe)
        self.model_path = Path(model_path)
        self.log_path = Path(log_path) if log_path else None
        self.parallel = max(1, int(parallel))
        self.device = device          # "auto" (placa se houver) ou "cpu"
        self.threads = int(threads)
        self.cmd_prefix = list(cmd_prefix or [])     # só para testes (ex.: rodar um servidor de mentira)
        self.port = 0
        self.proc: Optional[subprocess.Popen] = None
        self.gpu_layers = -1          # camadas na placa (lido do log); -1 = desconhecido
        self.backend = "?"            # "GPU" ou "CPU"
        self._slots: dict[str, int] = {}
        self._lock = threading.Lock()
        self.last_error = ""

    # ------------------------------------------------------------------ processo
    def start(self, timeout: float = 240.0) -> None:
        if self.proc and self.proc.poll() is None:
            return
        if not self.server_exe.exists():
            raise FileNotFoundError(f"llama-server não encontrado: {self.server_exe}")
        if not self.model_path.exists():
            raise FileNotFoundError(f"Modelo de tradução não encontrado: {self.model_path}")
        self.port = _free_port()
        cmd = self.cmd_prefix + [str(self.server_exe), "-m", str(self.model_path), "--host", "127.0.0.1", "--port", str(self.port),
               "-c", str(2048 * self.parallel), "-np", str(self.parallel), "--no-webui", "--offline"]
        if self.device == "cpu":
            cmd += ["-dev", "none"]
        if self.threads > 0:
            cmd += ["-t", str(self.threads)]
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            cmd += ["--log-file", str(self.log_path)]
        env = dict(os.environ)
        bindir = str(self.server_exe.parent)
        env["PATH"] = bindir + os.pathsep + env.get("PATH", "")
        if sys.platform != "win32":
            env["LD_LIBRARY_PATH"] = bindir + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        kw = {}
        if sys.platform == "win32":
            kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        log.info("subindo tradutor: %s", " ".join(cmd))
        self.proc = subprocess.Popen(cmd, cwd=bindir, env=env, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None:
                raise RuntimeError(f"O tradutor (llama-server) fechou ao iniciar, código {self.proc.returncode}. "
                                   f"Veja o log: {self.log_path}")
            if self._health():
                self._read_backend()
                log.info("tradutor no ar em %.1f s (%s)", time.time() - t0, self.backend)
                return
            time.sleep(0.25)
        self.stop()
        raise TimeoutError("O tradutor não respondeu a tempo ao iniciar")

    def _health(self) -> bool:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2) as r:
                return r.status == 200
        except Exception:
            return False

    def _read_backend(self) -> None:
        """Lê do log do servidor quantas camadas foram para a placa de vídeo."""
        self.backend = "CPU" if self.device == "cpu" else "?"
        if not self.log_path or not self.log_path.exists():
            return
        try:
            txt = self.log_path.read_text(encoding="utf-8", errors="ignore")[-200000:]
        except Exception:
            return
        import re
        m = re.findall(r"offloaded (\d+)/(\d+) layers to GPU", txt)
        if m:
            self.gpu_layers = int(m[-1][0])
            self.backend = "GPU" if self.gpu_layers > 0 else "CPU"

    def alive(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def stop(self) -> None:
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass

    # ------------------------------------------------------------------ tradução
    def _slot(self, tgt: str) -> int:
        with self._lock:
            if tgt not in self._slots:
                self._slots[tgt] = len(self._slots) % self.parallel
            return self._slots[tgt]

    def translate(self, texto: str, src: str, tgt: str, timeout: float = 20.0) -> str:
        texto = (texto or "").strip()
        if not texto or src == tgt:
            return texto
        body = {
            "prompt": build_prompt(texto, src, tgt),
            "n_predict": int(min(400, 60 + 3 * len(texto))),
            "temperature": 0.0,
            "top_k": 1,
            "repeat_penalty": 1.05,
            "stop": ["<end_of_turn>", "<start_of_turn>"],
            "cache_prompt": True,
            "id_slot": self._slot(tgt),
        }
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/completion",
                                     data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            self.last_error = f"{type(e).__name__}: {e}"
            raise
        return _limpa_saida(data.get("content", ""))


class FakeTranslator:
    """Tradutor de mentira para os testes: usa um dicionário de frases prontas."""

    backend = "teste"

    def __init__(self, tabela: Optional[dict[tuple[str, str], str]] = None, delay: float = 0.0, fail: bool = False):
        self.tabela = tabela or {}
        self.delay = delay
        self.fail = fail
        self.calls: list[tuple[str, str, str]] = []

    def start(self, timeout: float = 0.0) -> None:
        pass

    def stop(self) -> None:
        pass

    def alive(self) -> bool:
        return True

    def translate(self, texto: str, src: str, tgt: str, timeout: float = 20.0) -> str:
        self.calls.append((texto, src, tgt))
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            raise RuntimeError("falha simulada do tradutor")
        return self.tabela.get((texto.strip(), tgt), f"[{tgt}] {texto.strip()}")
