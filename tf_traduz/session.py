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
from .mt import MODEL_FILE, LlamaTranslator, find_server
from .paths import logs_dir

log = logging.getLogger("tf_traduz.session")


class Session:
    def __init__(self, cfg: AppConfig, models_dir: Path, translator=None):
        self.cfg = cfg
        self.models_dir = Path(models_dir)
        self.engine: Optional[Engine] = None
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
                say("Ligando o tradutor…")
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
        variant = models.llama_variant(self.cfg.mt_pref)
        exe = find_server(models.llama_dir(self.models_dir, variant))
        if exe is None:
            raise RuntimeError("Motor de tradução não instalado")
        model = self.models_dir / "tradutor" / MODEL_FILE
        logf = logs_dir() / "tradutor.log"
        if self.cfg.mt_pref == "cpu":
            tr = LlamaTranslator(exe, model, logf, parallel=2, device="cpu")
            tr.start()
            self.mt_note = "Tradução no processador (escolhido nos Ajustes)."
            return tr
        tr = LlamaTranslator(exe, model, logf, parallel=4, device="auto")
        try:
            tr.start()
            self.mt_note = ""
        except Exception as e:  # noqa: BLE001
            log.warning("tradutor não subiu com a placa de vídeo (%s); tentando no processador", e)
            tr.stop()
            tr = LlamaTranslator(exe, model, logf, parallel=2, device="cpu")
            tr.start()
            self.mt_note = "A placa de vídeo não pôde ser usada; a tradução está no processador (mais lenta)."
        if tr.backend == "CPU" and not self.mt_note and variant != "win-cuda":
            self.mt_note = "Sem placa NVIDIA: a tradução roda no processador (mais lenta)."
        return tr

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
        snap["mt_note"] = self.mt_note
        snap["file_done"] = self.file_done
        if self.inp is not None and hasattr(self.inp, "overflows"):
            snap["in_overflows"] = self.inp.overflows
        return snap
