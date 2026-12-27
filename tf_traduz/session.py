"""Sessão de trabalho: junta configuração, modelos, motor, tradutor e dispositivos de áudio."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from . import audio_io, models
from .config import AppConfig
from .engine import Engine
from .langs import LANGS
from .mt import MODEL_FILE, LlamaTranslator, find_server, list_gpu_devices, placa_principal
from .paths import logs_dir

log = logging.getLogger("tf_traduz.session")


class Session:
    def __init__(self, cfg: AppConfig, models_dir: Path, translator=None, engine: Optional[Engine] = None):
        self.cfg = cfg
        self.models_dir = Path(models_dir)
        self.engine: Optional[Engine] = engine      # só os testes passam um motor pronto
        self.translator = translator
        self._own_translator = translator is None
        self.inp = None
        self.outs: dict[str, object] = {}
        self._out_key: dict[str, tuple] = {}
        self.out_err: dict[str, str] = {}
        self.in_err = ""
        self.running = False
        self.mt_note = ""
        self._lock = threading.RLock()
        self.file_done = False

    # ------------------------------------------------------------------ modelos
    def needed_assets(self) -> list[models.Asset]:
        return models.needed(self.cfg.langs(), self.cfg.mt_pref)

    def missing_assets(self) -> list[models.Asset]:
        return models.missing(self.needed_assets(), self.models_dir)

    # ------------------------------------------------------------------ preparo (demorado: roda fora da tela)
    def prepare(self, progress: Optional[Callable[[str], None]] = None) -> None:
        say = progress or (lambda s: None)
        with self._lock:
            if self.translator is None:
                say("Ligando o tradutor… (na primeira vez a placa de vídeo pode levar alguns minutos)")
                self.translator = self._start_translator()
            elif hasattr(self.translator, "alive") and not self.translator.alive():
                say("Religando o tradutor…")
                self.translator.start()
            if self.engine is None:
                self.engine = Engine(self.cfg.engine_cfg(), self.models_dir, translator=self.translator)
                self.engine.set_channels(self.cfg.channels)
                self.engine.load(say)
            else:
                self.engine.translator = self.translator
            say("Pronto")

    def _start_translator(self):
        """Liga o tradutor tentando, em ordem: placa NVIDIA (CUDA), placa de vídeo (Vulkan), processador.

        Cada tentativa só vale depois de traduzir duas frases de verdade: a primeira carrega e aquece,
        a segunda mede a velocidade. Se algo falhar, passa para a próxima sem incomodar ninguém."""
        model = self.models_dir / "tradutor" / MODEL_FILE
        logf = logs_dir() / "tradutor.log"
        falhas: list[tuple[str, str]] = []
        for variant, device in models.translator_chain(self.cfg.mt_pref):
            exe = find_server(models.llama_dir(self.models_dir, variant))
            if exe is None:
                falhas.append((variant, "o motor de tradução não está instalado"))
                continue
            placa = ""
            if device == "auto":
                devs = list_gpu_devices(exe)
                if not devs:
                    falhas.append((variant, "nenhuma placa de vídeo que este motor consiga usar"))
                    continue
                placa = placa_principal(devs)
            tr = LlamaTranslator(exe, model, logf, parallel=4 if device == "auto" else 2, device=device)
            # A primeira vez pode demorar: no processador pela lentidão; numa placa mais nova que este motor
            # (série RTX 50), porque o driver da NVIDIA traduz o motor para a placa e guarda o resultado.
            espera = 300.0
            try:
                tr.start(timeout=900.0 if variant == "win-cuda" else 300.0)
                tr.translate("Good morning everyone.", "en", "pt", timeout=espera)
                t0 = time.time()
                tr.translate("Thank you very much for coming today.", "en", "pt", timeout=espera)
                tr.ms_frase = (time.time() - t0) * 1000
                if device == "auto" and tr.gpu_layers == 0:
                    raise RuntimeError("o modelo não coube na memória da placa de vídeo")
            except Exception as e:  # noqa: BLE001
                log.warning("tradutor %s (%s) não serviu: %s", variant, device, e)
                tr.stop()
                falhas.append((variant, str(e)))
                continue
            if tr.backend == "?":
                tr.backend = "GPU" if device == "auto" else "CPU"
            tr.gpu_name = placa
            log.info("tradutor: %s, %s %s, %.0f ms por frase curta", variant, tr.backend, placa, tr.ms_frase)
            if device == "cpu":
                self.mt_note = ("Tradução no processador (escolhido nos Ajustes)." if self.cfg.mt_pref == "cpu" else
                                "Nenhuma placa de vídeo pôde ser usada: a tradução está no processador (mais lenta).")
            elif tr.ms_frase > 2500:
                self.mt_note = (f"A tradução está lenta ({tr.ms_frase / 1000:.1f} s por frase). "
                                "A placa de vídeo está ocupada com outro programa?").replace(".", ",", 1)
            else:
                self.mt_note = ""
            if falhas:
                log.info("tentativas anteriores: %s", falhas)
            return tr
        log.error("nenhum motor de tradução subiu: %s", falhas)
        raise RuntimeError("Não consegui ligar o tradutor: " + (falhas[-1][1] if falhas else "nenhum motor disponível"))

    # ------------------------------------------------------------------ partida e parada
    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            if self.engine is None:
                raise RuntimeError("Sessão não preparada")
            eng = self.engine
            ecfg = self.cfg.engine_cfg()
            eng.cfg.delay_s, eng.cfg.extra_langs, eng.cfg.match_level = ecfg.delay_s, ecfg.extra_langs, ecfg.match_level
            eng.segmenter.cfg.min_silence = ecfg.seg.min_silence
            eng.set_channels(self.cfg.channels)
            self.in_err = ""
            self.file_done = False
            eng.start()
            self._sync_outputs()
            try:
                if self.cfg.input_file:
                    x = audio_io.load_audio_file(self.cfg.input_file)
                    self.inp = audio_io.FileSource(x, eng.push, on_done=self._file_done)
                    self.inp.start()
                else:
                    dev = audio_io.find(self.cfg.input_device, "input")
                    if dev is None:
                        raise RuntimeError("Escolha a entrada do Original" if not self.cfg.input_device
                                           else f"Entrada não encontrada: {self.cfg.input_device}")
                    self.inp = audio_io.InputStream(dev, self.cfg.input_ch, eng.push)
                    self.inp.start()
            except Exception as e:  # noqa: BLE001
                self.in_err = str(e)
                self._stop_outputs()
                eng.stop()
                raise
            self.running = True

    def _file_done(self) -> None:
        self.file_done = True

    def stop(self) -> None:
        with self._lock:
            if self.inp is not None:
                try:
                    self.inp.stop()
                except Exception:  # noqa: BLE001
                    log.exception("erro ao parar a entrada")
                self.inp = None
            self._stop_outputs()
            if self.engine is not None:
                self.engine.stop()
            self.running = False

    def shutdown(self) -> None:
        self.stop()
        if self.translator is not None and self._own_translator:
            try:
                self.translator.stop()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ saídas
    def _stop_outputs(self) -> None:
        for o in self.outs.values():
            try:
                o.stop()
            except Exception:  # noqa: BLE001
                log.exception("erro ao parar saída")
        self.outs.clear()
        self._out_key.clear()

    def _sync_outputs(self) -> None:
        """Abre/fecha as saídas para bater com a configuração dos canais."""
        eng = self.engine
        ids = {c.id for c in self.cfg.channels}
        for cid in list(self.outs):
            if cid not in ids:
                self.outs.pop(cid).stop()
                self._out_key.pop(cid, None)
        for c in self.cfg.channels:
            ch = eng.channel(c.id)
            if ch is None:
                continue
            key = (c.device, c.out_ch, id(ch))
            if self._out_key.get(c.id) == key and c.id in self.outs:
                continue
            if c.id in self.outs:
                self.outs.pop(c.id).stop()
            self.out_err.pop(c.id, None)
            out = None
            if c.device:
                dev = audio_io.find(c.device, "output")
                if dev is None:
                    self.out_err[c.id] = "Saída não encontrada"
                else:
                    try:
                        out = audio_io.OutputStream(dev, c.out_ch, ch.render)
                        out.start()
                    except Exception as e:  # noqa: BLE001
                        log.exception("não abriu a saída %s", c.device)
                        self.out_err[c.id] = f"Não abriu: {e}"
                        out = None
            if out is None:
                out = audio_io.NullOutput(ch.render)
                out.start()
            self.outs[c.id] = out
            self._out_key[c.id] = key

    def apply_channels(self) -> None:
        """Depois de editar canais (volume, saída, idioma, novo canal...)."""
        with self._lock:
            if self.engine is None:
                return
            self.engine.set_channels(self.cfg.channels)
            if self.running:
                self._sync_outputs()

    # ------------------------------------------------------------------ tela
    def snapshot(self) -> dict:
        eng = self.engine
        snap = eng.snapshot() if eng is not None else {"running": False, "in_level": 0.0, "speaking": False,
                                                       "lang": None, "gender": None, "f0": 0.0, "text": "",
                                                       "text_lang": None, "channels": [], "stats": {}, "errors": [],
                                                       "candidates": []}
        snap["running"] = self.running
        snap["in_err"] = self.in_err
        snap["out_err"] = dict(self.out_err)
        snap["mt_backend"] = getattr(self.translator, "backend", "") if self.translator is not None else ""
        snap["mt_gpu"] = getattr(self.translator, "gpu_name", "") if self.translator is not None else ""
        snap["mt_note"] = self.mt_note
        snap["file_done"] = self.file_done
        if self.inp is not None and hasattr(self.inp, "overflows"):
            snap["in_overflows"] = self.inp.overflows
        if self.running:
            # dispositivo que some no meio do uso (cabo USB solto, cabo virtual removido)
            if self.inp is not None and not self.cfg.input_file and not self.inp.active():
                snap["in_err"] = "A entrada parou. O dispositivo foi desconectado?"
            for cid, o in self.outs.items():
                if not o.active() and cid not in snap["out_err"]:
                    snap["out_err"][cid] = "A saída parou. O dispositivo foi desconectado?"
        return snap
