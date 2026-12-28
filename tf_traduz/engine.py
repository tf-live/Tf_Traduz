"""Motor do TF Traduz: recebe o áudio original e entrega, para cada canal de idioma,
o original (quando a pessoa fala aquele idioma) ou a tradução falada (quando fala outro).

Fluxo de um trecho de fala:
  início detectado -> depois de ~1,6 s descobre o idioma e se a voz é de homem ou mulher
  -> o canal daquele idioma começa a passar o original (com o atraso alvo)
  -> fim do trecho -> transcreve -> traduz para os outros idiomas -> gera a fala -> toca.
"""
from __future__ import annotations

import itertools
import logging
import os
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from .channel import ChannelOut, Item
from .dsp import SR, SR_ANA, StreamResampler, finish_tts, speech_level
from .langs import LANGS, ORDEM, voz_padrao
from .mt import concorda_genero
from .prioridade import esta_tarefa_e_pesada, trabalho_pesado
from .ring import Ring
from .segmenter import SegCfg, Segmenter

log = logging.getLogger("tf_traduz.engine")

VAD_FILE = "silero_vad_v5.onnx"
STT_DIR = "sherpa-onnx-whisper-turbo"
TAGGER_DIR = "sherpa-onnx-ced-tiny-audio-tagging-2024-04-19"
BAFINHO_DB = -18.0                   # base debaixo de voz: de 15 a 20 dB abaixo é o costume
BAFINHO_FAIXA = (-40, 0)


@dataclass
class ChannelCfg:
    id: str
    lang: str
    device: str = ""                 # nome do dispositivo de saída ("" = sem saída)
    out_ch: str = "LR"               # "LR" (os dois lados), "1", "2", "3-4"...
    volume_db: float = 0.0
    mute: bool = False
    voice_mode: str = "auto"         # auto = acompanha o palestrante | M | F
    voice_m: Optional[int] = None    # voz masculina escolhida (None = padrão do idioma)
    voice_f: Optional[int] = None
    force_original: bool = False
    bed_on: bool = False             # bafinho: original baixinho por baixo da tradução, fazendo a base
    bed_db: float = BAFINHO_DB       # volume do bafinho (0 dB = igual ao original em volume normal)


@dataclass
class EngineCfg:
    delay_s: float = 2.5             # atraso alvo dos canais de idioma
    early_s: float = 1.6             # quanto de fala ouvir antes de decidir o idioma
    timeout_s: float = 12.0          # tradução que passar disso vira original
    max_lag_s: float = 25.0          # atraso máximo: acima disso descarta frases para alcançar
    extra_langs: list[str] = field(default_factory=list)   # idiomas que podem ser falados além dos canais
    stt_threads: int = 0             # 0 = automático
    tts_threads: int = 0
    match_level: bool = True         # iguala o volume da tradução ao da fala original
    seg: SegCfg = field(default_factory=SegCfg)


@dataclass
class Segment:
    id: int
    onset16: int
    contiguous: bool
    end16: Optional[int] = None
    lang_early: Optional[str] = None
    lang: Optional[str] = None
    gender: Optional[str] = None
    f0: float = 0.0
    text: str = ""
    early_sent: bool = False
    final_done: bool = False
    t_start: float = 0.0
    t_end: float = 0.0


def auto_threads() -> tuple[int, int]:
    n = os.cpu_count() or 4
    return max(2, min(8, n // 2)), max(1, min(4, n // 4))


class Engine:
    def __init__(self, cfg: Optional[EngineCfg] = None, models_dir: Optional[str | Path] = None,
                 translator=None, stt=None, tts=None, gender=None,
                 frame_fn: Optional[Callable[[np.ndarray], bool]] = None):
        self.cfg = cfg or EngineCfg()
        self.models_dir = Path(models_dir) if models_dir else None
        self.translator = translator
        self.stt = stt
        self.tts = tts
        self.gender = gender
        self._frame_fn = frame_fn
        self.ring = Ring(120.0, SR)
        self.ring16 = Ring(90.0, SR_ANA)
        self._rs = StreamResampler(SR, SR_ANA)
        self.segmenter: Optional[Segmenter] = None
        self.channels: list[ChannelOut] = []
        self.ch_cfg: dict[str, ChannelCfg] = {}
        self.candidates: list[str] = []
        self._segs: dict[int, Segment] = {}
        self._lock = threading.RLock()
        self._q: "queue.PriorityQueue" = queue.PriorityQueue()
        self._seq = itertools.count()
        self._stt_thread: Optional[threading.Thread] = None
        self._pump_thread: Optional[threading.Thread] = None
        self._in_q: "queue.Queue" = queue.Queue(maxsize=400)
        self._pool: Optional[ThreadPoolExecutor] = None
        self._jobs = 0
        self._jobs_cv = threading.Condition()
        self.running = False
        # estado para a tela
        self.in_level = 0.0
        self.current_lang: Optional[str] = None
        self.current_gender: Optional[str] = None
        self.current_f0 = 0.0
        self.last_text = ""
        self.last_lang: Optional[str] = None
        self._last_speech_t = 0.0
        self._last_seg_end_t = 0.0
        self._last_end16: Optional[int] = None
        self._incerto_desde: Optional[int] = None   # voltou a falar depois de uma pausa e o idioma ainda não saiu
        self._speech_rms = 0.0
        self._err_t = 0.0
        self.errors: list[str] = []
        self.stats = {"segs": 0, "stt_ms": 0.0, "mt_ms": 0.0, "tts_ms": 0.0, "total_ms": 0.0,
                      "mt_fail": 0, "dropped": 0, "in_overflow": 0}

    # ------------------------------------------------------------------ carga dos modelos
    def load(self, progress: Optional[Callable[[str], None]] = None) -> None:
        say = progress or (lambda s: None)
        st, tt = auto_threads()
        st = self.cfg.stt_threads or st
        tt = self.cfg.tts_threads or tt
        md = self.models_dir
        if self.stt is None:
            say("Carregando o reconhecimento de fala…")
            from .stt import Stt
            with trabalho_pesado("reconhecimento"):
                self.stt = Stt(md / STT_DIR, num_threads=st)
        if self.gender is None:
            say("Carregando o detector de voz masculina/feminina…")
            from .gender import GenderDetector
            self.gender = GenderDetector(md / TAGGER_DIR if md else None)
        if self.tts is None:
            say("Carregando as vozes…")
            from .tts import Tts
            self.tts = Tts(md, num_threads=tt)
            if self.tts.has_supertonic():
                with trabalho_pesado("vozes"):
                    self.tts.load_supertonic()
        if self.segmenter is None:
            say("Carregando o detector de fala…")
            vad = str(md / VAD_FILE) if md else ""
            self.segmenter = Segmenter(vad, self.cfg.seg, on_start=self._on_start, on_end=self._on_end,
                                       frame_fn=self._frame_fn)
        self.load_voices()

    def load_voices(self, espera: bool = True) -> None:
        """Carrega a voz do mandarim se algum canal usa. Leva alguns segundos: com espera=False vai em segundo plano,
        para adicionar o idioma com o programa no ar sem travar a tela."""
        if self.tts is None or not hasattr(self.tts, "load_kokoro") or self.tts.ready_for("zh"):
            return
        if not any(LANGS[c.lang].tts == "kokoro" for c in self.ch_cfg.values() if c.lang in LANGS):
            return
        if not self.tts.has_kokoro():
            return

        def carrega():
            try:
                with trabalho_pesado("voz do mandarim"):
                    self.tts.load_kokoro()
            except Exception as e:  # noqa: BLE001
                self._error(f"Voz do mandarim não carregou: {e}")
        if espera:
            carrega()
        else:
            threading.Thread(target=carrega, name="voz-mandarim", daemon=True).start()

    # ------------------------------------------------------------------ canais
    def set_channels(self, cfgs: list[ChannelCfg]) -> None:
        with self._lock:
            old = {c.cid: c for c in self.channels}
            new: list[ChannelOut] = []
            for c in cfgs:
                ch = old.get(c.id)
                if ch is None or ch.lang != c.lang:
                    ch = ChannelOut(c.id, c.lang, self.ring, self.cfg.delay_s, self.cfg.timeout_s)
                ch.delay = int(self.cfg.delay_s * SR)
                ch.timeout = int(self.cfg.timeout_s * SR)
                ch.set_volume_db(c.volume_db)
                ch.mute = c.mute
                ch.force_original = c.force_original
                ch.set_bed(c.bed_on, c.bed_db)
                new.append(ch)
            self.channels = new
            self.ch_cfg = {c.id: c for c in cfgs}
            langs = []
            for code in [c.lang for c in cfgs] + list(self.cfg.extra_langs):
                if code in LANGS and code not in langs:
                    langs.append(code)
            if len(langs) < 2:
                # um idioma só não deixa escolha: sem saber o que pode ser falado, considera todos
                langs = list(ORDEM)
            self.candidates = langs
        self.load_voices(espera=False)

    def channel(self, cid: str) -> Optional[ChannelOut]:
        for ch in self.channels:
            if ch.cid == cid:
                return ch
        return None

    # ------------------------------------------------------------------ partida e parada
    def start(self) -> None:
        if self.running:
            return
        if self.segmenter is None:
            raise RuntimeError("Modelos não carregados (chame load antes)")
        if self._stt_thread is not None and self._stt_thread.is_alive():
            self._stt_thread.join(timeout=30)     # ainda terminando a última transcrição da partida anterior
        self.segmenter.reset()
        self._segs.clear()
        # memória e posições começam do zero a cada partida (o detector também recomeça em zero)
        self.ring = Ring(120.0, SR)
        self.ring16 = Ring(90.0, SR_ANA)
        self._rs = StreamResampler(SR, SR_ANA)
        for ch in self.channels:
            ch.ring = self.ring
            ch.clear()
        for q_ in (self._in_q, self._q):          # sobras da partida anterior não valem para esta
            while True:
                try:
                    q_.get_nowait()
                except queue.Empty:
                    break
        with self._jobs_cv:
            self._jobs = 0
        self.current_lang = None
        self.current_gender = None
        self._last_end16 = None
        self._incerto_desde = None
        self.running = True
        self._pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="traduz", initializer=esta_tarefa_e_pesada)
        self._stt_thread = threading.Thread(target=self._stt_loop, name="stt", daemon=True)
        self._stt_thread.start()
        self._pump_thread = threading.Thread(target=self._pump_loop, name="pump", daemon=True)
        self._pump_thread.start()

    def stop(self) -> None:
        if not self.running:
            return
        self.running = False
        try:
            self._in_q.put_nowait(None)
        except queue.Full:
            pass
        self._q.put((-1, next(self._seq), "stop", None))
        if self._pump_thread:
            self._pump_thread.join(timeout=3)
        if self._stt_thread:
            self._stt_thread.join(timeout=0.3)    # se estiver no meio de uma transcrição, ela acaba sozinha
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)
        self._pool = None
        with self._jobs_cv:
            self._jobs = 0
            self._jobs_cv.notify_all()

    # ------------------------------------------------------------------ entrada de áudio
    def push(self, block48: np.ndarray) -> None:
        """Chamado pela placa de som (não pode demorar): só enfileira."""
        try:
            self._in_q.put_nowait(block48)
        except queue.Full:
            self.stats["in_overflow"] += 1

    def _pump_loop(self) -> None:
        while self.running:
            try:
                b = self._in_q.get(timeout=0.2)
            except queue.Empty:
                continue
            if b is None:
                break
            try:
                self.feed(b)
            except Exception:  # noqa: BLE001
                log.exception("erro ao processar a entrada")

    def feed(self, block48: np.ndarray) -> None:
        """Processa um bloco do original (48 kHz mono). Uso direto: testes e modo arquivo."""
        x = np.asarray(block48, dtype=np.float32)
        if not len(x):
            return
        self.in_level = float(np.max(np.abs(x)))
        self.ring.write(x)
        x16 = self._rs.process(x)
        if len(x16):
            self.ring16.write(x16)
            self.segmenter.feed(x16)
            if self.segmenter.speech_now:
                self._last_speech_t = time.time()
            self._check_early()

    def flush(self) -> None:
        """Fim da entrada (arquivo acabou): fecha o trecho aberto."""
        self.segmenter.flush()

    def _check_early(self) -> None:
        sid = self.segmenter.open_id
        if sid is None:
            return
        seg = self._segs.get(sid)
        if seg is None or seg.early_sent:
            return
        if seg.contiguous and seg.lang_early is not None:
            seg.early_sent = True            # continuação de fala longa: já herdou a decisão, não gasta outra escuta
            return
        if self.segmenter.pos - seg.onset16 >= int(self.cfg.early_s * SR_ANA):
            seg.early_sent = True
            self._submit(0, "lid", seg)

    # ------------------------------------------------------------------ eventos do detector de fala
    def _on_start(self, sid: int, onset16: int, contiguous: bool) -> None:
        seg = Segment(id=sid, onset16=onset16, contiguous=contiguous, t_start=time.time())
        if not contiguous and self._incerto_desde is None and (
                self._last_end16 is None or onset16 - self._last_end16 > SR_ANA):
            # voltou a falar depois de mais de 1 s de silêncio: pode ser outra pessoa, em outro idioma.
            # A luz de "idioma falado" fica apagada até a nova decisão, em vez de mostrar o idioma anterior.
            self._incerto_desde = sid
        with self._lock:
            self._segs[sid] = seg
            if len(self._segs) > 400:
                for k in sorted(self._segs)[:200]:
                    self._segs.pop(k, None)
            prev = self._segs.get(sid - 1)
            for ch in self.channels:
                it = Item(seg_id=sid, onset=onset16 * 3, contiguous=contiguous)
                if contiguous and prev is not None and prev.lang_early is not None:
                    # continuação de um corte forçado: herda a decisão, sem esperar
                    it.kind = "pass" if ch.lang == prev.lang_early else "pending"
                ch.add(it)
            if contiguous and prev is not None:
                seg.lang_early = prev.lang_early
                seg.gender = prev.gender

    def _on_end(self, sid: int, end16: int, forced: bool) -> None:
        seg = self._segs.get(sid)
        if seg is None:
            return
        seg.end16 = end16
        seg.t_end = time.time()
        self._last_seg_end_t = seg.t_end
        self._last_end16 = end16
        for ch in self.channels:
            ch.set_end(sid, end16 * 3)
        dur = (end16 - seg.onset16) / SR_ANA
        if dur < self.cfg.seg.min_speech + self.cfg.seg.preroll + self.cfg.seg.vad_min:
            seg.final_done = True
            for ch in self.channels:
                ch.decide(sid, "skip")
            return
        seg.early_sent = True
        self._submit(1, "final", seg)

    # ------------------------------------------------------------------ fila de trabalhos
    def _submit(self, prio: int, kind: str, seg: Segment) -> None:
        with self._jobs_cv:
            self._jobs += 1
        self._q.put((prio, next(self._seq), kind, seg))

    def _job_done(self) -> None:
        with self._jobs_cv:
            self._jobs = max(0, self._jobs - 1)
            self._jobs_cv.notify_all()

    def ocioso(self) -> bool:
        """Nada na fila: ninguém falando, nenhuma tradução em preparo e todos os canais já tocaram tudo."""
        return (self._jobs == 0 and (self.segmenter is None or self.segmenter.open_id is None)
                and not any(ch.items for ch in self.channels))

    def wait_idle(self, timeout: float = 120.0) -> bool:
        """Espera todos os trabalhos em andamento terminarem (para testes e modo arquivo)."""
        end = time.time() + timeout
        with self._jobs_cv:
            while self._jobs > 0:
                left = end - time.time()
                if left <= 0:
                    return False
                self._jobs_cv.wait(left)
        return True

    def _stt_loop(self) -> None:
        esta_tarefa_e_pesada()
        while True:
            prio, _, kind, seg = self._q.get()
            if kind == "stop":
                break
            try:
                if kind == "lid":
                    self._do_lid(seg)
                else:
                    self._do_final(seg)
            except Exception as e:  # noqa: BLE001
                log.exception("erro no reconhecimento do trecho %s", getattr(seg, "id", "?"))
                self._error(f"Reconhecimento falhou: {e}")
                if kind == "final" and seg is not None:
                    seg.final_done = True
                    for ch in self.channels:
                        k, _started = ch.state(seg.id)
                        if k in ("wait", "pending"):
                            ch.decide(seg.id, "pass")   # sem texto não há tradução: melhor o original
            finally:
                self._job_done()

    # ------------------------------------------------------------------ idioma (começo do trecho)
    def _do_lid(self, seg: Segment) -> None:
        if seg.final_done or not self.running:
            return
        if seg.end16 is not None:
            # a pessoa já terminou a frase antes de chegar a vez desta escuta (máquina ocupada): a
            # transcrição, que já está na fila, descobre o idioma e o texto de uma vez só
            return
        upto = seg.end16 if seg.end16 is not None else self.segmenter.pos
        n = max(0, min(int(self.cfg.early_s * SR_ANA), upto - seg.onset16))
        if n < SR_ANA // 2:
            return
        clip = self.ring16.read(seg.onset16, n)
        lang = self.stt.identify(clip, self.candidates)
        if lang not in self.candidates:
            lang = self.current_lang or (self.candidates[0] if self.candidates else None)
        self._update_gender(seg, clip)
        if seg.final_done:
            return
        seg.lang_early = lang
        with self._lock:
            self._decidiu(seg, lang)
            for ch in self.channels:
                kind, started = ch.state(seg.id)
                if kind == "wait":
                    ch.decide(seg.id, "pass" if ch.lang == lang else "pending")

    def _decidiu(self, seg: Segment, lang: Optional[str]) -> None:
        self.current_lang = lang
        if self._incerto_desde is not None and seg.id >= self._incerto_desde:
            self._incerto_desde = None

    def _update_gender(self, seg: Segment, clip: np.ndarray) -> None:
        if self.gender is None:
            return
        try:
            g, score, f0 = self.gender.detect(clip)
        except Exception:  # noqa: BLE001
            log.exception("detector de gênero falhou")
            return
        prev = self.current_gender
        recente = (seg.t_start - self._last_seg_end_t) < 4.0 if self._last_seg_end_t else False
        if g is None:
            g = seg.gender or prev
        elif abs(score) < 0.25 and prev is not None and (recente or seg.gender is not None):
            g = seg.gender or prev          # dúvida: mantém a voz que vinha usando
        seg.gender = g
        seg.f0 = f0
        self.current_gender = g
        self.current_f0 = f0

    # ------------------------------------------------------------------ texto e tradução (fim do trecho)
    def _do_final(self, seg: Segment) -> None:
        if not self.running:
            return
        n = seg.end16 - seg.onset16
        clip = self.ring16.read(seg.onset16, n)
        t0 = time.time()
        lang, text = self.stt.transcribe(clip, candidates=self.candidates)
        stt_ms = (time.time() - t0) * 1000
        if lang not in self.candidates:
            lang = seg.lang_early or self.current_lang or (self.candidates[0] if self.candidates else lang)
        self._update_gender(seg, clip)
        lvl = speech_level(clip, SR_ANA)
        if lvl > 1e-4:
            self._speech_rms = lvl if self._speech_rms <= 0 else 0.7 * self._speech_rms + 0.3 * lvl
        seg.lang = lang
        seg.text = text
        seg.final_done = True
        self.stats["segs"] += 1
        self.stats["stt_ms"] = stt_ms
        if not text:
            for ch in self.channels:
                kind, started = ch.state(seg.id)
                if not (kind == "pass" and started):
                    ch.decide(seg.id, "skip")
            return
        with self._lock:
            self._decidiu(seg, lang)
            self.last_text = text
            self.last_lang = lang
            alvo: dict[str, dict[int, list[ChannelOut]]] = {}
            for ch in self.channels:
                kind, started = ch.state(seg.id)
                if kind == "gone":
                    continue
                if ch.lang == lang:
                    if kind in ("wait", "pending"):
                        ch.decide(seg.id, "pass")
                    continue
                if kind == "pass" and started:
                    ch.append_translation_after(seg.id)     # o original já saiu: emenda a tradução
                else:
                    ch.decide(seg.id, "pending")
                sid = self._voice_for(ch.cid, seg.gender)
                alvo.setdefault(ch.lang, {}).setdefault(sid, []).append(ch)
        for tgt, groups in alvo.items():
            with self._jobs_cv:
                self._jobs += 1
            if self._pool is None:
                self._job_done()
                continue
            self._pool.submit(self._do_translate, seg, tgt, groups, stt_ms)

    def _voice_for(self, cid: str, gender: Optional[str]) -> int:
        c = self.ch_cfg.get(cid)
        lang = c.lang if c else "pt"
        mode = c.voice_mode if c else "auto"
        g = mode if mode in ("M", "F") else (gender or "M")
        sid = (c.voice_m if g == "M" else c.voice_f) if c else None
        return int(sid) if sid is not None else voz_padrao(lang, g)

    def _tts_target(self) -> float:
        if self.cfg.match_level and self._speech_rms > 0:
            return float(min(0.25, max(0.03, self._speech_rms)))
        return 0.08

    @staticmethod
    def _speed_for(atraso_s: float) -> float:
        """Canal atrasado fala um pouco mais rápido para alcançar (no máximo 30% a mais)."""
        if atraso_s <= 4.0:
            return 1.0
        return float(min(1.3, 1.0 + (atraso_s - 4.0) * 0.05))

    def _atraso(self, seg: Segment, ch: ChannelOut) -> float:
        """Quanto tempo depois do fim da frase a tradução começaria a tocar neste canal (s):
        o tempo que já passou desde que a pessoa terminou de falar mais o que ainda está na fila do canal.
        Medido no relógio do áudio, para valer tanto ao vivo quanto no teste por arquivo."""
        desde_fim = max(0.0, (self.ring.write_pos - seg.end16 * 3) / SR)
        return desde_fim + ch.ahead_s(seg.id)

    def _do_translate(self, seg: Segment, tgt: str, groups: dict[int, list[ChannelOut]], stt_ms: float) -> None:
        try:
            # canal atrasado demais desiste desta frase para alcançar o ao vivo
            vivos: dict[int, list[ChannelOut]] = {}
            for sid, chs in groups.items():
                for ch in chs:
                    if self._atraso(seg, ch) > self.cfg.max_lag_s:
                        ch.drop(seg.id)
                        self.stats["dropped"] += 1
                    else:
                        vivos.setdefault(sid, []).append(ch)
            groups = vivos
            if not groups:
                return
            if self.tts and LANGS[tgt].tts == "kokoro" and not self.tts.ready_for(tgt) and self.tts.has_kokoro():
                self.tts.load_kokoro()               # idioma recém-adicionado: espera a voz terminar de carregar
            if self.translator is None or not self.tts or not self.tts.ready_for(tgt):
                raise RuntimeError(f"sem tradutor ou sem voz para {tgt}")
            t0 = time.time()
            out = self.translator.translate(seg.text, seg.lang, tgt, timeout=max(20.0, self.cfg.timeout_s))
            mt_ms = (time.time() - t0) * 1000
            if not out:
                raise RuntimeError("tradução vazia")
            tts_ms = 0.0
            for sid, chs in groups.items():
                speed = self._speed_for(max(self._atraso(seg, ch) for ch in chs))
                t1 = time.time()
                modo = self.ch_cfg[chs[0].cid].voice_mode if chs[0].cid in self.ch_cfg else "auto"
                dito = concorda_genero(out, tgt, modo if modo in ("M", "F") else (seg.gender or "M"))
                x, sr = self.tts.synth(dito, tgt, sid, speed)
                a = finish_tts(x, sr, self._tts_target())
                tts_ms = (time.time() - t1) * 1000
                for ch in chs:
                    ch.set_tts(seg.id, a, dito)
            self.stats["mt_ms"] = mt_ms
            self.stats["tts_ms"] = tts_ms
            self.stats["total_ms"] = (time.time() - seg.t_end) * 1000
        except Exception as e:  # noqa: BLE001
            log.warning("tradução do trecho %s para %s falhou: %s", seg.id, tgt, e)
            self.stats["mt_fail"] += 1
            self._error(f"Tradução para {LANGS[tgt].nome if tgt in LANGS else tgt} falhou: {e}")
            for chs in groups.values():
                for ch in chs:
                    ch.fallback(seg.id)
        finally:
            self._job_done()

    # ------------------------------------------------------------------ tela
    def _error(self, msg: str) -> None:
        log.warning(msg)
        self._err_t = time.time()
        self.errors.append(f"{time.strftime('%H:%M:%S')} {msg}")
        del self.errors[:-30]

    def snapshot(self) -> dict:
        now = time.time()
        speaking = bool(self.segmenter and self.segmenter.open_id is not None)
        ativo = speaking or (now - self._last_speech_t) < 1.5
        decidido = ativo and self._incerto_desde is None
        lang = self.current_lang if decidido else None
        chs = []
        for ch in self.channels:
            chs.append({
                "id": ch.cid, "lang": ch.lang, "level": ch.level, "mode": ch.mode_now,
                "spoken": bool(lang and ch.lang == lang), "lag": ch.backlog_s(), "text": ch.last_text,
                "n_tts": ch.n_tts, "n_pass": ch.n_pass, "n_fallback": ch.n_fallback + ch.n_timeout,
            })
        return {
            "running": self.running, "in_level": self.in_level, "speaking": speaking, "lang": lang,
            "gender": self.current_gender if decidido else None, "f0": self.current_f0,
            "text": self.last_text, "text_lang": self.last_lang, "channels": chs,
            "stats": dict(self.stats), "errors": list(self.errors[-5:]),
            "err_age": (now - self._err_t) if self._err_t else None,
            "candidates": list(self.candidates),
        }
