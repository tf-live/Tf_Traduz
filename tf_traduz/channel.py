"""Canal de saída de um idioma. Só há duas situações:

- a pessoa fala o idioma deste canal -> ele toca o ORIGINAL, contínuo (com as pausas, as risadas e a música), no atraso alvo;
- a pessoa fala outro idioma         -> ele toca a TRADUÇÃO. Se ela atrasar ou falhar, a frase é pulada. O original nunca
  entra sozinho no lugar de uma tradução: isso só acontece com o botão FORÇAR ORIGINAL.

Cada trecho de fala vira um item na fila do canal, sempre na ordem em que foi falado:
- 'wait'    : ainda não se sabe o idioma do trecho (só acontece na primeira fala depois do INICIAR);
- 'pass'    : o trecho está no idioma deste canal -> toca o original (lido da memória, com atraso);
- 'pending' : o trecho é de outro idioma -> a tradução está sendo preparada;
- 'tts'     : tradução pronta (fala gerada);
- 'corte'   : tocava o original, mas o trecho era de outro idioma -> cala na hora (a tradução vem logo atrás);
- 'skip'    : trecho sem fala útil, ou tradução que não chegou a tempo.

A fila garante que nada encavala: um item só começa quando o anterior terminou. Quando o canal está adiantado, ele espera
o atraso alvo; quando está atrasado, come as pausas para alcançar.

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
EMENDA = int(SR * 0.02)             # cruzamento curto quando o original pula ou volta um pedaço de pausa
FOLGA = int(SR * 0.12)              # quanto o original pode andar fora do atraso alvo antes de se acertar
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
    text: str = ""
    t_decided: float = 0.0
    pausa: float = 9.0              # silêncio antes deste trecho (s)
    outro: bool = False             # é fala de outro idioma: o original dela não pode sair aqui, nem se a tradução falhar
    velocidade: float = 1.0
    quem: object = None             # de quem é a fala: entre duas pessoas a tradução respira mais


class ChannelOut:
    def __init__(self, cid: str, lang: str, ring: Ring, delay_s: float = 2.5,
                 timeout_s: float = 10.0, gap_s: float = 0.10):
        self.cid = cid
        self.lang = lang
        self.ring = ring
        self.delay = int(delay_s * SR)
        self.timeout = int(timeout_s * SR)
        self.gap = int(gap_s * SR)
        self.gap_voz = int(0.40 * SR)   # respiro quando troca entre original e tradução (troca de voz)
        self.gap_pessoa = int(0.35 * SR)     # e entre as traduções de duas pessoas diferentes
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
        self._quem_som: object = None   # e de quem era, se foi tradução
        self._orig: Optional[int] = None     # o original está no ar: próxima amostra dele a tocar
        self._entra = False             # o original vai começar: a primeira ponta entra suave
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
        self.atraso_s = 0.0             # da primeira palavra falada à primeira palavra que saiu neste canal
        self.n_tts = 0
        self.n_pass = 0
        self.n_perdidas = 0             # frases que este canal não disse: a tradução falhou ou não chegou a tempo
        self.n_skip = 0

    # ------------------------------------------------------------------ fila (chamado pelo motor)
    def add(self, item: Item) -> None:
        with self._lock:
            item.outro = item.kind == "pending"
            self.items.append(item)
            self._mapa.append([item.seg_id, item.onset, item.end, item.kind in ("pass", "wait")])

    def _marca(self, seg_id: int, toca_original: bool) -> None:
        for m in self._mapa:
            if m[0] == seg_id:
                m[3] = toca_original

    def _find(self, seg_id: int) -> Optional[Item]:
        for it in self.items:
            if it.seg_id == seg_id and it.kind != "corte":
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
            if it is None or it.kind == "tts":
                return
            if it.kind == kind:
                return
            if it.kind == "pass" and it.started:
                if kind == "pending":
                    # já tocava o original de um trecho que é de outro idioma: cala na hora e põe a tradução no lugar
                    i = self.items.index(it)
                    it.kind = "corte"
                    self.items.insert(i + 1, Item(seg_id=seg_id, onset=it.onset, end=it.end, kind="pending",
                                                  t_decided=time.time(), pausa=it.pausa, outro=True))
                    self._marca(seg_id, False)
                return
            it.kind = kind
            it.outro = kind == "pending" or (kind == "skip" and it.outro)
            it.t_decided = time.time()
            self._marca(seg_id, kind in ("pass", "wait"))

    def set_end(self, seg_id: int, end: int) -> None:
        with self._lock:
            for it in self.items:           # pode haver dois itens do mesmo trecho (o corte e a tradução)
                if it.seg_id == seg_id:
                    it.end = end
            for m in self._mapa:
                if m[0] == seg_id:
                    m[2] = end

    def set_tts(self, seg_id: int, audio: np.ndarray, text: str, velocidade: float = 1.0, quem: object = None,
                mais: bool = False) -> bool:
        """A tradução falada do trecho. mais=True: é o fim dela, que ficou esperando; se o trecho já falou a sua parte, entra
        logo depois, antes do trecho seguinte."""
        with self._lock:
            for it in self.items:
                if it.seg_id == seg_id and it.kind == "pending":
                    it.audio = audio
                    it.text = text
                    it.velocidade = velocidade
                    it.quem = quem
                    it.pos = 0
                    it.kind = "tts" if len(audio) else "skip"
                    return True
            if mais and len(audio):
                fim = next((m[2] for m in self._mapa if m[0] == seg_id and m[2] is not None), self.ring.write_pos)
                novo = Item(seg_id=seg_id, onset=fim, end=fim, kind="tts", contiguous=True, audio=audio, text=text, pausa=0.0,
                            outro=True, velocidade=velocidade, quem=quem)
                k = next((i for i, it in enumerate(self.items) if it.seg_id > seg_id), len(self.items))
                self.items.insert(k, novo)
                return True
        return False

    def adia(self, seg_id: int) -> None:
        """Nada firme para dizer neste trecho ainda: a tradução dele vai junto com a do próximo. Não é frase pulada."""
        with self._lock:
            for it in self.items:
                if it.seg_id == seg_id and it.kind == "pending":
                    it.kind = "skip"

    def desiste(self, seg_id: int) -> bool:
        """A tradução deste trecho falhou ou vai chegar tarde demais: pula a frase. Devolve se havia o que pular."""
        with self._lock:
            for it in self.items:
                if it.seg_id == seg_id and it.kind in ("pending", "wait"):
                    it.kind = "skip"
                    self.n_perdidas += 1
                    return True
        return False

    def clear(self) -> None:
        with self._lock:
            self.items.clear()
            self._gap_left = 0
            self._fim_som = -10 * SR
            self._tipo_som = ""
            self._quem_som = None
            self._orig = None
            self._bypass_pos = None
            self._bed_pos = None
            self._bed_g = 0.0
            self._g = self._m = None
            self._mapa.clear()
            self.atraso_s = 0.0

    def ocioso(self) -> bool:
        """Nada para dizer: a fila está vazia (o original pode seguir no ar)."""
        return not self.items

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
                    tot += len(it.audio) - it.pos
                elif it.kind == "pass":
                    fim = it.end if it.end is not None else w
                    tot += max(0, fim - (self._orig if it.started and self._orig is not None else it.onset))
                elif it.kind in ("pending", "wait") and it.end is not None:
                    tot += it.end - it.onset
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
        if abs(pos - target) > FOLGA:                # relógios derivaram: passa para o ponto certo cruzando os dois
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

    def _le_original(self, k: int, sai: bool = False) -> np.ndarray:
        """As próximas k amostras do original que está no ar. sai=True: é a última ponta, termina suave."""
        x = self.ring.read(self._orig, k)
        if self._entra:
            m = min(k, FADE)
            x[:m] *= np.linspace(0.0, 1.0, m, dtype=np.float32)
            self._entra = False
        if sai:
            m = min(k, FADE)
            x[-m:] *= np.linspace(1.0, 0.0, m, dtype=np.float32)
        self._orig += k
        return x

    def _pausa_do_original(self, w: int, falta: int, ate: Optional[int]) -> np.ndarray:
        """O original numa pausa entre dois trechos (respiração, ambiente, música). É aqui que ele se acerta com o atraso
        alvo: atrasado, pula um pedaço da pausa; adiantado (os relógios das placas nunca são iguais), repete um pedacinho.
        ate = onde começa o próximo trecho: a pausa nunca passa dali."""
        alvo = w - self.delay - falta
        if ate is not None:
            alvo = min(alvo, ate)
        k = falta if ate is None else min(falta, ate - self._orig)
        fora = alvo - self._orig
        if abs(fora) <= FOLGA or k <= 0:
            return self._le_original(k) if k > 0 else np.zeros(0, np.float32)
        if ate is not None:
            k = min(falta, max(EMENDA, ate - alvo)) if ate - alvo > 0 else min(falta, EMENDA)
        m = min(k, EMENDA)
        velho = self.ring.read(self._orig, m)
        ini = alvo if ate is None or ate - alvo >= k else ate - k       # chega certinho no começo do próximo trecho
        novo = self.ring.read(ini, k)
        r = np.linspace(0.0, 1.0, m, dtype=np.float32)
        novo[:m] = velho * (1.0 - r) + novo[:m] * r
        self._orig = ini + k
        return novo

    def render(self, n: int) -> np.ndarray:
        """Produz n amostras (48 kHz mono) deste canal."""
        if self.force_original:
            with self._lock:
                self.items.clear()
                self._gap_left = 0
                self._orig = None
            out = self._continuous("_bypass_pos", n, int(0.15 * SR))
            self._bed_pos, self._bed_g = None, 0.0
            self.mode_now = "original"
            self.atraso_s = 0.15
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
                it = self.items[0] if self.items else None
                if it is not None and it.kind == "skip" and not (it.outro and self._orig is not None):
                    self.items.popleft()
                    self.n_skip += 1
                    continue

                # ---- o original está no ar neste canal
                if self._orig is not None:
                    passing, mode = True, "original"
                    if it is not None and it.kind == "corte":
                        k = min(n - filled, FADE)
                        out[filled:filled + k] = self._le_original(k, sai=True)
                        filled += k
                        self._fecha_original(filled)
                        self.items.popleft()
                        continue
                    if it is not None and it.kind == "pass" and (it.started or self._orig >= it.onset):
                        it.started = True
                        limite = it.end if it.end is not None else w - self.guard
                        k = min(n - filled, limite - self._orig)
                        if k > 0:
                            out[filled:filled + k] = self._le_original(k)
                            filled += k
                        elif it.end is None:
                            break                       # encostou no ao vivo: espera chegar mais áudio
                        if it.end is not None and self._orig >= it.end:
                            self.items.popleft()
                            self.n_pass += 1
                        self.atraso_s = (w - self._orig) / SR
                        continue
                    ate = None if it is None else it.onset
                    if ate is not None and ate - self._orig <= 0:       # o próximo trecho é de outro idioma: o original para aqui
                        k = min(n - filled, FADE)
                        out[filled:filled + k] = self._le_original(k, sai=True)
                        filled += k
                        self._fecha_original(filled)
                        continue
                    x = self._pausa_do_original(w, n - filled, ate)
                    out[filled:filled + len(x)] = x
                    filled += len(x)
                    self.atraso_s = (w - self._orig) / SR
                    continue

                if it is None:
                    break
                if it.kind == "corte":
                    self.items.popleft()
                    continue
                if it.kind in ("wait", "pending"):
                    if it.end is not None and (w - it.end) > self.timeout:
                        it.kind = "skip"                # não chegou a tempo: pula a frase (nunca o original no lugar)
                        self.n_perdidas += 1
                        continue
                    mode = "aguardando"
                    break
                if it.kind == "pass":
                    if (w - it.onset) < self.delay:
                        mode = "aguardando"
                        break
                    if self._respira("original", filled):
                        continue
                    self._orig, self._entra, it.started = it.onset, True, True
                    continue
                if it.kind == "tts":
                    a = it.audio
                    if not it.started:
                        outra = it.quem is not None and self._quem_som is not None and it.quem != self._quem_som
                        respiro = self.gap_pessoa if outra else 0 if it.contiguous or it.pausa < 0.3 else self.gap
                        if self._respira("traducao", filled, respiro):
                            continue
                        it.started, self._quem_som = True, it.quem
                        self.last_text = it.text
                        self.atraso_s = (w - it.onset) / SR
                    k = min(n - filled, len(a) - it.pos)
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

    def _fecha_original(self, filled: int) -> None:
        self._orig = None
        self._terminou("original", filled)

    def _terminou(self, tipo: str, filled: int) -> None:
        self._tipo_som = tipo
        self._fim_som = self._opos + filled

    def _respira(self, tipo: str, filled: int, gap: int = 0) -> bool:
        """Antes de começar um trecho: garante o respiro desde o fim do anterior. Troca entre original e
        tradução (troca de voz) pede 0,4 s; entre duas traduções, só o que a pessoa também respirou.
        O silêncio que já passou conta."""
        if not self._tipo_som:
            return False
        preciso = self.gap_voz if tipo != self._tipo_som else gap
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

    # ------------------------------------------------------------------ tela
    def modo_para_a_tela(self) -> str:
        """Enquanto o canal traduz, o aviso fica firme em "tradução": o respiro entre duas frases não é outra situação."""
        if self.mode_now in ("aguardando", "livre") and self._tipo_som == "traducao" and self._opos - self._fim_som < 5 * SR:
            return "traducao"
        return self.mode_now

    # ------------------------------------------------------------------ ajustes
    def set_volume_db(self, v: float) -> None:
        self.gain = from_db(v)

    def set_bed(self, ligado: bool, db: float) -> None:
        """Bafinho: liga/desliga e volume em dB, medido em relação ao original em volume normal."""
        novo = from_db(db) if ligado else 0.0
        self._bed_ref = max(novo, self.bed_gain, self._bed_g)
        self.bed_gain = novo
