"""Tradução local com o TranslateGemma (modelo aberto do Google), servido pelo llama.cpp.

O llama-server roda como um processo à parte, só na própria máquina (127.0.0.1). Usa a placa de vídeo
quando consegue (NVIDIA pelo CUDA; qualquer placa pelo Vulkan); sem ela, usa o processador (mais lento).
"""
from __future__ import annotations

import atexit
import contextlib
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from .langs import LANGS, letras_por_segundo

log = logging.getLogger("tf_traduz.mt")

MODEL_FILE = "translategemma-4b-it-Q4_K_M.gguf"


def build_prompt(texto: str, src: str, tgt: str, tgt_code: Optional[str] = None) -> str:
    """Formato com que o TranslateGemma foi treinado (duas linhas em branco antes do texto).

    O código do idioma escolhe a variante: o português vai como "Portuguese (pt-BR)", português do Brasil.
    No modelo oficial, pt-BR e pt-PT têm o mesmo nome ("Portuguese") e só o código muda.
    tgt_code só é usado nas conferências, para comparar com outra variante."""
    s, t = LANGS[src], LANGS[tgt]
    t_code = tgt_code or t.mt_code
    return (
        "<start_of_turn>user\n"
        f"You are a professional {s.mt_name} ({s.mt_code}) to {t.mt_name} ({t_code}) translator. "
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


_OBRIGADO = re.compile(r"((?:^|[.!?…,;:]\s+|\bmuit[íi]ssimo\s+|\bmuito\s+|\b(?:e|mas)\s+))(obrigad)([oa])\b(?!\s+a\s+\w+[aei]r\b)", re.I)


def concorda_genero(texto: str, lang: str, genero: Optional[str]) -> str:
    """Mulher agradece com "obrigada", homem com "obrigado". O tradutor não sabe quem fala e costuma escrever
    sempre no masculino. Só mexe no agradecimento; "foi obrigado a sair" fica como está."""
    if lang != "pt" or genero not in ("M", "F"):
        return texto
    fim = "a" if genero == "F" else "o"
    return _OBRIGADO.sub(lambda m: m.group(1) + m.group(2) + (fim.upper() if m.group(3).isupper() else fim), texto)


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


_JOB = None


def _morre_com_o_pai(proc: subprocess.Popen) -> None:
    """Windows: amarra o processo do tradutor ao programa. Se o programa fechar ou travar,
    o Windows encerra o tradutor junto (senão ele ficaria ocupando a placa de vídeo)."""
    global _JOB
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in
                        ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                         "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO_COUNTERS),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        if _JOB is None:
            job = k32.CreateJobObjectW(None, None)
            if not job:
                return
            info = EXTENDED()
            info.BasicLimitInformation.LimitFlags = 0x2000      # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
                return
            _JOB = job
        ok = k32.AssignProcessToJobObject(_JOB, wintypes.HANDLE(int(proc._handle)))
        log.info("tradutor amarrado ao programa: %s", bool(ok))
    except Exception:  # noqa: BLE001
        log.debug("não amarrei o tradutor ao programa", exc_info=True)


@contextlib.contextmanager
def _filho_sem_caixa_de_erro():
    """Windows: o processo criado aqui dentro não abre janela de erro do sistema.

    Sem isto, um motor que não acha uma biblioteca (DLL) ou que trava abre uma janela do Windows e fica
    parado esperando um clique, e o programa ficaria esperando junto. O processo filho herda este modo
    no momento em que é criado; o modo do próprio programa volta ao que era logo em seguida."""
    if sys.platform != "win32":
        yield
        return
    antigo = None
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        antigo = k32.SetErrorMode(0x0001 | 0x0002 | 0x8000)   # FAILCRITICALERRORS | NOGPFAULTERRORBOX | NOOPENFILEERRORBOX
        k32.SetErrorMode(antigo | 0x0001 | 0x0002 | 0x8000)
    except Exception:  # noqa: BLE001
        log.debug("não mudei o modo de erro", exc_info=True)
    try:
        yield
    finally:
        if antigo is not None:
            try:
                ctypes.windll.kernel32.SetErrorMode(antigo)
            except Exception:  # noqa: BLE001
                pass


def nome_da_placa(linha: str) -> str:
    """'CUDA0: NVIDIA GeForce RTX 4070 (8188 MiB, 7000 MiB free)' -> 'NVIDIA GeForce RTX 4070'."""
    t = linha.split(":", 1)[1] if ":" in linha else linha
    return t.rsplit("(", 1)[0].strip() if "(" in t else t.strip()


def placa_principal(linhas: list[str]) -> str:
    """Entre as placas listadas, o nome da que o motor usa: a dedicada, se houver, senão a primeira."""
    nomes = [nome_da_placa(l) for l in linhas]
    for n in nomes:
        if any(k in n.lower() for k in ("nvidia", "geforce", "rtx", "radeon", "amd", " arc")):
            return n
    return nomes[0] if nomes else ""


def has_nvidia() -> bool:
    """Tem placa NVIDIA com driver? (procura a biblioteca do driver, sem depender de programa externo)"""
    if sys.platform == "win32":
        root = os.environ.get("SystemRoot", r"C:\Windows")
        return (Path(root) / "System32" / "nvcuda.dll").exists()
    return any(Path(p).exists() for p in ("/usr/lib/x86_64-linux-gnu/libcuda.so.1", "/usr/lib64/libcuda.so.1"))


def _path_do_motor(bindir: str) -> str:
    """PATH do motor de tradução: a pasta dele primeiro e, por último, a do próprio programa, que traz uma cópia do
    Visual C++ Runtime. O Windows só chega nela se a biblioteca não estiver instalada no sistema."""
    partes = [bindir, os.environ.get("PATH", "")]
    base = getattr(sys, "_MEIPASS", None)
    if base:
        partes += [base, os.path.join(base, "PySide6")]
    return os.pathsep.join(p for p in partes if p)


def list_gpu_devices(server_exe: str | Path, timeout: float = 120.0) -> list[str]:
    """Placas de vídeo que este motor de tradução consegue usar (saída de --list-devices).

    O prazo é longo por causa da primeira vez: o antivírus confere mais de 1 GB de bibliotecas antes de deixar abrir."""
    exe = Path(server_exe)
    env = dict(os.environ)
    env["PATH"] = _path_do_motor(str(exe.parent))
    if sys.platform != "win32":
        env["LD_LIBRARY_PATH"] = str(exe.parent) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
    kw = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
    try:
        with _filho_sem_caixa_de_erro():
            p = subprocess.Popen([str(exe), "--list-devices"], cwd=str(exe.parent), env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
        try:
            so, se = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            raise
        r = subprocess.CompletedProcess(p.args, p.returncode, so, se)
    except Exception as e:  # noqa: BLE001
        log.warning("não consegui listar placas com %s: %s", exe, e)
        return []
    txt = (r.stdout or b"").decode("utf-8", "ignore") + "\n" + (r.stderr or b"").decode("utf-8", "ignore")
    if r.returncode != 0:
        log.warning("%s --list-devices saiu com o código %s", exe.parent.name, r.returncode)
    devs, dentro = [], False
    for linha in txt.splitlines():
        if "Available devices" in linha:
            dentro = True
            continue
        if dentro:
            l = linha.strip()
            if l and "(none)" not in l and ":" in l:
                devs.append(l)
    log.info("placas que o motor %s enxerga: %s", exe.parent.name, devs or "nenhuma")
    return devs


VC_REDIST = "https://aka.ms/vs/17/release/vc_redist.x64.exe"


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
        self.gpu_name = ""            # nome da placa em uso (quem liga o tradutor preenche)
        self.ms_frase = 0.0           # tempo medido de uma frase curta, depois de aquecido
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
        # 1024 fichas por pedido sobram: o maior trecho (12 s de fala) mais a tradução não passa de umas 700
        cmd = self.cmd_prefix + [str(self.server_exe), "-m", str(self.model_path), "--host", "127.0.0.1", "--port", str(self.port),
               "-c", str(1024 * self.parallel), "-np", str(self.parallel), "--no-webui", "--offline",
               "--swa-full",      # guarda o começo do pedido (igual em toda frase) em vez de reprocessar
               "--cache-ram", "0"]        # sem isto o servidor vai guardando os pedidos antigos, até 8 GB de memória
        threads = self.threads
        if self.device == "cpu":
            # lê o modelo direto para a memória: aberto pelo mapa do Windows ele fica nela duas vezes (2 GB à toa)
            cmd += ["-dev", "none", "--load-mode", "none", "-ub", "128"]
            if threads <= 0:       # no processador, usa os núcleos que houver (o padrão do servidor usa metade)
                n = os.cpu_count() or 4
                threads = n if n <= 4 else n // 2
        if threads > 0:
            cmd += ["-t", str(threads)]
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            cmd += ["--log-file", str(self.log_path)]
        env = dict(os.environ)
        bindir = str(self.server_exe.parent)
        env["PATH"] = _path_do_motor(bindir)
        if sys.platform != "win32":
            env["LD_LIBRARY_PATH"] = bindir + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        kw = {}
        if sys.platform == "win32":
            kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
            if self.device == "cpu":          # no processador ele ocupa todos os núcleos: fica atrás do som e do vMix
                kw["creationflags"] |= 0x00004000      # BELOW_NORMAL_PRIORITY_CLASS
        log.info("subindo tradutor: %s", " ".join(cmd))
        with _filho_sem_caixa_de_erro():
            self.proc = subprocess.Popen(cmd, cwd=bindir, env=env, stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
        _morre_com_o_pai(self.proc)
        atexit.register(self.stop)
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None:
                rc = self.proc.returncode
                if rc is not None and (rc & 0xFFFFFFFF) == 0xC0000135:      # o Windows não achou uma DLL
                    if self.device == "cpu":
                        raise RuntimeError("O tradutor não abriu porque falta o Microsoft Visual C++ Redistributable "
                                           f"(x64) neste Windows. Instale por {VC_REDIST} e tente de novo.")
                    raise RuntimeError("faltou uma biblioteca da placa de vídeo")
                raise RuntimeError(f"O tradutor (llama-server) fechou ao iniciar, código {rc}. "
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
        self.gpu_layers = -1
        if self.device == "cpu":
            self.backend = "CPU"
            return
        self.backend = "?"
        if not self.log_path or not self.log_path.exists():
            return
        try:
            txt = self.log_path.read_text(encoding="utf-8", errors="ignore")[-200000:]
        except Exception:
            return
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

    def translate(self, texto: str, src: str, tgt: str, timeout: float = 20.0, tgt_code: Optional[str] = None,
                  antes: tuple[str, str] = ("", "")) -> str:
        """antes = (o que a pessoa já disse desta frase, a tradução que o público já ouviu). A fala é traduzida em pedaços:
        com o começo da frase à vista, o tradutor continua de onde parou, em vez de tratar cada pedaço como outra frase."""
        texto = (texto or "").strip()
        if not texto or src == tgt:
            return texto
        origem, dito = antes
        if origem and dito:
            t0 = time.time()
            # sem espaço no fim: para o modelo o espaço faz parte da palavra seguinte, e com ele sobrando a continuação sai torta
            saida = self._completa(build_prompt(f"{origem} {texto}", src, tgt, tgt_code) + dito, len(texto), tgt, timeout)
            saida = saida.lstrip(" ,;，；")
            if len(saida) >= 0.3 * len(texto) * letras_por_segundo(tgt) / letras_por_segundo(src):
                return saida
            timeout = max(2.0, timeout - (time.time() - t0))     # engoliu o pedaço (acontece): traduz ele sozinho
        return self._completa(build_prompt(texto, src, tgt, tgt_code), len(texto), tgt, timeout)

    def continua(self, fonte: str, dito: str, src: str, tgt: str, timeout: float = 20.0) -> str:
        """A tradução de `fonte`, obrigada a começar por `dito` (o que o público já ouviu). Devolve só o que vem depois.
        É a base da tradução simultânea: a frase é traduzida de novo a cada pedaço, sem desdizer o que já foi dito."""
        fonte, dito = (fonte or "").strip(), (dito or "").strip()
        if not fonte or src == tgt:
            return fonte
        # sem espaço no fim: para o modelo o espaço faz parte da palavra seguinte, e com ele sobrando a continuação sai torta
        return self._completa(build_prompt(fonte, src, tgt) + dito, len(fonte) - len(dito), tgt, timeout).lstrip(" ,;，；")

    def _completa(self, prompt: str, letras: int, tgt: str, timeout: float) -> str:
        body = {
            "prompt": prompt,
            "n_predict": int(min(400, 60 + 3 * max(0, letras))),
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

    def translate(self, texto: str, src: str, tgt: str, timeout: float = 20.0, antes: tuple[str, str] = ("", "")) -> str:
        self.calls.append((texto, src, tgt))
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            raise RuntimeError("falha simulada do tradutor")
        return self.tabela.get((texto.strip(), tgt), f"[{tgt}] {texto.strip()}")

    def continua(self, fonte: str, dito: str, src: str, tgt: str, timeout: float = 20.0) -> str:
        inteiro = self.translate(fonte, src, tgt, timeout)
        return inteiro[len(dito):].lstrip() if dito and inteiro.startswith(dito) else inteiro
