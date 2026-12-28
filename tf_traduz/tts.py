"""Voz da tradução. Supertonic 3 (31 idiomas, 5 vozes masculinas e 5 femininas) e Kokoro (mandarim)."""
from __future__ import annotations

import os
import queue
import re
import threading
from pathlib import Path
from typing import Optional

import numpy as np

from .langs import LANGS
from .numeros import falavel

SUPERTONIC_DIR = "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
KOKORO_DIR = "kokoro-multi-lang-v1_0"


def _prepara_texto(texto: str) -> str:
    t = re.sub(r"\s+", " ", texto or "").strip()
    t = t.replace("“", '"').replace("”", '"').replace("’", "'")
    return t


def divide_nucleos(n: int) -> tuple[int, int, int]:
    """Como repartir os núcleos entre as vozes: (quantas falas ao mesmo tempo, núcleos de cada, núcleos do mandarim).

    Cada idioma tem a sua fila, então duas ou três vozes podem ser pedidas juntas. A do mandarim é outro modelo, umas três
    vezes mais pesado: leva mais núcleos."""
    if n >= 16:
        return 3, 4, 6
    if n >= 8:
        return 2, 3, 4
    return 1, max(1, n // 2), max(1, n // 2)


class Tts:
    def __init__(self, models_dir: str | Path, num_threads: int = 0, juntas: int = 0):
        self.models_dir = Path(models_dir)
        j, t, tz = divide_nucleos(os.cpu_count() or 4)
        self.juntas = int(juntas) or j
        self.num_threads = int(num_threads) or t
        self.threads_zh = int(num_threads) or tz
        self._st: list = []                  # cópias da voz: cada uma fala uma frase por vez
        self._livres: "queue.LifoQueue" = queue.LifoQueue()
        self._kk = None
        self._lock_kk = threading.Lock()
        self._carga = threading.Lock()       # duas tarefas podem pedir a mesma voz: a segunda espera a primeira

    # ------------------------------------------------------------------ carga
    def has_supertonic(self) -> bool:
        return (self.models_dir / SUPERTONIC_DIR / "voice.bin").exists()

    def has_kokoro(self) -> bool:
        return (self.models_dir / KOKORO_DIR / "model.onnx").exists()

    def load_supertonic(self) -> None:
        with self._carga:
            while len(self._st) < self.juntas:
                v = self._abre_supertonic()
                self._st.append(v)
                self._livres.put(v)

    def load_kokoro(self) -> None:
        """Voz do mandarim (leva alguns segundos). Se já estiver carregando em outra tarefa, só espera."""
        with self._carga:
            if self._kk is None:
                self._kk = self._abre_kokoro()

    def _abre_supertonic(self):
        import sherpa_onnx
        d = self.models_dir / SUPERTONIC_DIR
        cfg = sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
            supertonic=sherpa_onnx.OfflineTtsSupertonicModelConfig(
                duration_predictor=str(d / "duration_predictor.int8.onnx"),
                text_encoder=str(d / "text_encoder.int8.onnx"),
                vector_estimator=str(d / "vector_estimator.int8.onnx"),
                vocoder=str(d / "vocoder.int8.onnx"),
                tts_json=str(d / "tts.json"),
                unicode_indexer=str(d / "unicode_indexer.bin"),
                voice_style=str(d / "voice.bin")),
            num_threads=self.num_threads))
        if not cfg.validate():
            raise RuntimeError("Modelo de voz Supertonic incompleto")
        return sherpa_onnx.OfflineTts(cfg)

    def _abre_kokoro(self):
        import sherpa_onnx
        d = self.models_dir / KOKORO_DIR
        cfg = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                    model=str(d / "model.onnx"), voices=str(d / "voices.bin"), tokens=str(d / "tokens.txt"),
                    lexicon=f"{d / 'lexicon-us-en.txt'},{d / 'lexicon-zh.txt'}"),
                num_threads=self.threads_zh),
            rule_fsts=f"{d / 'date-zh.fst'},{d / 'phone-zh.fst'},{d / 'number-zh.fst'}")
        if not cfg.validate():
            raise RuntimeError("Modelo de voz Kokoro incompleto")
        return sherpa_onnx.OfflineTts(cfg)

    def ready_for(self, lang_code: str) -> bool:
        lang = LANGS.get(lang_code)
        if not lang or not lang.tts:
            return False
        return self._kk is not None if lang.tts == "kokoro" else bool(self._st)

    # ------------------------------------------------------------------ fala
    def synth(self, texto: str, lang_code: str, sid: int, speed: float = 1.0) -> tuple[np.ndarray, int]:
        """Gera a fala. Devolve (amostras float32, taxa)."""
        import sherpa_onnx
        lang = LANGS[lang_code]
        texto = falavel(_prepara_texto(texto), lang_code)      # números, dinheiro, horas... por extenso
        if not texto:
            return np.zeros(0, np.float32), 48000
        speed = float(max(0.8, min(1.5, speed)))
        if lang.tts == "kokoro":
            if self._kk is None:
                self.load_kokoro()
            with self._lock_kk:
                a = self._kk.generate(texto, sid=int(sid), speed=speed)
        else:
            if not self._st:
                self.load_supertonic()
            g = sherpa_onnx.GenerationConfig()
            g.sid = int(sid)
            g.speed = speed
            g.extra = {"lang": lang.tts_lang}
            v = self._livres.get()           # espera, se todas estiverem falando
            try:
                a = v.generate(texto, g)
            finally:
                self._livres.put(v)
        return np.asarray(a.samples, dtype=np.float32), int(a.sample_rate)


class FakeTts:
    """Voz falsa para testes: um tom por idioma/gênero, com a duração proporcional ao texto."""

    @staticmethod
    def tom(lang_code: str, sid: int) -> float:
        return 200.0 + 40.0 * (sum(map(ord, lang_code)) % 7) + sid

    def ready_for(self, lang_code: str) -> bool:
        return True

    def synth(self, texto: str, lang_code: str, sid: int, speed: float = 1.0) -> tuple[np.ndarray, int]:
        dur = max(0.3, 0.06 * len(texto) / max(speed, 0.1))
        sr = 24000
        t = np.arange(int(dur * sr)) / sr
        f = self.tom(lang_code, sid)
        return (0.2 * np.sin(2 * np.pi * f * t)).astype(np.float32), sr
