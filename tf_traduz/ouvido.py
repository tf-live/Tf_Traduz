"""Reconhecimento de fala na placa de vídeo.

Um programa à parte (tf-ouvido, feito com o whisper.cpp) usa as mesmas bibliotecas do tradutor: a mesma pasta serve para a
placa NVIDIA (CUDA), para qualquer placa (Vulkan) ou para o processador. A conversa é pela entrada e saída dele, sem rede.
Se ele travar, o som não para: a frase é pulada e a sessão o liga de novo."""
from __future__ import annotations

import atexit
import json
import logging
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional

import numpy as np

from .mt import _filho_sem_caixa_de_erro, _morre_com_o_pai, _path_do_motor
from .paths import resource_path
from .stt import Ouvida, limpa_texto

log = logging.getLogger("tf_traduz.ouvido")

MODELO = "ouvido/ggml-large-v3-turbo-q5_0.bin"
PROVA = ("packaging/prova.wav", "pt", "bom dia a todos hoje vamos falar de tecnologia e de pessoas")


def acha_programa() -> Optional[Path]:
    """O tf-ouvido que veio com o programa (ou o indicado em TF_OUVIDO, nos testes)."""
    env = os.environ.get("TF_OUVIDO")
    nome = "tf-ouvido.exe" if sys.platform == "win32" else "tf-ouvido"
    for p in ([Path(env)] if env else []) + [resource_path(f"nativo/{nome}")]:
        if p.is_file():
            return p
    return None


class Ouvido:
    def __init__(self, exe: str | Path, modelo: str | Path, pasta: str | Path, placa: bool = True, fios: int = 0,
                 log_path: Optional[str | Path] = None):
        self.exe, self.modelo, self.pasta = Path(exe), Path(modelo), Path(pasta)
        self.placa = placa
        self.fios = int(fios) or max(2, min(8, (os.cpu_count() or 4) // 2))
        self.log_path = Path(log_path) if log_path else None
        self.proc: Optional[subprocess.Popen] = None
        self._respostas: "queue.Queue" = queue.Queue()
        self._lock = threading.Lock()
        self._n = 0
        self.onde = ""                # "gpu" | "igpu" | "cpu"
        self.nome = ""                # nome da placa
        self.ms_prova = 0.0           # tempo medido de uma frase, depois de aquecido
        self.espera = 30.0 if placa else 180.0

    # ------------------------------------------------------------------ processo
    def start(self, timeout: float = 180.0) -> None:
        self.stop()
        if not self.modelo.is_file():
            raise FileNotFoundError(f"Modelo de reconhecimento não encontrado: {self.modelo}")
        cmd = [str(self.exe), "--modelo", str(self.modelo), "--fios", str(self.fios)]
        if not self.placa:
            cmd += ["--processador"]
        env = dict(os.environ)
        env["PATH"] = _path_do_motor(str(self.pasta))
        if sys.platform != "win32":
            env["LD_LIBRARY_PATH"] = str(self.pasta) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        kw = {}
        if sys.platform == "win32":
            kw["creationflags"] = 0x08000000 | (0 if self.placa else 0x00004000)      # sem janela; no processador, atrás do som
        log.info("ligando o ouvido: %s (em %s)", " ".join(cmd), self.pasta)
        diario = open(self.log_path, "wb") if self.log_path else subprocess.DEVNULL
        fila: "queue.Queue" = queue.Queue()
        try:
            with _filho_sem_caixa_de_erro():
                # trabalha dentro da pasta do motor: é ali que ele acha as bibliotecas (ggml-cuda.dll e companhia)
                p = subprocess.Popen(cmd, cwd=str(self.pasta), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=diario, **kw)
        finally:
            if diario is not subprocess.DEVNULL:
                diario.close()
        self.proc, self._respostas = p, fila
        _morre_com_o_pai(p)
        atexit.register(self.stop)
        threading.Thread(target=self._leitor, args=(p, fila), name="ouvido", daemon=True).start()
        r = self._espera(timeout)
        if not r.get("pronto"):
            self.stop()
            raise RuntimeError(r.get("erro") or "o reconhecimento não respondeu")
        self.onde, self.nome = r.get("tipo", ""), r.get("nome", "")
        log.info("ouvido pronto: %s %s, %.0f ms para ligar", self.onde, self.nome, r.get("ms", 0))

    @staticmethod
    def _leitor(p: subprocess.Popen, fila: "queue.Queue") -> None:
        try:
            for linha in p.stdout:
                fila.put(linha)
        except (OSError, ValueError):
            pass
        fila.put(None)

    def _espera(self, timeout: float) -> dict:
        try:
            linha = self._respostas.get(timeout=timeout)
        except queue.Empty:
            self.stop()               # travou: quem cuida da sessão liga de novo
            raise TimeoutError("o reconhecimento de fala não respondeu a tempo") from None
        if linha is None:
            p = self.proc
            rc = p.wait(5) if p else None
            self.stop()
            falta = rc is not None and (rc & 0xFFFFFFFF) == 0xC0000135
            raise RuntimeError("faltou uma biblioteca para o reconhecimento" if falta else
                               f"o reconhecimento de fala fechou sozinho (código {rc})")
        return json.loads(linha.decode("utf-8", "replace"))

    def alive(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def stop(self) -> None:
        p, self.proc = self.proc, None
        if p is None:
            return
        try:
            p.stdin.close()           # é o sinal para ele terminar
        except (OSError, ValueError):
            pass
        try:
            p.wait(1.0)
        except Exception:  # noqa: BLE001
            try:
                p.kill()
            except OSError:
                pass

    # ------------------------------------------------------------------ escuta
    def _pede(self, op: str, x16: np.ndarray, candidatos: dict[str, float] | list[str], idioma: str = "", antes: str = "",
              vale: float = 1.0) -> dict:
        x = np.ascontiguousarray(x16, dtype=np.float32)
        langs = (",".join(f"{l}:{max(1e-9, p):.6g}" for l, p in candidatos.items()) if isinstance(candidatos, dict)
                 else ",".join(candidatos))
        antes = re.sub(r"\s+", " ", antes or "").strip()
        with self._lock:
            p = self.proc
            if p is None or p.poll() is not None:
                raise RuntimeError("o reconhecimento de fala está desligado")
            self._n += 1
            n = self._n
            cab = f"{op}\t{n}\t{len(x)}\t{langs}\t{idioma}\t{antes}\t{vale:.4g}\n"
            prazo = threading.Timer(self.espera, p.kill)      # travou no meio: derruba, e a sessão liga de novo
            prazo.daemon = True
            prazo.start()
            try:
                p.stdin.write(cab.encode("utf-8") + x.tobytes())
                p.stdin.flush()
            except (OSError, ValueError):
                pass                  # o motivo sai na leitura
            try:
                r = self._espera(self.espera + 5.0)
            finally:
                prazo.cancel()
            if r.get("id") != n or r.get("erro"):
                self.stop()
                raise RuntimeError(r.get("erro") or "o reconhecimento respondeu fora de ordem")
            return r

    @staticmethod
    def _probs(r: dict) -> dict[str, float]:
        p = {k: float(v) for k, v in (r.get("probs") or {}).items()}
        tot = sum(p.values())
        return {k: v / tot for k, v in p.items()} if tot > 0 else p

    def identify(self, x16: np.ndarray, candidates: list[str], antes: Optional[dict[str, float]] = None,
                 vale: float = 1.0) -> Ouvida:
        """Só o idioma. antes = chance de cada um antes de ouvir este trecho; vale = quanto o som dele pesa (0 a 1)."""
        r = self._pede("L", x16, antes or candidates, vale=vale)
        return Ouvida(r.get("lang", ""), "", self._probs(r), {k: float(v) for k, v in (r.get("textos") or {}).items()},
                      float(r.get("mudo", 0)))

    def transcribe(self, x16: np.ndarray, candidates: list[str], antes: Optional[dict[str, float]] = None,
                   vale: float = 1.0, contexto: str = "", lang: str = "") -> Ouvida:
        """Idioma e texto numa escuta só. lang = escreve neste idioma, sem escolher."""
        r = self._pede("T", x16, antes or candidates, idioma=lang, antes=contexto, vale=vale)
        mudo, certeza = float(r.get("mudo", 0)), float(r.get("certeza", 0))
        texto = limpa_texto(r.get("texto", ""), len(x16) / 16000.0)
        if mudo > 0.6 and certeza < -0.8:          # a regra do Whisper: provavelmente não havia fala, e o texto é inseguro
            texto = ""
        if r.get("rival"):
            log.info("dúvida de idioma: %s %s; o outro texto seria “%s”", r.get("lang"), r.get("textos"), r["rival"][:120])
        return Ouvida(r.get("lang", ""), texto, self._probs(r), {k: float(v) for k, v in (r.get("textos") or {}).items()},
                      mudo, certeza)

    # ------------------------------------------------------------------ prova de funcionamento
    def confere(self) -> None:
        """Ouve uma frase gravada, em português. Só vale se entender o idioma e quase todas as palavras: numa placa com
        problema o programa pode "funcionar" e devolver texto sem sentido."""
        import wave
        arq, lang, certo = PROVA
        with wave.open(str(resource_path(arq))) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0
        for _ in range(2):            # a primeira aquece, a segunda mede
            t0 = time.time()
            r = self.transcribe(x, [lang, "en"])
            self.ms_prova = (time.time() - t0) * 1000
        ouviu = set(re.sub(r"[^\w ]", " ", r.texto.lower()).split())
        alvo = set(certo.split())
        if r.lang != lang or len(ouviu & alvo) < 0.7 * len(alvo):
            self.stop()
            raise RuntimeError(f"o reconhecimento errou a frase de prova: {r.lang} “{r.texto[:80]}”")
