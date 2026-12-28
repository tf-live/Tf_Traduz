"""Canal de saída de um idioma.

Cada trecho de fala vira um item na fila do canal, sempre na ordem em que foi falado:
- 'wait'    : ainda não se sabe o idioma do trecho;
- 'pass'    : o trecho está no idioma deste canal -> toca o ORIGINAL (lido da memória, com atraso);
- 'pending' : o trecho é de outro idioma -> a tradução está sendo preparada;
- 'tts'     : tradução pronta (fala gerada);
- 'skip'    : trecho sem fala útil.

A fila garante que nada encavala: um item só começa quando o anterior terminou. Quando o canal
está adiantado, ele espera o atraso alvo; quando está atrasado, come as pausas para alcançar.

Bafinho: o original contínuo, baixinho, por baixo da tradução, fazendo a base. Sai com o mesmo atraso
dos canais, liga, desliga e muda de volume sem estalo. Ele se cala nas falas que este canal vai tocar em
volume normal: sem isso, com o canal atrasado, a mesma frase seria ouvida duas vezes, primeiro baixinho
e depois alta.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

from .dsp import SR, from_db, soft_limit
from .ring import Ring

FADE = int(SR * 0.006)
FADE_VOLUME = int(SR * 0.01)        # volume e mudo: curto o bastante para parecer na hora, sem estalo
FADE_BAFO = int(SR * 0.15)          # entrada e saída suaves do bafinho
MAPA = 32                           # quantos trechos recentes o canal lembra (o atraso máximo é de 8 s)


@dataclass
class Item:
    seg_id: int
    onset: int                      # posição (48 kHz) do início do trecho no original
    end: Optional[int] = None       # posição do fim (None enquanto a pessoa ainda fala)
    kind: str = "wait"
    contiguous: bool = False        # colado no trecho anterior (corte forçado)
    audio: Optional[np.ndarray] = None
    pos: int = 0
    started: bool = False
    fallback: bool = False          # tocando o original porque a tradução falhou
    text: str = ""
    t_decided: float = 0.0
    fade_in: bool = False
    extra: bool = False             # tradução emendada depois do original (o original deste trecho já tocou aqui)


class ChannelOut:
    def __init__(self, cid: str, lang: str, ring: Ring, delay_s: float = 2.5,
                 timeout_s: float = 12.0, gap_s: float = 0.10):
        self.cid = cid
        self.lang = lang
        self.ring = ring
        self.delay = int(delay_s * SR)
        self.timeout = int(timeout_s * SR)
        self.gap = int(gap_s * SR)
        self.gap_voz = int(0.40 * SR)   # respiro quando troca entre original e tradução (troca de voz)
        self.guard = int(0.03 * SR)
        # ajustes do usuário
        self.gain = 1.0
        self.mute = False
        self.force_original = False     # botão de pânico: passa o original direto
        self.bed_gain = 0.0             # bafinho: original baixinho por baixo da tradução (0 = desligado)
        # estado
        self.items: deque[Item] = deque()
        self._lock = threading.Lock()
        self._gap_left = 0
        self._opos = 0                  # quantas amostras este canal já entregou
        self._fim_som = -10 * SR        # em que ponto da saída terminou o último trecho
        self._tipo_som = ""             # e o que ele era: original | traducao
        self._last_pass_end = -1
        self._bypass_pos: Optional[int] = None
        self._bed_pos: Optional[int] = None
        self._bed_g = 0.0               # volume do bafinho neste instante (anda até bed_gain aos poucos)
        self._bed_ref = 0.0             # tamanho da mudança em curso: qualquer uma leva no máximo 0,15 s
        self._g: Optional[float] = None  # volume do canal neste instante (idem, para não estalar)
        self._m: Optional[float] = None  # e o mudo (1 = aberto, 0 = calado)
        self.escuta: Optional[Callable[[np.ndarray], None]] = None   # "ouvir no PC": recebe o canal antes do MUDO
        self._mapa: deque[list] = deque(maxlen=MAPA)   # [trecho, início, fim, este canal toca o original dele?]
        # para a tela
        self.level = 0.0
        self.mode_now = "livre"         # livre | original | traducao | aguardando
        self.last_text = ""
        self.n_tts = 0
        self.n_pass = 0
        self.n_fallback = 0
        self.n_skip = 0
        self.n_timeout = 0

    # ------------------------------------------------------------------ fila (chamado pelo motor)
    def add(self, item: Item) -> None:
        with self._lock:
            self.items.append(item)
            self._mapa.append([item.seg_id, item.onset, item.end, item.kind in ("pass", "wait")])

    def _marca(self, seg_id: int, toca_original: bool) -> None:
        for m in self._mapa:
            if m[0] == seg_id:
                m[3] = toca_original

    def _find(self, seg_id: int) -> Optional[Item]:
        for it in self.items:
            if it.seg_id == seg_id:
                return it
        return None

    def state(self, seg_id: int) -> tuple[str, bool]:
        with self._lock:
            it = self._find(seg_id)
            return (it.kind, it.started) if it else ("gone", True)

    def decide(self, seg_id: int, kind: str) -> None:
        """Define o destino do trecho: 'pass' (original), 'pending' (tradução) ou 'skip'."""
        with self._lock:
            it = self._find(seg_id)
            if it is None:
                return
            if it.kind == "pass" and it.started and kind != "pass":
                return                      # já está tocando o original; não dá para "destocar"
            it.kind = kind
            it.t_decided = time.time()
            self._marca(seg_id, kind in ("pass", "wait"))

    def set_end(self, seg_id: int, end: int) -> None:
        with self._lock:
            for it in self.items:           # pode haver dois itens do mesmo trecho (original + tradução)
                if it.seg_id == seg_id:
                    it.end = end
            for m in self._mapa:
                if m[0] == seg_id:
                    m[2] = end

    def set_tts(self, seg_id: int, audio: np.ndarray, text: str) -> None:
        with self._lock:
            for it in self.items:
                if it.seg_id == seg_id and it.kind == "pending":
                    it.audio = audio
                    it.text = text
                    it.pos = 0
                    it.kind = "tts" if len(audio) else "skip"
                    return

    def fallback(self, seg_id: int) -> None:
        """A tradução falhou: toca o original desse trecho (se ele já tocou aqui, só desiste)."""
        with self._lock:
            for it in self.items:
                if it.seg_id == seg_id and it.kind == "pending":
                    it.kind = "skip" if it.extra else "pass"
                    it.fallback = True
                    self.n_fallback += 1
                    self._marca(seg_id, True)
                    return

    def drop(self, seg_id: int) -> bool:
        """Desiste da tradução deste trecho (canal atrasado demais). Devolve se havia algo a descartar."""
        with self._lock:
            for it in self.items:
                if it.seg_id == seg_id and it.kind in ("pending", "wait"):
                    it.kind = "skip"
                    return True
        return False

    def append_translation_after(self, seg_id: int) -> None:
        """O original já começou a tocar, mas o trecho era de outro idioma: emenda a tradução depois."""
        with self._lock:
            for i, it in enumerate(self.items):
                if it.seg_id == seg_id:
                    novo = Item(seg_id=seg_id, onset=it.onset, end=it.end, kind="pending", t_decided=time.time(),
                                extra=True)
                    self.items.insert(i + 1, novo)
                    return

    def clear(self) -> None:
        with self._lock:
            self.items.clear()
            self._gap_left = 0
            self._fim_som = -10 * SR
            self._tipo_som = ""
            self._bypass_pos = None
            self._bed_pos = None
            self._bed_g = 0.0
            self._g = self._m = None
            self._mapa.clear()

    def backlog_s(self) -> float:
        """Quanto o canal está atrás do ao vivo (s)."""
        with self._lock:
            if not self.items:
                return 0.0
            return max(0.0, (self.ring.write_pos - self.items[0].onset) / SR)

    def ahead_s(self, seg_id: int) -> float:
        """Quanto áudio ainda vai tocar neste canal ANTES da tradução do trecho seg_id (s).

        É a fila de verdade: o que está tocando agora mais o que já está na frente. Traduções que
        ainda não ficaram prontas entram pela duração da fala original (estimativa)."""
        with self._lock:
            w = self.ring.write_pos
            tot = self._gap_left
            for it in self.items:
                if it.seg_id == seg_id and it.kind in ("pending", "wait", "tts"):
                    break
                if it.kind == "tts" and it.audio is not None:
                    tot += len(it.audio) - it.pos + self.gap
                elif it.kind == "pass":
                    fim = it.end if it.end is not None else w
                    tot += max(0, fim - (it.pos if it.started else it.onset))
                elif it.kind in ("pending", "wait") and it.end is not None:
                    tot += it.end - it.onset + self.gap
            return tot / SR

    def queued_audio_s(self) -> float:
        with self._lock:
            tot = 0
            for it in self.items:
                if it.kind == "tts" and it.audio is not None:
                    tot += len(it.audio) - it.pos
                elif it.kind in ("pass", "pending", "wait") and it.end is not None:
                    tot += max(0, it.end - max(it.pos, it.onset)) if it.kind == "pass" else (it.end - it.onset)
            return tot / SR

    # ------------------------------------------------------------------ saída (chamado pela placa de som)
    def _continuous(self, attr: str, n: int, delay: int) -> np.ndarray:
        """Leitura contínua do original com atraso fixo; corrige sozinha se os relógios derivarem."""
        w = self.ring.write_pos
        pos = getattr(self, attr)
        target = w - delay - n
        if pos is None:
            pos = target
        out = self.ring.read(pos, n)
        if abs(pos - target) > int(0.12 * SR):       # relógios derivaram: passa para o ponto certo cruzando os dois
            r = np.linspace(0.0, 1.0, n, dtype=np.float32)
            out = out * (1.0 - r) + self.ring.read(target, n) * r
            pos = target
        setattr(self, attr, pos + n)
        return out

    def _bafinho(self, out: np.ndarray, n: int, passando: bool) -> np.ndarray:
        """Soma o original baixinho. Chamado com a mixagem do canal pronta, antes do volume."""
        alvo = self.bed_gain
        if alvo > 0.0:
            p = self._bed_pos if self._bed_pos is not None else self.ring.write_pos - self.delay - n
            fim = p + n + FADE_BAFO                  # olha um pouco à frente: chega calado ao começo da fala
            with self._lock:
                cala = passando or any(toca and ini < fim and (f is None or f > p) for _, ini, f, toca in self._mapa)
            if cala:
                alvo = 0.0
        if alvo <= 0.0 and self._bed_g <= 0.0:
            self._bed_pos = None
            return out
        passo = max(self._bed_ref, 1e-4) * n / FADE_BAFO
        g = self._bed_g + float(np.clip(alvo - self._bed_g, -passo, passo))
        env = np.linspace(self._bed_g, g, n, endpoint=False, dtype=np.float32)
        out = out + env * self._continuous("_bed_pos", n, self.delay)
        self._bed_g = g if g > 1e-6 else 0.0
        return out

    def render(self, n: int) -> np.ndarray:
        """Produz n amostras (48 kHz mono) deste canal."""
        if self.force_original:
            with self._lock:
                self.items.clear()
                self._gap_left = 0
            out = self._continuous("_bypass_pos", n, int(0.15 * SR))
            self._bed_pos, self._bed_g = None, 0.0
            self.mode_now = "original"
            self._opos += n
            return self._finish(out)
        self._bypass_pos = None

        out = np.zeros(n, dtype=np.float32)
        filled = 0
        mode = "livre"
        passing = False
        with self._lock:
            w = self.ring.write_pos
            while filled < n:
                if self._gap_left > 0:
                    k = min(n - filled, self._gap_left)
                    self._gap_left -= k
                    filled += k
                    continue
                if not self.items:
                    break
                it = self.items[0]
                if it.kind == "skip":
                    self.items.popleft()
                    self.n_skip += 1
                    continue
                if it.kind in ("wait", "pending"):
                    if it.end is not None and (w - it.end) > self.timeout:
                        # demorou demais: melhor o original do que o silêncio (se ele já tocou aqui, segue em frente)
                        it.kind = "skip" if it.extra else "pass"
                        it.fallback = True
                        self.n_timeout += 1
                        continue
                    mode = "aguardando"
                    break
                if it.kind == "pass":
                    if not it.started:
                        colado = it.contiguous and it.onset == self._last_pass_end
                        if not colado and (w - it.onset) < self.delay:
                            mode = "aguardando" if mode == "livre" else mode
                            break
                        if not colado and self._respira("original", filled):
                            continue
                        it.started = True
                        it.pos = it.onset
                        it.fade_in = not colado
                    limit = it.end if it.end is not None else (w - self.guard)
                    k = min(n - filled, limit - it.pos)
                    if k <= 0:
                        if it.end is not None:
                            self._last_pass_end = it.end
                            self.items.popleft()
                            self.n_pass += 1
                            self._terminou("original", filled)
                            continue
                        break                       # encostou no ao vivo: espera chegar mais áudio
                    chunk = self.ring.read(it.pos, k)
                    if it.fade_in:
                        m = min(k, FADE)
                        chunk[:m] *= np.linspace(0.0, 1.0, m, dtype=np.float32)
                        it.fade_in = False
                    it.pos += k
                    if it.end is not None and it.pos >= it.end:
                        nxt = self.items[1] if len(self.items) > 1 else None
                        emenda = nxt is not None and nxt.kind == "pass" and nxt.contiguous and nxt.onset == it.end
                        if not emenda:
                            m = min(k, FADE)
                            chunk[-m:] *= np.linspace(1.0, 0.0, m, dtype=np.float32)
                        self._last_pass_end = it.end
                        self.items.popleft()
                        self.n_pass += 1
                        self._terminou("original", filled + k)
                    out[filled:filled + k] = chunk
                    filled += k
                    mode = "original"
                    passing = True
                    continue
                if it.kind == "tts":
                    a = it.audio
                    if not it.started and self._respira("traducao", filled):
                        continue
                    k = min(n - filled, len(a) - it.pos)
                    if not it.started:
                        it.started = True
                        self.last_text = it.text
                    out[filled:filled + k] = a[it.pos:it.pos + k]
                    it.pos += k
                    filled += k
                    mode = "traducao"
                    if it.pos >= len(a):
                        self.items.popleft()
                        self.n_tts += 1
                        self._terminou("traducao", filled)
                    continue
                self.items.popleft()                # tipo desconhecido: descarta
        out = self._bafinho(out, n, passing)
        self.mode_now = mode
        self._opos += n
        return self._finish(out)

    def _terminou(self, tipo: str, filled: int) -> None:
        self._tipo_som = tipo
        self._fim_som = self._opos + filled

    def _respira(self, tipo: str, filled: int) -> bool:
        """Antes de começar um trecho: garante o respiro desde o fim do anterior. Troca entre original e
        tradução (troca de voz) pede 0,4 s; tradução seguida de tradução, 0,1 s; original seguido de original,
        nada. O silêncio que já passou conta."""
        if not self._tipo_som:
            return False
        preciso = self.gap_voz if tipo != self._tipo_som else (self.gap if tipo == "traducao" else 0)
        falta = preciso - (self._opos + filled - self._fim_som)
        if falta <= 0:
            return False
        self._gap_left = falta
        return True

    @staticmethod
    def _anda(out: np.ndarray, antes: float, alvo: float) -> np.ndarray:
        """Aplica um volume. Se ele mudou, anda até o novo valor em 10 ms, para não estalar."""
        if antes != alvo:
            env = np.full(len(out), alvo, dtype=np.float32)
            m = min(len(out), FADE_VOLUME)
            env[:m] = np.linspace(antes, alvo, m, endpoint=False, dtype=np.float32)
            return out * env
        return out if alvo == 1.0 else out * np.float32(alvo)

    def _finish(self, out: np.ndarray) -> np.ndarray:
        g, m = self.gain, 0.0 if self.mute else 1.0
        g0, m0 = g if self._g is None else self._g, m if self._m is None else self._m
        self._g, self._m = g, m
        escuta = self.escuta
        if escuta is None and m0 == 0.0 and m == 0.0:
            self.level = 0.0
            return np.zeros(len(out), dtype=np.float32)
        out = soft_limit(self._anda(out, g0, g)).astype(np.float32, copy=False)
        if escuta is not None:              # o PC ouve o canal como ele é, mesmo calado para quem está do outro lado
            try:
                escuta(out)
            except Exception:  # noqa: BLE001  (ouvir no PC nunca pode derrubar a saída que está no ar)
                self.escuta = None
        out = self._anda(out, m0, m)
        self.level = float(np.max(np.abs(out))) if len(out) else 0.0
        return out

    # ------------------------------------------------------------------ ajustes
    def set_volume_db(self, v: float) -> None:
        self.gain = from_db(v)

    def set_bed(self, ligado: bool, db: float) -> None:
        """Bafinho: liga/desliga e volume em dB, medido em relação ao original em volume normal."""
        novo = from_db(db) if ligado else 0.0
        self._bed_ref = max(novo, self.bed_gain, self._bed_g)
        self.bed_gain = novo
