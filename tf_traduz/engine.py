"""Motor do TF Traduz: recebe o áudio original e entrega, para cada canal de idioma,
o original (quando a pessoa fala aquele idioma) ou a tradução falada (quando fala outro).

Fluxo de um trecho de fala:
  começou -> supõe que o idioma continua o mesmo: o canal dele segue com o original, os outros já esperam a tradução
  -> com 1,2 s de fala confere o idioma pelo som (e com 2 s de novo, se ficou em dúvida). Se mudou, os canais trocam antes
     de o som sair, porque o original anda 2,5 s atrás
  -> a pessoa respira (ou passa de 5 s sem respirar): o trecho fecha e vira texto
  -> cada idioma traduz e fala na sua própria fila, sem esperar os outros.
Um canal que está traduzindo nunca volta sozinho para o original: tradução que falha ou atrasa demais é frase pulada.

A tradução acompanha a frase enquanto ela cresce, como fazem os sistemas de tradução simultânea que venceram a avaliação
internacional de 2026 (IWSLT): a cada pedaço, a frase inteira até ali é traduzida de novo, obrigada a começar pelo que o público
já ouviu, e só é dita a parte que não muda. O fim de um pedaço que parou no meio da oração ("depois disso a gente passou a ter")
ainda pode mudar com o que vem: ele espera o próximo pedaço, ou a pausa de quem fala.
"""
from __future__ import annotations

import itertools
import logging
import os
import queue
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from .channel import ChannelOut, Item
from .decisao import Rastro, continua, peso_do_trecho, prova_do_idioma
from .dsp import SR, SR_ANA, StreamResampler, finish_tts, speech_level
from .emenda import acaba_antes, confere_a_frase, firme_ate, palavras, tira_a_partida, tira_o_repetido
from .gender import ASSINATURA, QuemFala, Voz, chance_de_ser
from .langs import LANGS, ORDEM, letras_por_segundo, voz_padrao
from .mt import concorda_genero
from .prioridade import trabalho_pesado
from .ring import Ring
from .segmenter import SegCfg, Segmenter
from .vigia import placa_de_video

log = logging.getLogger("tf_traduz.engine")

VAD_FILE = "silero_vad_v5.onnx"
STT_DIR = "sherpa-onnx-whisper-turbo"
TAGGER_DIR = "sherpa-onnx-ced-tiny-audio-tagging-2024-04-19"
BAFINHO_DB = -18.0                   # base debaixo de voz: de 15 a 20 dB abaixo é o costume
BAFINHO_FAIXA = (-40, 0)
VELOCIDADE_MAX = 1.5                 # quanto a voz da tradução pode apressar para alcançar quem fala (medido: segue inteligível)
SOBRA = 0.9                          # fala cortada à força: quanto ouvir além do corte, para não inventar a palavra partida (s)
OUVIR_RAPIDO = 700.0                 # ouvir de novo só vale a pena quando uma escuta leva menos que isto (ms)
FIRME_K = 2                          # quantas palavras ouvidas saem do fim para ver que parte da tradução ainda pode mudar
TRADUZIR_RAPIDO = 1500.0             # traduzir duas vezes só vale a pena quando uma tradução leva menos que isto (ms)
SOLTA_S = 0.7                        # a pessoa parou de falar: depois disto, o fim guardado é dito como está (s)
ESPERA_MAX = 7.0                     # e, venha o que vier, ele não espera mais que isto (s)
FRASE_MAX = 260                      # letras de uma frase em construção; passou disso, a tradução recomeça dali
JUNTO_MAX = 16.0                     # e segundos: até este tamanho a frase em construção é ouvida de novo inteira
JUNTO_CARO = 1000.0                  # ouvir a frase inteira levou mais que isto (ms): o computador não dá conta, fica sem
FIM_DE_ORACAO = re.compile(r"[.!?,;:。！？，；：]\s*$")
FIM_DE_FRASE = re.compile(r"[.!?。！？]\s*$")
PONTAS = " .,;:!?…。！？，；："                # pontuação que pode sobrar no começo de uma continuação
PONTO_FINAL = re.compile(r"[.!?…。！？]+\s*$")
RETICENCIAS = re.compile(r"\s*(?:\.\.+|…+)\s*$")       # o reconhecimento fecha assim a fala que parou no meio: a frase não acabou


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
    delay_s: float = 2.5             # atraso alvo do original nos canais de idioma
    early_s: float = 1.2             # quanto de fala ouvir antes de conferir o idioma
    early2_s: float = 2.0            # e a segunda escuta, se a primeira deixou dúvida
    timeout_s: float = 10.0          # tradução que passar disso (depois do fim da frase) é pulada
    max_lag_s: float = 9.0           # a que distância do fim da frase uma tradução ainda vale a pena: mais que isso, pula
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
    vez: int = 0                     # de qual partida (INICIAR) é este trecho
    pausa: float = 99.0              # silêncio antes dele (s)
    end16: Optional[int] = None
    suposto: Optional[str] = None    # idioma com que os canais estão tratando este trecho agora
    certo: bool = False              # já não há dúvida: não precisa de outra escuta antes do fim
    escutas: int = 0
    escutando: bool = False
    ouvido: bool = False             # o reconhecimento já disse que idioma é este
    quem: int = 0                    # a pessoa que fala (0 = não se sabe)
    ass: Optional[np.ndarray] = None         # a assinatura da voz dela
    ass_s: float = 0.0               # tirada de quantos segundos de fala
    lang: Optional[str] = None
    gender: Optional[str] = None
    text: str = ""
    cortado: bool = False            # a pessoa não respirou: foi cortado à força, talvez no meio de uma palavra
    segue: str = ""                  # as palavras que vêm logo depois do corte, ouvidas de antemão
    recuo: int = 0                   # e desde quanto antes do corte o próximo trecho tem de ser ouvido (amostras a 16 kHz)
    partida: str = ""                # a palavra que o corte partiu, tirada do fim deste trecho
    de: int = -1                     # o trecho que começou a frase de que este faz parte
    junto: str = ""                  # a frase ouvida de novo inteira, do começo até este trecho
    emendou: bool = False            # o trecho anterior parecia fechar a frase (ponto e pausa curta); ouvindo junto, ela continua
    final_done: bool = False

    @property
    def dur(self) -> float:
        return (self.end16 - self.onset16) / SR_ANA if self.end16 is not None else 0.0


SEGUE, OUTRA, TALVEZ = 0, 1, 2


def outra_frase(seg: Segment, ultimo: int, idioma: str, origem: str, quem: int, ini16: int, fim: str = "") -> int:
    """Este trecho continua a frase em construção (SEGUE) ou começa outra (OUTRA)? A frase começou em ini16, tem o texto `origem`,
    e o último trecho dela foi `fim`. TALVEZ: houve uma pausa curta depois de um ponto final. O reconhecimento põe ponto no fim
    de quase todo trecho que termina em pausa, então só ouvindo os dois juntos dá para saber se a frase acabou mesmo."""
    if (seg.id != ultimo + 1 or seg.lang != idioma or not origem or seg.pausa >= 0.7
            or (seg.quem != quem and not seg.contiguous) or len(origem) > FRASE_MAX
            or (seg.end16 or 0) - ini16 > JUNTO_MAX * SR_ANA):
        return OUTRA
    fechou = all(FIM_DE_FRASE.search(t) is not None and not RETICENCIAS.search(t) for t in (origem, fim or origem))
    return TALVEZ if seg.pausa >= 0.25 and fechou else SEGUE


@dataclass
class _Frase:
    """A frase em construção, como o reconhecimento a acompanha."""
    de: int                          # o trecho que a começou
    ini16: int                       # onde ele começa
    ouve16: int                      # e desde onde ouvir (um pouco antes, se o trecho anterior foi cortado no meio de uma palavra)
    idioma: str
    texto: str
    quem: int
    ultimo: int
    fim: str = ""                    # o texto do último trecho dela, como foi ouvido sozinho


class _Linha:
    """Um idioma de destino: traduz e fala um trecho por vez, na ordem, sem esperar pelos outros idiomas."""

    def __init__(self, lang: str):
        self.lang = lang
        self.traduz = ThreadPoolExecutor(1, thread_name_prefix=f"traduz-{lang}")
        self.fala = ThreadPoolExecutor(1, thread_name_prefix=f"fala-{lang}")
        self.origem = self.dito = self.idioma = ""      # a frase em construção: o que a pessoa disse e o que o público já ouviu
        self.guarda = ""                    # o fim da tradução que ainda pode mudar: espera o próximo pedaço, ou a pausa
        self.resto = ""                     # e as palavras ouvidas a que ele corresponde, mais ou menos
        self.pend: Optional[tuple] = None   # (trecho, canais) de quem é o fim guardado
        self.soltando = False
        self.vazios = 0                     # pedaços seguidos em que nada ficou firme
        self.ultimo = -1
        self.de, self.ini16 = -1, 0         # o trecho que começou esta frase, e onde ele começa
        self.fim = ""                       # o texto do último trecho dela, como foi ouvido sozinho
        self.quem = 0                       # e quem a está dizendo
        self.ritmo = 1.0                    # velocidade da voz agora; muda aos poucos, para não soar aos trancos

    def fecha(self) -> None:
        for p in (self.traduz, self.fala):
            p.shutdown(wait=False, cancel_futures=True)

    def recomeca(self) -> None:
        self.origem = self.dito = self.guarda = self.resto = self.fim = ""
        self.vazios = 0

    def esquece(self) -> None:
        self.recomeca()
        self.ultimo, self.pend = -1, None

    def nova(self, seg: Segment) -> bool:
        """Este trecho começa outra frase? (ou continua a que está em construção)"""
        r = outra_frase(seg, self.ultimo, self.idioma, self.origem, self.quem, self.ini16, self.fim)
        if r == TALVEZ:                      # o reconhecimento ouviu os dois juntos: se era uma frase só, este idioma vai com ele
            return not (seg.junto and seg.de == self.de)
        return r == OUTRA

    def junta(self, a: str, b: str) -> str:
        return f"{a}{'' if self.lang in ('zh', 'ja') else ' '}{b}".strip() if a and b else (a or b).strip()


def auto_threads() -> int:
    """Núcleos para reconhecer, quando é no processador."""
    return max(2, min(8, (os.cpu_count() or 4) // 2))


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
        self.relogio = 1.0                   # segundos de áudio por segundo de relógio; só os testes em câmera lenta mudam
        self.ring = Ring(120.0, SR)
        self.ring16 = Ring(90.0, SR_ANA)
        self._rs = StreamResampler(SR, SR_ANA)
        self.segmenter: Optional[Segmenter] = None
        self.channels: list[ChannelOut] = []
        self.ch_cfg: dict[str, ChannelCfg] = {}
        self.candidates: list[str] = []
        self.idioma = Rastro()               # que idioma está sendo falado
        self.quem = QuemFala()               # e quem está falando: a pessoa, e se a voz é de homem ou de mulher
        self._segs: dict[int, Segment] = {}
        self._vez = 0
        self._lock = threading.RLock()
        self._q: "queue.PriorityQueue" = queue.PriorityQueue()
        self._seq = itertools.count()
        self._stt_thread: Optional[threading.Thread] = None
        self._pump_thread: Optional[threading.Thread] = None
        self._in_q: "queue.Queue" = queue.Queue(maxsize=400)
        self._linhas: dict[str, _Linha] = {}
        self._aux: Optional[ThreadPoolExecutor] = None      # confere homem ou mulher enquanto o reconhecimento ouve
        self._jobs = 0
        self._jobs_cv = threading.Condition()
        self.running = False
        # estado para a tela
        self.in_level = 0.0
        self.current_lang: Optional[str] = None
        self._luz = -1                       # o trecho que a acendeu
        self.current_gender: Optional[str] = None
        self.current_f0 = 0.0
        self.last_text = ""
        self.last_lang: Optional[str] = None
        self._last_speech_t = 0.0
        self._speech_rms = 0.0
        self._err_t = 0.0
        self._falhas_mt = 0                  # traduções seguidas que falharam
        self._frase: Optional[_Frase] = None
        self._junto_folga = 0                # trechos sem ouvir a frase inteira, depois de uma escuta que custou caro
        self._resumo_w = self._resumo_segs = 0
        self.errors: list[str] = []
        self.stats = {"segs": 0, "stt_ms": 0.0, "mt_ms": 0.0, "mt1_ms": 0.0, "tts_ms": 0.0, "mt_fail": 0, "dropped": 0, "in_overflow": 0,
                      "junto": 0, "junto_ms": 0.0}

    # ------------------------------------------------------------------ carga dos modelos
    def load(self, progress: Optional[Callable[[str], None]] = None) -> None:
        say = progress or (lambda s: None)
        md = self.models_dir
        if self.stt is None:
            say("Carregando o reconhecimento de fala…")
            from .stt import Stt
            with trabalho_pesado("reconhecimento"):
                self.stt = Stt(md / STT_DIR, num_threads=self.cfg.stt_threads or auto_threads())
        if self.gender is None:
            say("Carregando o detector de voz masculina/feminina…")
            from .gender import GenderDetector
            self.gender = GenderDetector(md / TAGGER_DIR if md else None, md / ASSINATURA if md else None)
        if self.tts is None:
            say("Carregando as vozes…")
            from .tts import Tts
            self.tts = Tts(md, num_threads=self.cfg.tts_threads)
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
        self._vez += 1                            # o que sobrou da partida anterior não mexe nesta
        self.segmenter.reset()
        self._segs.clear()
        self.idioma.zera()
        self.quem.zera()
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
        self._luz = -1
        self._falhas_mt = self._resumo_w = self._resumo_segs = 0
        self._frase, self._junto_folga = None, 0
        self.stats.update(junto=0, junto_ms=0.0)
        self.current_gender = None
        self.running = True
        self._linhas = {}
        self._aux = ThreadPoolExecutor(1, thread_name_prefix="quem-fala")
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
        with self._lock:
            linhas, self._linhas = self._linhas, {}
        for l in linhas.values():
            l.fecha()
        if self._aux:
            self._aux.shutdown(wait=False, cancel_futures=True)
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
            self._confere_idioma()
            self._solta_guardados()
            self._resumo()

    def flush(self) -> None:
        """Fim da entrada (arquivo acabou): fecha o trecho aberto."""
        self.segmenter.flush()

    def _solta_guardados(self) -> None:
        """A pessoa parou de falar e ficou um fim de tradução guardado: ele é dito como está. No relógio do áudio, para valer
        igual ao vivo e nos testes."""
        if not any(l.pend is not None for l in self._linhas.values()):
            return
        w = self.ring.write_pos
        with self._lock:
            for linha in self._linhas.values():
                p = linha.pend
                if p is None or linha.soltando:
                    continue
                parado = (w - p[0].end16 * 3) / SR
                if parado < SOLTA_S:
                    continue
                # só vale esperar por um trecho que pode continuar a frase: colado neste, e no mesmo idioma até onde se sabe
                vem_mais = any(k > p[0].id and not q.final_done and q.pausa < 0.7 and q.suposto in (None, linha.idioma)
                               for k, q in self._segs.items())
                if vem_mais and parado < ESPERA_MAX:
                    continue
                linha.soltando = True
                self._na_fila(linha.traduz, self._solta, linha, p[0].id)

    def _resumo(self) -> None:
        """Uma linha por minuto no registro: é por ela que se vê, depois, o que aconteceu num evento."""
        w, s = self.ring.write_pos, self.stats
        if w - self._resumo_w < 60 * SR:
            return
        self._resumo_w = w
        if s["segs"] == self._resumo_segs:
            return                           # ninguém falou neste minuto
        self._resumo_segs = s["segs"]
        log.info("resumo: %d trechos · ouvir %.0f ms · frase inteira %d vezes, %.0f ms · traduzir %.0f ms · falar %.0f ms · %s",
                 s["segs"], s["stt_ms"], s["junto"], s["junto_ms"], s["mt1_ms"],
                 s["tts_ms"], " · ".join(f"{ch.lang}: {ch.n_tts} traduções, {ch.n_perdidas} puladas, atraso {ch.atraso_s:.1f} s"
                                         for ch in self.channels))
        threading.Thread(target=self._anota_a_placa, name="placa", daemon=True).start()      # fora do caminho do som

    @staticmethod
    def _anota_a_placa() -> None:
        """Placa de vídeo cheia (o vMix também usa) faz a tradução engasgar sem aviso: o registro guarda como ela estava."""
        p = placa_de_video()
        if p is not None:
            log.info("placa de vídeo: %.1f de %.1f GB em uso, %d%% ocupada", *p)

    def _solta(self, linha: _Linha, sid: int) -> None:
        try:
            if linha.pend is not None and linha.pend[0].id == sid and self.running:
                self._acerta_o_guardado(linha, dizer=True)
        finally:
            linha.soltando = False

    def _confere_idioma(self) -> None:
        """Com o trecho ainda aberto: já há fala bastante para conferir o idioma pelo som?"""
        sid = self.segmenter.open_id
        seg = self._segs.get(sid) if sid is not None else None
        if seg is None or seg.certo or seg.escutando or seg.escutas >= 2 or (seg.contiguous and seg.suposto is not None):
            return                           # continuação de fala corrida: é a mesma pessoa, não gasta outra escuta
        if seg.escutas == 1 and getattr(self.stt, "onde", "") == "cpu":
            return                           # no processador cada escuta custa segundos: uma basta
        c = self.cfg                         # a segunda escuta precisa responder antes de o original sair
        quando = max(c.early_s + 0.2, min(c.early2_s, c.delay_s - 0.45)) if seg.escutas else c.early_s
        if self.segmenter.pos - seg.onset16 >= int(quando * SR_ANA):
            seg.escutas += 1
            seg.escutando = True
            if seg.escutas == 1:
                self._quem_e(seg)
            self._submit(0, "lid", seg)

    # ------------------------------------------------------------------ eventos do detector de fala
    def _on_start(self, sid: int, onset16: int, contiguous: bool) -> None:
        seg = Segment(id=sid, onset16=onset16, contiguous=contiguous, vez=self._vez, pausa=self.segmenter.pausa_antes)
        self.idioma.trecho(sid, continua(seg.pausa, contiguous))
        with self._lock:
            self._segs[sid] = seg
            if len(self._segs) > 400:
                for k in sorted(self._segs)[:200]:
                    self._segs.pop(k, None)
            if self.idioma.sabe():           # supõe que continua o mesmo idioma: ninguém para de tocar para esperar
                seg.suposto = self._mais_provavel(sid)[0]
            for ch in self.channels:
                kind = "wait" if seg.suposto is None else "pass" if ch.lang == seg.suposto else "pending"
                ch.add(Item(seg_id=sid, onset=onset16 * 3, kind=kind, contiguous=contiguous, pausa=seg.pausa))

    def _on_end(self, sid: int, end16: int, forced: bool) -> None:
        seg = self._segs.get(sid)
        if seg is None:
            return
        seg.end16, seg.cortado = end16, forced
        for ch in self.channels:
            ch.set_end(sid, end16 * 3)
        c = self.cfg.seg
        if seg.dur < (0.35 if seg.contiguous or forced else c.min_speech + c.preroll + c.vad_min):
            seg.final_done = True            # curto demais para ser fala: estalo, tosse, toque no microfone
            self._sem_fala(seg)
            return
        if not seg.escutas and not seg.contiguous:
            self._quem_e(seg)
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

    def _na_fila(self, fila: ThreadPoolExecutor, f: Callable, *a) -> None:
        with self._jobs_cv:
            self._jobs += 1

        def roda():
            try:
                f(*a)
            finally:
                self._job_done()
        try:
            fila.submit(roda)
        except RuntimeError:                 # a fila fechou: alguém apertou PARAR
            self._job_done()

    def ocioso(self) -> bool:
        """Nada na fila: ninguém falando, nenhuma tradução em preparo e todos os canais já tocaram tudo."""
        return (self._jobs == 0 and (self.segmenter is None or self.segmenter.open_id is None)
                and all(ch.ocioso() for ch in self.channels))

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
        while True:
            prio, _, kind, seg = self._q.get()
            if kind == "stop":
                break
            try:
                if kind == "lid":
                    try:
                        self._do_lid(seg)
                    finally:
                        seg.escutando = False
                else:
                    self._do_final(seg)
            except Exception as e:  # noqa: BLE001
                log.exception("erro no reconhecimento do trecho %s", getattr(seg, "id", "?"))
                if self.running:
                    self._error(f"Reconhecimento falhou: {e}")
                if kind == "final" and seg is not None:
                    seg.final_done = True
                    self._pula(seg)          # sem texto não há tradução: a frase se perde, mas ninguém troca de canal
            finally:
                self._job_done()

    def _sem_fala(self, seg: Segment) -> None:
        """Tosse, risada, música: nada a traduzir. O canal do original segue tocando."""
        for ch in self.channels:
            if ch.state(seg.id)[0] != "pass":
                ch.decide(seg.id, "skip")

    def _pula(self, seg: Segment) -> None:
        for ch in self.channels:
            if ch.state(seg.id)[0] in ("wait", "pending"):
                ch.desiste(seg.id)

    # ------------------------------------------------------------------ que idioma é este?
    def _mais_provavel(self, sid: int) -> tuple[str, float]:
        p = self.idioma.chances(sid, self.candidates)
        l = max(p, key=p.get)
        return l, p[l]

    def _do_lid(self, seg: Segment) -> None:
        """Confere o idioma com a pessoa ainda falando."""
        if seg.final_done or not self.running or seg.vez != self._vez or seg.end16 is not None:
            return                           # a frase já acabou: a transcrição, que está na fila, decide com ela inteira
        n = min(int(3.0 * SR_ANA), self.segmenter.pos - seg.onset16)
        if n < SR_ANA // 2:
            return
        clip = self.ring16.read(seg.onset16, n)
        self._mesma_pessoa(seg, clip)
        antes = self.idioma.chances(seg.id, self.candidates, com_prova=False)
        o = self.stt.identify(clip, self.candidates, antes=antes, vale=peso_do_trecho(n / SR_ANA))
        self.idioma.prova(seg.id, prova_do_idioma(o.probs, n / SR_ANA, o.apoio))
        lang, chance = self._mais_provavel(seg.id)
        with self._lock:
            seg.ouvido = True
        seg.certo = chance >= 0.9 and max(o.probs, key=o.probs.get) == lang      # o som discorda? ouve de novo daqui a pouco
        if seg.final_done or (seg.suposto is None and chance < 0.6 and seg.escutas < 2):
            return
        if lang != seg.suposto:
            self._destina(seg, lang)
        if seg.certo:
            self._acende(seg, lang)

    def _acende(self, seg: Segment, lang: str) -> None:
        """A luz do idioma falado. Só muda com o que foi ouvido e não deixou dúvida: palpite muda o preparo dos canais, que têm
        tempo de se corrigir antes de o som sair, mas não aparece na tela. E a frase de antes, que às vezes só fica pronta com a
        seguinte já ouvida, não puxa a luz de volta."""
        with self._lock:
            if seg.id >= self._luz:
                self._luz, self.current_lang = seg.id, lang

    def _quem_e(self, seg: Segment) -> None:
        if self.gender is not None and self._aux is not None:
            self._na_fila(self._aux, self._outra_pessoa, seg)

    def _outra_pessoa(self, seg: Segment) -> None:
        """Pela voz, em décimos de segundo: quem começou a falar é outra pessoa? Então não se supõe mais que o idioma continua.

        O canal do idioma de antes para de contar com o original dela até o reconhecimento responder, o que no processador
        leva segundos. Se é alguém que já falou, vale o idioma em que falou."""
        if seg.ouvido or seg.final_done or seg.vez != self._vez or not self.running:
            return
        n = self.segmenter.pos - seg.onset16 if seg.end16 is None else seg.end16 - seg.onset16
        clip = self.ring16.read(seg.onset16, min(int(2.0 * SR_ANA), n))
        mesma = self._mesma_pessoa(seg, clip)[1]
        if mesma is None:
            return
        lang, chance = self._mais_provavel(seg.id)
        firme = chance > 0.82
        with self._lock:
            if seg.ouvido or seg.final_done or seg.suposto is None or (lang == seg.suposto if firme else mesma >= 0.5):
                return
            if firme:
                self._destina(seg, lang)
            else:
                seg.suposto = None
                for ch in self.channels:
                    ch.decide(seg.id, "wait")

    def _destina(self, seg: Segment, lang: str) -> None:
        """Este trecho é neste idioma: o canal dele toca o original, os outros esperam a tradução."""
        with self._lock:
            if seg.suposto is not None and seg.suposto != lang:
                log.info("trecho %d: o idioma falado passou de %s para %s", seg.id, seg.suposto, lang)
            mudou, seg.suposto = seg.suposto != lang, lang
            for ch in self.channels:
                ch.decide(seg.id, "pass" if ch.lang == lang else "pending")
            if mudou:                        # os trechos que já começaram depois deste tinham suposto o idioma de antes
                for sid in sorted(k for k, q in self._segs.items() if k > seg.id and not q.final_done and q.suposto):
                    q, novo = self._segs[sid], self._mais_provavel(sid)[0]
                    if q.suposto != novo:
                        q.suposto = novo
                        for ch in self.channels:
                            ch.decide(sid, "pass" if ch.lang == novo else "pending")

    def _mesma_pessoa(self, seg: Segment, clip: np.ndarray) -> tuple[Optional[np.ndarray], Optional[float]]:
        """Quem está falando? Isso pesa na escolha do idioma: uma pessoa quase nunca muda de idioma no meio da fala, e quem volta
        a falar quase sempre volta no idioma em que falou antes. Devolve (a assinatura da voz, a chance de ser quem falava)."""
        if self.gender is None:
            return None, None
        try:
            a = self.gender.assinatura(clip)
        except Exception:  # noqa: BLE001
            log.exception("não reconheci a voz")
            return None, None
        if a is None:
            return None, None
        seg.ass, seg.ass_s = a, len(clip) / SR_ANA
        pessoa, certeza, mesma = self.quem.reconhece(Voz(assinatura=a), seg.ass_s)
        ant = self._segs.get(seg.id - 1)
        if ant is not None and ant.ass is not None and not ant.final_done:       # o trecho anterior ainda está na fila
            mesma = chance_de_ser(float(a @ ant.ass), min(seg.ass_s, ant.ass_s))
        self.idioma.fica(seg.id, continua(seg.pausa, seg.contiguous, mesma))
        self.idioma.quem(seg.id, pessoa.n if pessoa else 0, certeza)
        return a, mesma

    # ------------------------------------------------------------------ texto (fim do trecho)
    def _do_final(self, seg: Segment) -> None:
        if not self.running or seg.vez != self._vez:
            return
        velho = (self.ring.write_pos - seg.end16 * 3) / SR
        if velho > self.cfg.max_lag_s:       # o reconhecimento não está dando conta: pula, em vez de atrasar todas as próximas
            seg.final_done = True
            self.stats["dropped"] += 1
            self._pula(seg)
            self._error("O computador não está dando conta do reconhecimento: pulei uma frase")
            return
        clip = self.ring16.read(seg.onset16, seg.end16 - seg.onset16)
        ant = self._segs.get(seg.id - 1) if seg.contiguous else None
        recuo = ant.recuo if ant is not None else 0          # a palavra que o corte partiu começa no trecho anterior
        ouvir = self.ring16.read(seg.onset16 - recuo, len(clip) + recuo) if recuo else clip
        ass = self._mesma_pessoa(seg, clip)[0]
        voz: Optional[Future] = None
        try:
            voz = self._aux.submit(self.gender.ouve, clip, ass) if self._aux and self.gender else None
        except RuntimeError:
            pass
        t0 = time.time()
        antes = self.idioma.chances(seg.id, self.candidates, com_prova=False)
        o = self.stt.transcribe(ouvir, self.candidates, antes=antes, vale=peso_do_trecho(seg.dur))
        stt_ms = (time.time() - t0) * 1000
        seg.final_done = True
        self.stats["segs"] += 1
        self._media("stt_ms", stt_ms)
        if not o.texto:
            self._sem_fala(seg)
            return
        pessoa, placar = None, 0.0
        try:
            v = voz.result(max(1.0, 0.5 / self.relogio)) if voz is not None else None     # sem resposta, vale quem já falava
            if v is not None:
                pessoa, placar, self.current_f0 = self.quem.soma(v, seg.dur), v.placar, v.f0
                if pessoa is not None:
                    seg.quem = pessoa.n
                    self.idioma.quem(seg.id, pessoa.n, self.quem.certeza)
        except Exception:  # noqa: BLE001
            log.exception("não medi a voz do trecho %d", seg.id)
        genero = pessoa.genero if pessoa is not None and pessoa.trechos and pessoa.placar else None
        if genero is None and pessoa is None and seg.contiguous:
            genero = self.current_gender     # fala corrida da mesma pessoa: a voz não troca por falta de medida
        self.idioma.prova(seg.id, prova_do_idioma(o.probs, seg.dur, o.apoio))
        lang = self._mais_provavel(seg.id)[0]
        if lang != o.lang:                   # escreveu num idioma e, juntando tudo o que se sabe, era outro: escreve de novo
            log.info("trecho %d: escrito em %s, mas é %s; escrevendo de novo", seg.id, o.lang, lang)
            o = self.stt.transcribe(ouvir, self.candidates, lang=lang)
        o.texto = self._emenda(seg, ant, o.texto, lang, clip, ouvir, stt_ms)
        if not o.texto:
            self._sem_fala(seg)
            return
        lvl = speech_level(clip, SR_ANA)
        if lvl > 1e-4:
            self._speech_rms = lvl if self._speech_rms <= 0 else 0.7 * self._speech_rms + 0.3 * lvl
        seg.lang, seg.text, seg.gender = lang, o.texto, genero
        self.current_gender = genero or self.current_gender
        self._frase_inteira(seg, recuo, stt_ms)
        log.info("trecho %d: %.1f s, pausa %.2f, %s %s, pessoa %s %s (%+.1f), ouvir %.0f ms, %d letras", seg.id, seg.dur, seg.pausa,
                 lang, {k: round(v, 2) for k, v in o.probs.items() if v >= 0.01}, pessoa.n if pessoa else "?", genero or "?", placar,
                 stt_ms, len(o.texto))
        with self._lock:
            self._destina(seg, lang)
            self._acende(seg, lang)
            log.info("trecho %d dito em %s: “%s”", seg.id, lang, o.texto)
            self.last_text = o.texto
            self.last_lang = lang
            alvo: dict[str, dict[int, list[ChannelOut]]] = {}
            for ch in self.channels:
                if ch.lang != lang and ch.state(seg.id)[0] == "pending":
                    alvo.setdefault(ch.lang, {}).setdefault(self._voice_for(ch.cid, seg.gender), []).append(ch)
            for tgt, grupos in alvo.items():
                linha = self._linhas.get(tgt)
                if linha is None:
                    if not self.running:
                        return
                    linha = self._linhas[tgt] = _Linha(tgt)
                self._na_fila(linha.traduz, self._traduz, seg, linha, grupos)

    def _emenda(self, seg: Segment, ant: Optional[Segment], texto: str, lang: str, clip: np.ndarray, ouvir: np.ndarray,
                stt_ms: float) -> str:
        """Fala cortada sem pausa: tira do começo o que o trecho anterior já disse, e do fim a palavra partida pelo corte."""
        recuo = len(ouvir) - len(clip)
        if recuo:
            novo = tira_o_repetido(texto, ant.text, ant.segue, lang, recuo / SR_ANA) if ant.lang == lang and texto else None
            texto = self.stt.transcribe(clip, self.candidates, lang=lang).texto if novo is None else novo
        sobra = min(int(SOBRA * SR_ANA), self.segmenter.pos - seg.end16)
        if not (seg.cortado and texto) or sobra < 0.2 * SR_ANA or stt_ms * self.relogio > OUVIR_RAPIDO or not self._q.empty():
            return texto
        t0 = time.time()
        try:
            mais = self.stt.transcribe(self.ring16.read(seg.onset16 - recuo, len(ouvir) + sobra), self.candidates, lang=lang).texto
        except Exception:  # noqa: BLE001
            log.exception("não ouvi de novo o trecho %d", seg.id)
            return texto                     # já há um texto: melhor ele, com a última palavra duvidosa, do que a frase perdida
        inteiro, partida, seg.segue = tira_a_partida(texto, mais, lang)
        seg.partida = partida
        seg.recuo = int(min(2.0, 0.6 + seg.dur * len(partida) / max(1, len(texto))) * SR_ANA)
        log.info("trecho %d: cortado sem pausa, ouvido de novo em %.0f ms; %s", seg.id, (time.time() - t0) * 1000,
                 f"“{partida}” era palavra partida, e o próximo começa por “{seg.segue[:40]}”" if partida else "nenhuma palavra partida")
        return inteiro

    def _frase_inteira(self, seg: Segment, recuo: int, stt_ms: float) -> None:
        """Fala corrida chega em pedaços, e é nas pontas de cada pedaço que o reconhecimento mais erra: falta a ele o que veio
        antes. Quando o trecho continua uma frase, ela é ouvida de novo inteira, do começo até aqui (seg.junto), e é desse texto
        que a tradução sai. O que o público já ouviu não muda: a tradução continua de onde parou.

        É também ouvindo junto que se sabe se uma pausa curta depois de um ponto era mesmo o fim da frase."""
        f = self._frase
        r = OUTRA if f is None else outra_frase(seg, f.ultimo, f.idioma, f.texto, f.quem, f.ini16, f.fim)
        junto, pode = "", False
        if r != OUTRA:
            if self._junto_folga > 0:
                self._junto_folga -= 1
            else:
                pode = stt_ms * self.relogio <= OUVIR_RAPIDO and self._q.empty()
        if pode:
            soma = f"{RETICENCIAS.sub('', f.texto)} {seg.text}".strip()
            t0 = time.time()
            try:
                junto = self.stt.transcribe(self.ring16.read(f.ouve16, seg.end16 - f.ouve16), self.candidates, lang=seg.lang).texto
            except Exception:  # noqa: BLE001
                log.exception("não ouvi de novo a frase do trecho %d", seg.id)
            ms = (time.time() - t0) * 1000
            junto = confere_a_frase(junto, soma, seg.partida, seg.lang or "")
            self.stats["junto"] += 1
            self._media("junto_ms", ms)
            if ms * self.relogio > JUNTO_CARO:
                self._junto_folga = 20       # o reconhecimento não está sobrando: os próximos vão só em pedaços
            if r == TALVEZ and junto and acaba_antes(junto, f.texto, seg.lang or ""):
                junto, r = "", OUTRA         # ouvindo junto, o ponto continua lá: a frase tinha acabado mesmo
            log.info("trecho %d: frase ouvida inteira desde o trecho %d (%.1f s, %.0f ms): %s", seg.id, f.de,
                     (seg.end16 - f.ouve16) / SR_ANA, ms, f"“{junto}”" if junto else
                     "a frase anterior tinha acabado" if r == OUTRA else "não serviu, fica a soma dos pedaços")
        if r == OUTRA or (r == TALVEZ and not junto):
            self._frase = _Frase(seg.id, seg.onset16, seg.onset16 - recuo, seg.lang or "", seg.text, seg.quem, seg.id, seg.text)
            seg.de = seg.id
            return
        seg.de, seg.emendou = f.de, r == TALVEZ
        if junto:
            seg.junto = junto
        f.texto, f.ultimo, f.quem, f.fim = junto or f"{RETICENCIAS.sub('', f.texto)} {seg.text}".strip(), seg.id, seg.quem, seg.text

    def _media(self, nome: str, ms: float) -> None:
        """Para a tela: uma média que acompanha, em vez de um número que pula a cada frase."""
        v = self.stats[nome]
        self.stats[nome] = ms if v <= 0 else 0.75 * v + 0.25 * ms

    def _voice_for(self, cid: str, gender: Optional[str]) -> int:
        c = self.ch_cfg.get(cid)
        lang = c.lang if c else "pt"
        mode = c.voice_mode if c else "auto"
        g = mode if mode in ("M", "F") else (gender or "M")
        sid = (c.voice_m if g == "M" else c.voice_f) if c else None
        return int(sid) if sid is not None else voz_padrao(lang, g)

    # ------------------------------------------------------------------ tradução e voz (uma fila por idioma)
    def _atraso(self, seg: Segment, ch: ChannelOut) -> float:
        """Quanto tempo depois do fim da frase a tradução começaria a tocar neste canal (s):
        o tempo que já passou desde que a pessoa terminou de falar mais o que ainda está na fila do canal.
        Medido no relógio do áudio, para valer tanto ao vivo quanto no teste por arquivo."""
        return max(0.0, (self.ring.write_pos - seg.end16 * 3) / SR) + ch.ahead_s(seg.id)

    def _vivos(self, seg: Segment, grupos: dict[int, list[ChannelOut]]) -> dict[int, list[ChannelOut]]:
        """Os canais que ainda querem esta frase. Quem está atrasado demais desiste dela para alcançar o ao vivo."""
        vivos: dict[int, list[ChannelOut]] = {}
        for sid, chs in grupos.items():
            for ch in chs:
                if ch.state(seg.id)[0] != "pending":
                    continue
                if self._atraso(seg, ch) > self.cfg.max_lag_s:
                    if ch.desiste(seg.id):
                        self.stats["dropped"] += 1
                        log.info("trecho %d: pulado em %s, atrasado demais", seg.id, ch.lang)
                else:
                    vivos.setdefault(sid, []).append(ch)
        return vivos

    def _traduz(self, seg: Segment, linha: _Linha, grupos: dict[int, list[ChannelOut]]) -> None:
        tgt = linha.lang
        try:
            if seg.vez != self._vez or not self.running:
                return
            vivos = self._vivos(seg, grupos)
            nova = not vivos or linha.nova(seg)
            self._acerta_o_guardado(linha, dizer=nova)
            if not vivos:
                linha.esquece()
                return
            if self.translator is None or not self.tts:
                raise RuntimeError("sem tradutor ou sem voz")
            if nova:
                linha.recomeca()
                linha.de, linha.ini16 = seg.id, seg.onset16
            t0 = time.time()
            solta, guarda = self._firme(seg, linha)
            ms = (time.time() - t0) * 1000
            if not solta and not guarda:
                raise RuntimeError("tradução vazia")
            self._media("mt_ms", ms)
            log.info("trecho %d para %s (%.0f ms): “%s” → “%s”%s%s", seg.id, tgt, ms, seg.text, solta,
                     f" · guardado: “{guarda}”" if guarda else "",
                     f" · a frase até aqui: “{linha.origem[-200:]}”" if linha.origem != seg.text else "")
            linha.pend = (seg, vivos) if guarda else None
            if solta:
                self._na_fila(linha.fala, self._fala, seg, linha, vivos, solta, ms)
        except Exception as e:  # noqa: BLE001
            linha.esquece()
            self._falhou(seg, tgt, grupos, e)

    def _continua(self, fonte: str, dito: str, src: str, tgt: str) -> str:
        """A tradução de `fonte`, obrigada a começar por `dito` (o que o público já ouviu). Devolve só o que vem depois."""
        prazo = max(4.0, self.cfg.max_lag_s) / self.relogio      # tradução que passa disso já não seria dita
        f, t0 = getattr(self.translator, "continua", None), time.time()
        if f is not None:
            saida = f(fonte, dito, src, tgt, timeout=prazo)
        else:                                # tradutor simples: traduz tudo de novo
            inteiro = self.translator.translate(fonte, src, tgt, timeout=prazo)
            saida = inteiro[len(dito):].lstrip() if dito and inteiro.startswith(dito) else inteiro
        self._media("mt1_ms", (time.time() - t0) * 1000)
        self._falhas_mt = 0
        return saida

    def _firme(self, seg: Segment, linha: _Linha) -> tuple[str, str]:
        """Traduz a frase até este trecho e separa (o que já pode ser dito, o fim que ainda pode mudar).

        Trecho que fecha uma oração (pontuação, sem corte à força) é dito inteiro. Senão, a frase é traduzida também sem as últimas
        palavras ouvidas: o que sai igual nas duas não depende do que vem, e é dito; o resto espera."""
        src, tgt = seg.lang, linha.lang
        if seg.junto and seg.de == linha.de:                 # a frase foi ouvida de novo inteira: vale ela, não a soma dos pedaços
            inteira = seg.junto
        else:
            inteira = f"{RETICENCIAS.sub('', linha.origem)} {seg.text}".strip()    # a frase continuou: as reticências do meio saem
        # as reticências do fim são do reconhecimento ("parou no meio"): traduzidas, fariam a tradução parar no meio também
        fonte = RETICENCIAS.sub("", inteira)
        # o público pode ter ouvido um ponto final onde a frase, agora se vê, continua: a tradução segue dali sem ele. Se a frase
        # tinha acabado mesmo, o próprio tradutor põe o ponto de volta (e ele fica em `ponto`)
        dito = PONTO_FINAL.sub("", linha.dito)
        cru = self._continua(fonte, dito, src, tgt)
        c = cru.lstrip(PONTAS) if dito else cru
        if dito and len(c) < 0.3 * len(seg.text) * letras_por_segundo(tgt) / letras_por_segundo(src):
            # o tradutor deu a frase por terminada (acontece): recomeça do que ainda não foi dito
            inteira = f"{RETICENCIAS.sub('', linha.resto)} {seg.text}".strip()
            fonte = RETICENCIAS.sub("", inteira)
            linha.recomeca()
            linha.de = -1                    # daqui em diante esta frase segue pela soma dos pedaços
            dito = ""
            cru = c = self._continua(fonte, "", src, tgt)
        ponto = cru[:len(cru) - len(c)].strip()
        ate = len(c)
        # fechou uma oração: o trecho acaba em pontuação, sem corte à força. Vale para os dois textos, o do trecho sozinho e o da
        # frase ouvida inteira: se um deles ainda ouve a fala pela metade, o fim da tradução não é de confiança
        completo = not seg.cortado and all(FIM_DE_ORACAO.search(t) is not None and not RETICENCIAS.search(t)
                                           for t in (seg.text, inteira))
        # num computador lento, traduzir duas vezes atrasaria tudo: ali o trecho é dito inteiro, como até a 0.2.2
        if not completo and self.stats["mt1_ms"] * self.relogio < TRADUZIR_RAPIDO:
            ouvidas, k = palavras(fonte, src), FIRME_K * (3 if src in ("zh", "ja") else 1)      # no chinês cada letra conta uma
            corte = ouvidas[-k][1] if len(ouvidas) > k + 2 else 0
            ate = firme_ate(c, self._continua(fonte[:corte].rstrip(), dito, src, tgt).lstrip(PONTAS), tgt) if corte else 0
            if not ate and linha.vazios >= 1:
                ate = len(c)                 # segundo trecho seguido sem nada firme: melhor dizer do que deixar o público esperando
        solta, guarda = c[:ate].rstrip(), c[ate:].strip()
        linha.vazios = linha.vazios + 1 if guarda and not solta else 0
        linha.resto = ""
        if guarda:                           # as palavras ouvidas que o fim guardado traduz: as últimas, na mesma proporção
            ouvidas, n = palavras(fonte, src), len(palavras(guarda, tgt)) + FIRME_K
            linha.resto = fonte[ouvidas[-n][1]:] if n < len(ouvidas) else fonte
        linha.origem, linha.dito, linha.guarda = inteira, linha.junta(dito + ponto, solta), guarda
        linha.idioma, linha.ultimo, linha.quem, linha.fim = seg.lang or "", seg.id, seg.quem, seg.text
        return solta, guarda

    def _acerta_o_guardado(self, linha: _Linha, dizer: bool) -> None:
        """O fim de tradução que ficou esperando. dizer=True: a frase não continua (pausa, outra pessoa, outra frase), ele é dito
        como está. dizer=False: chegou a continuação, e ele vai ser traduzido de novo junto com ela."""
        p, linha.pend = linha.pend, None
        if p is None:
            return
        seg, grupos = p
        if dizer and linha.guarda:
            texto, linha.guarda, linha.resto = linha.guarda, "", ""
            linha.dito = linha.junta(linha.dito, texto)
            self._na_fila(linha.fala, self._fala, seg, linha, grupos, texto, 0.0, True)
        else:
            for chs in grupos.values():
                for ch in chs:
                    ch.adia(seg.id)          # se nada foi dito por este trecho, a vez passa para o próximo sem contar como frase pulada

    def _falhou(self, seg: Segment, tgt: str, grupos: dict[int, list[ChannelOut]], e: Exception) -> None:
        if seg.vez != self._vez or not self.running:
            return
        log.warning("tradução do trecho %s para %s falhou: %s", seg.id, tgt, e)
        self.stats["mt_fail"] += 1
        self._falhas_mt += 1
        if self._falhas_mt == 4 and getattr(self.translator, "alive", lambda: False)() and hasattr(self.translator, "stop"):
            log.warning("quatro traduções seguidas falharam: desligando o tradutor, para ele ser ligado de novo")
            self.translator.stop()           # quem cuida da sessão vê que caiu e liga outra vez
        self._error(f"Tradução para {LANGS[tgt].nome if tgt in LANGS else tgt} falhou: {e}")
        for chs in grupos.values():
            for ch in chs:
                ch.desiste(seg.id)

    def _velocidade(self, seg: Segment, linha: _Linha, chs: list[ChannelOut], texto: str) -> float:
        """Com fila na frente, ou com uma tradução mais comprida que a fala, a voz apressa um pouco (no máximo 35%) para
        alcançar quem fala. Vai mudando aos poucos: a mesma pessoa não pode soar lenta numa frase e corrida na outra."""
        na_frente = max(ch.ahead_s(seg.id) for ch in chs)
        if na_frente <= 0.05 and seg.pausa >= 2.0:
            linha.ritmo = 1.0
        natural = len(texto) / letras_por_segundo(linha.lang)
        alvo = max(0.8, natural / max(0.8, seg.dur)) ** 0.5 * (1.0 + 0.2 * max(0.0, na_frente - 0.3))
        linha.ritmo += 0.4 * (min(VELOCIDADE_MAX, max(1.0, alvo)) - linha.ritmo)
        return round(linha.ritmo, 3)

    def _fala(self, seg: Segment, linha: _Linha, grupos: dict[int, list[ChannelOut]], texto: str, mt_ms: float,
              mais: bool = False) -> None:
        """mais=True: é o fim guardado de um trecho que já pode ter falado a sua parte; entra logo depois dela."""
        tgt = linha.lang
        try:
            if seg.vez != self._vez or not self.running:
                return
            if LANGS[tgt].tts == "kokoro" and not self.tts.ready_for(tgt) and self.tts.has_kokoro():
                self.tts.load_kokoro()               # idioma recém-adicionado: espera a voz terminar de carregar
            if not self.tts.ready_for(tgt):
                raise RuntimeError(f"sem voz para {tgt}")
            vivos = grupos if mais else self._vivos(seg, grupos)
            if not vivos:
                return
            v = self._velocidade(seg, linha, [ch for chs in vivos.values() for ch in chs], texto)
            for sid, chs in vivos.items():
                t0 = time.time()
                modo = self.ch_cfg[chs[0].cid].voice_mode if chs[0].cid in self.ch_cfg else "auto"
                dito = concorda_genero(texto, tgt, modo if modo in ("M", "F") else (seg.gender or "M"))
                x, sr = self.tts.synth(dito, tgt, sid, v)
                a = finish_tts(x, sr, self._tts_target(), aperta=v > 1.12)       # com pressa, as pausas das vírgulas encolhem
                ms = (time.time() - t0) * 1000
                self._media("tts_ms", ms)
                pronta = (self.ring.write_pos - seg.end16 * 3) / SR
                for ch in chs:
                    ch.set_tts(seg.id, a, dito, v, (sid, seg.quem), mais=mais)
                log.info("trecho %d em %s: traduzir %.0f ms, falar %.0f ms (%.1f s, velocidade %.2f), pronta %.1f s depois da frase, "
                         "%.1f s na frente", seg.id, tgt, mt_ms, ms, len(a) / SR, v, pronta, chs[0].ahead_s(seg.id))
        except Exception as e:  # noqa: BLE001
            self._falhou(seg, tgt, grupos, e)

    def _tts_target(self) -> float:
        if self.cfg.match_level and self._speech_rms > 0:
            return float(min(0.25, max(0.03, self._speech_rms)))
        return 0.08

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
        lang = self.current_lang if ativo else None
        chs = []
        for ch in self.channels:
            chs.append({
                "id": ch.cid, "lang": ch.lang, "level": ch.level, "mode": ch.modo_para_a_tela(),
                "spoken": bool(lang and ch.lang == lang), "lag": ch.atraso_s, "text": ch.last_text,
                "n_tts": ch.n_tts, "n_pass": ch.n_pass, "n_perdidas": ch.n_perdidas,
            })
        return {
            "running": self.running, "in_level": self.in_level, "speaking": speaking, "lang": lang,
            "gender": self.current_gender if ativo else None, "f0": self.current_f0,
            "text": self.last_text, "text_lang": self.last_lang, "channels": chs,
            "stats": dict(self.stats), "errors": list(self.errors[-5:]),
            "err_age": (now - self._err_t) if self._err_t else None,
            "candidates": list(self.candidates),
        }
