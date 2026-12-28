"""Entradas e saídas de áudio (PortAudio, via sounddevice).

No Windows o programa usa WASAPI em modo compartilhado, que é o que o Virtual Audio Cable (VAC)
recomenda para compatibilidade: vários programas podem tocar e gravar no mesmo cabo, e o Windows
converte o formato se for preciso. Cada dispositivo é aberto na taxa em que o Windows o configurou;
o programa converte de/para 48 kHz por conta própria (com qualidade melhor que a conversão do cabo).
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

from .dsp import SR, StreamResampler, resample, soft_limit

log = logging.getLogger("tf_traduz.audio")

# Folga dos dispositivos, em segundos. O padrão do Windows dá 22 ms e, com o computador ocupado, o programa chega a
# demorar 54 ms para entregar um bloco: o som picotava (medido no Windows; ver docs/MEDICOES.md).
LATENCIA_ENTRADA = 0.12          # na entrada a folga não atrasa nada: o som é entregue assim que chega
LATENCIA_SAIDA = 0.25            # canais de idioma: já andam segundos atrás, 0,2 s não faz diferença
LATENCIA_RAMAL = 0.08            # Original roteado e fone: menos, para o som não descolar da imagem
_sd = None
_ABERTOS: set = set()       # fluxos em uso: se o Python descartasse um deles, a placa de som chamaria um endereço que já não existe


def sd(asio: bool = False):
    """Carrega o sounddevice só quando precisa (e liga o ASIO antes, se pedido)."""
    global _sd
    if _sd is None:
        if asio:
            os.environ["SD_ENABLE_ASIO"] = "1"
        import sounddevice
        _sd = sounddevice
    return _sd


@dataclass
class Dev:
    index: int
    name: str
    api: str
    n_in: int
    n_out: int
    sr: int

    @property
    def is_vac(self) -> bool:
        n = self.name.lower()
        return "virtual audio cable" in n or "virtual cable" in n

    @property
    def label(self) -> str:
        return self.name if self.api in ("Windows WASAPI", "") else f"{self.name} [{self.api.replace('Windows ', '')}]"


def list_devices(kind: str) -> list[Dev]:
    """Dispositivos de 'input' ou 'output'. No Windows: WASAPI (e ASIO, se ligado)."""
    try:
        s = sd()
        apis = s.query_hostapis()
        devs = s.query_devices()
    except Exception:  # noqa: BLE001
        log.exception("não consegui listar os dispositivos de áudio")
        return []
    out: list[Dev] = []
    for i, d in enumerate(devs):
        api = apis[d["hostapi"]]["name"] if d["hostapi"] < len(apis) else ""
        if sys.platform == "win32" and api not in ("Windows WASAPI", "ASIO"):
            continue
        n_in, n_out = int(d["max_input_channels"]), int(d["max_output_channels"])
        if (kind == "input" and n_in < 1) or (kind == "output" and n_out < 1):
            continue
        out.append(Dev(i, str(d["name"]), api, n_in, n_out, int(round(d["default_samplerate"] or SR))))
    return out


def refresh() -> None:
    """Reenumera os dispositivos (depois de plugar/criar um cabo novo)."""
    try:
        s = sd()
        s._terminate()
        s._initialize()
    except Exception:  # noqa: BLE001
        log.exception("falha ao reenumerar dispositivos")


def find(label: str, kind: str) -> Optional[Dev]:
    if not label:
        return None
    devs = list_devices(kind)
    for d in devs:
        if d.label == label:
            return d
    for d in devs:
        if d.name == label:
            return d
    return None


def microfone_bloqueado() -> bool:
    """O Windows está negando o microfone aos programas? Isso cala qualquer entrada, inclusive a de um cabo virtual:
    ela abre normalmente e só entrega silêncio."""
    if sys.platform != "win32":
        return False
    import winreg
    base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
    for raiz, chave in ((winreg.HKEY_LOCAL_MACHINE, base), (winreg.HKEY_CURRENT_USER, base),
                        (winreg.HKEY_CURRENT_USER, base + r"\NonPackaged")):
        try:
            with winreg.OpenKey(raiz, chave) as k:
                if str(winreg.QueryValueEx(k, "Value")[0]).lower() == "deny":
                    return True
        except OSError:
            pass
    return False


def parse_channels(sel: str, n_avail: int) -> list[int]:
    """'LR' -> [0,1]; '1' -> [0]; '3-4' ou '3+4' -> [2,3]. Canais que não existem são ignorados."""
    sel = (sel or "LR").strip().upper()
    if sel in ("LR", "L+R", "ESTÉREO", "ESTEREO"):
        idx = [0, 1]
    else:
        idx = []
        for part in sel.replace("-", "+").split("+"):
            part = part.strip()
            if part.isdigit():
                idx.append(int(part) - 1)
    idx = [i for i in idx if 0 <= i < n_avail]
    return idx or [0]


class InputStream:
    """Entrada do Original: entrega cada bloco a 48 kHz, em mono (para o motor) e em estéreo (para rotear e ouvir)."""

    def __init__(self, dev: Dev, ch_sel: str, on_block: Callable[[np.ndarray, np.ndarray], None]):
        self.dev = dev
        self.on_block = on_block
        self.nch = max(1, dev.n_in)
        self.sel = parse_channels(ch_sel, self.nch)
        self.rs = StreamResampler(dev.sr, SR, len(self.sel))
        self.stream = None
        self.overflows = 0
        self.errors = 0

    def _cb(self, indata, frames, t, status) -> None:
        if status and status.input_overflow:
            self.overflows += 1
        try:
            x = np.ascontiguousarray(indata[:, self.sel], dtype=np.float32)      # cópia: a placa reaproveita a memória
            if len(self.sel) == 1:
                mono = self.rs.process(x[:, 0])
                self.on_block(mono, np.stack([mono, mono], axis=1))
            else:
                y = self.rs.process(x)
                self.on_block(y.mean(axis=1), y[:, :2])
        except Exception:  # noqa: BLE001  (um erro aqui não pode derrubar a entrada)
            self.errors += 1
            if self.errors <= 3:
                log.exception("erro na entrada %s", self.dev.name)

    def start(self) -> None:
        s = sd()
        self.stream = s.InputStream(device=self.dev.index, samplerate=self.dev.sr, channels=self.nch,
                                    dtype="float32", latency=LATENCIA_ENTRADA, callback=self._cb)
        _ABERTOS.add(self)
        self.stream.start()

    def stop(self) -> None:
        st, self.stream = self.stream, None
        _ABERTOS.discard(self)
        if st is not None:
            try:
                st.stop()
                st.close()
            except Exception:  # noqa: BLE001
                log.exception("erro ao fechar a entrada")

    def active(self) -> bool:
        return bool(self.stream is not None and self.stream.active)


class OutputStream:
    """Uma saída: puxa blocos a 48 kHz de quem produz o som e entrega na taxa do dispositivo.

    lados=1: o mesmo som em todos os canais escolhidos (canais de idioma). lados=2: estéreo (Original e fone)."""

    def __init__(self, dev: Dev, ch_sel: str, render: Callable[[int], np.ndarray], lados: int = 1,
                 folga_s: Optional[float] = None):
        self.dev = dev
        self.render = render
        self.lados = lados
        self.folga_s = LATENCIA_SAIDA if folga_s is None else folga_s
        self.nch = max(1, dev.n_out)
        self.sel = parse_channels(ch_sel, self.nch)
        self.rs = StreamResampler(SR, dev.sr, lados)
        self._fifo = np.zeros((0, lados), dtype=np.float32)
        self.stream = None
        self.underflows = 0
        self.errors = 0

    def _cb(self, outdata, frames, t, status) -> None:
        if status and status.output_underflow:
            self.underflows += 1
        try:
            while len(self._fifo) < frames:
                blk = self.rs.process(self.render(480))
                self._fifo = np.concatenate([self._fifo, blk.reshape(-1, self.lados)])
            x = self._fifo[:frames]
            self._fifo = self._fifo[frames:]
            outdata.fill(0.0)
            if self.lados == 2 and len(self.sel) > 1:
                outdata[:, self.sel[0]] = x[:, 0]
                outdata[:, self.sel[1]] = x[:, 1]
            else:
                mono = x[:, 0] if self.lados == 1 else x.mean(axis=1)
                for c in self.sel:
                    outdata[:, c] = mono
        except Exception:  # noqa: BLE001
            outdata.fill(0.0)
            self.errors += 1
            if self.errors <= 3:
                log.exception("erro na saída %s", self.dev.name)

    def start(self) -> None:
        s = sd()
        self.stream = s.OutputStream(device=self.dev.index, samplerate=self.dev.sr, channels=self.nch,
                                     dtype="float32", latency=self.folga_s, callback=self._cb)
        _ABERTOS.add(self)
        self.stream.start()

    def stop(self) -> None:
        st, self.stream = self.stream, None
        _ABERTOS.discard(self)
        if st is not None:
            try:
                st.stop()
                st.close()
            except Exception:  # noqa: BLE001
                log.exception("erro ao fechar a saída")

    def active(self) -> bool:
        return bool(self.stream is not None and self.stream.active)


class NullOutput(threading.Thread):
    """Canal sem dispositivo: consome o áudio no ritmo do relógio, para a fila não crescer
    e para as luzes e medidores continuarem funcionando."""

    def __init__(self, render: Callable[[int], np.ndarray]):
        super().__init__(daemon=True, name="saida-nula")
        self.render = render
        self._halt = threading.Event()

    def run(self) -> None:
        t0 = time.perf_counter()
        n = 0
        while not self._halt.is_set():
            try:
                self.render(960)
            except Exception:  # noqa: BLE001
                log.exception("erro na saída nula")
            n += 960
            wait = t0 + n / SR - time.perf_counter()
            if wait > 0:
                self._halt.wait(wait)
            elif wait < -1.0:          # ficou muito para trás: realinha
                t0 = time.perf_counter()
                n = 0

    def stop(self) -> None:
        self._halt.set()

    def active(self) -> bool:
        return self.is_alive()


class Entrada:
    """O Original chegando: fica aberto desde que o programa abre até fechar, com ou sem tradução.

    Um ponto só recebe o som e entrega para quem estiver inscrito: o motor (depois do INICIAR), a saída do Original e o
    "ouvir no PC". INICIAR e PARAR não reabrem nada, então o que está sendo roteado não pisca. Também mede o pico e há
    quanto tempo só chega silêncio absoluto (sinal de que nada está tocando naquele cabo)."""

    TENTA_S = 5.0                          # a entrada caiu ou não abriu: tenta de novo a cada 5 s

    def __init__(self):
        self._ouvintes: dict[str, Callable] = {}      # trocado inteiro a cada mudança: a placa de som lê sem trava
        self._in: Optional[InputStream] = None
        self._key: Optional[tuple] = None
        self.dev: Optional[Dev] = None
        self._pico = 0.0
        self._som_t = 0.0                  # última vez que chegou alguma coisa diferente de zero
        self._tentou_t = 0.0
        self.erro = ""

    # ---- quem recebe
    def inscreve(self, nome: str, f: Callable[[np.ndarray, np.ndarray], None]) -> None:
        self._ouvintes = {**self._ouvintes, nome: f}

    def tira(self, nome: str) -> None:
        self._ouvintes = {k: v for k, v in self._ouvintes.items() if k != nome}

    def recebe(self, mono: np.ndarray, lr: Optional[np.ndarray] = None) -> None:
        """Chega um bloco (da placa de som ou do arquivo de teste)."""
        if not len(mono):
            return
        p = float(np.max(np.abs(mono)))
        self._pico = max(p, self._pico * 0.8)
        if p > 1e-5:
            self._som_t = time.monotonic()
        if lr is None:
            lr = np.stack([mono, mono], axis=1)
        for nome, f in self._ouvintes.items():
            try:
                f(mono, lr)
            except Exception:  # noqa: BLE001  (um ouvinte com defeito não pode calar os outros)
                log.exception("erro ao entregar o Original para %s", nome)

    # ---- o dispositivo
    def ajusta(self, device: str, ch: str, precisa: bool = False) -> None:
        """Deixa aberta a entrada pedida ('' = nenhuma). Barato quando nada mudou: pode ser chamado sempre.
        precisa=True: alguém depende do som agora (INICIAR, saída do Original, fone), então vale abrir até um ASIO."""
        key = (device, ch) if device else None
        agora = time.monotonic()
        if key == self._key:
            if self.ativo() and not precisa and self.dev is not None and self.dev.api == "ASIO":
                st, self._in = self._in, None                      # PARAR solta a placa ASIO para os outros programas
                st.stop()
                return
            if key is None or self.ativo():
                return
            guardada = self._in is None and not self.erro          # ASIO que não abriu porque ninguém precisava
            if (guardada and not precisa) or (not guardada and agora - self._tentou_t < self.TENTA_S):
                return
        self.fecha()
        if key is None:
            return
        self._key, self._tentou_t = key, agora
        self.dev = find(device, "input")
        if self.dev is None:
            self.erro = "Entrada não encontrada"
            return
        if self.dev.api == "ASIO" and not precisa:      # o ASIO costuma ser de um programa só: não segura a placa à toa
            return
        try:
            self._in = InputStream(self.dev, ch, self.recebe)
            self._in.start()
            self._som_t = agora
        except Exception as e:  # noqa: BLE001
            log.warning("não consegui abrir a entrada %s: %s", device, e)
            self._in = None
            self.erro = f"Não abriu: {e}"

    def fecha(self) -> None:
        st, self._in = self._in, None
        self._key = self.dev = None
        self.erro = ""
        self._pico = 0.0
        if st is not None:
            st.stop()

    def ativo(self) -> bool:
        return self._in is not None and self._in.active()

    def nivel(self) -> float:
        p = self._pico
        self._pico *= 0.6                   # a tela lê 20 vezes por segundo: o medidor cai suave
        return p

    def silencio_s(self) -> float:
        """Há quantos segundos a entrada está aberta e só chega silêncio absoluto."""
        return time.monotonic() - self._som_t if self.ativo() else 0.0


def mesmo_cabo(entrada: Optional[Dev], saida: Optional[Dev]) -> bool:
    """As duas pontas são do mesmo cabo virtual? Tocar nele o que se escuta dele faz o som voltar em círculo."""
    if entrada is None or saida is None:
        return False
    if entrada.is_vac and entrada.name == saida.name:           # VAC: as duas pontas têm o mesmo nome
        return True
    a, b = (d.name[d.name.rfind("("):] for d in (entrada, saida))       # VB-CABLE: "CABLE Output (VB-Audio ...)"
    return a == b and a.startswith("(VB-Audio")


CIRCULO = "É o mesmo cabo da entrada do Original: o som voltaria em círculo. Escolha outro."


def saida_padrao() -> Optional[Dev]:
    """A saída de som padrão do Windows."""
    try:
        s = sd()
        apis = s.query_hostapis()
        api = next((a for a in apis if a["name"] == "Windows WASAPI"), None) if sys.platform == "win32" else None
        i = api["default_output_device"] if api else s.default.device[1]
        return next((d for d in list_devices("output") if d.index == i), None)
    except Exception:  # noqa: BLE001
        log.exception("não achei a saída padrão")
        return None


def _tabela_sinc(pontos: int = 32, fases: int = 256) -> np.ndarray:
    """Filtro que calcula o som entre duas amostras (interpolação de banda limitada, plana até 20 kHz)."""
    t = np.arange(pontos) - (pontos // 2 - 1)
    h = np.array([np.sinc(t - f / fases) * np.interp(np.abs(t - f / fases) / (pontos / 2), np.linspace(0, 1, 512),
                                                     np.kaiser(1023, 7.0)[511:]) for f in range(fases + 1)])
    return (h / h.sum(axis=1, keepdims=True)).astype(np.float32)


class Ponte:
    """Leva som de um relógio para outro: a placa que grava e a que toca nunca andam exatamente juntas.

    Quem grava chama escreve(); quem toca chama le(n). A leitura anda milésimos mais rápido ou mais devagar para manter
    o atraso combinado: sem buraco, sem estalo e sem mudança de tom que se ouça (no máximo 0,3%). Se faltar som no meio
    (computador engasgou), cala por um instante e volta com um pouco mais de folga."""

    PONTOS, FASES = 32, 256
    _H: Optional[np.ndarray] = None

    def __init__(self, atraso_s: float = 0.06, memoria_s: float = 3.0):
        if Ponte._H is None:
            Ponte._H = _tabela_sinc(self.PONTOS, self.FASES)
        self.alvo = float(atraso_s * SR)
        self.n = int(memoria_s * SR)
        self._buf = np.zeros((self.n, 2), dtype=np.float32)
        self._w = 0                        # posição absoluta da próxima amostra a gravar
        self._ini = 0                      # o que veio antes daqui já não vale (início, ou depois de uma falta de som)
        self._p: Optional[float] = None    # posição de leitura (com fração); None = esperando encher
        self._media = 0.0                  # atraso médio, sem o sobe e desce dos blocos
        self._lock = threading.Lock()
        self._calada = 0                   # há quantas amostras está muda desde que faltou som (0 = não faltou)
        self.faltas = 0                    # engasgos curtos; a fonte parar de vez não conta
        self.saltos = 0

    def zera(self) -> None:
        with self._lock:
            self._w = self._ini = self._calada = 0
            self._p = None

    def escreve(self, x: np.ndarray) -> None:
        x = np.asarray(x, dtype=np.float32)
        if x.ndim == 1:
            x = np.stack([x, x], axis=1)
        k = len(x)
        if not k or k > self.n:
            return
        with self._lock:
            i = self._w % self.n
            m = min(k, self.n - i)
            self._buf[i:i + m] = x[:m]
            self._buf[:k - m] = x[m:]
            self._w += k

    def atraso_s(self) -> float:
        return self._media / SR if self._p is not None else 0.0

    def _le(self, p: float, r: float, n: int) -> np.ndarray:
        """n amostras a partir da posição p, andando r por amostra."""
        q = p + r * np.arange(n, dtype=np.float64)
        i = np.floor(q).astype(np.int64)
        f = (q - i) * self.FASES
        j = f.astype(np.int64)
        d = (f - j).astype(np.float32)[:, None]
        h = self._H[j] * (1.0 - d) + self._H[j + 1] * d
        idx = (i[:, None] + np.arange(self.PONTOS) - (self.PONTOS // 2 - 1)) % self.n
        return np.einsum("nt,ntc->nc", h, self._buf[idx])

    def le(self, n: int) -> np.ndarray:
        with self._lock:
            meio = self.PONTOS // 2 + 1
            if self._p is None:
                if self._w - self._ini < self.alvo + 2 * meio:  # ainda enchendo
                    self._calada += n if self._calada else 0
                    return np.zeros((n, 2), dtype=np.float32)
                if 0 < self._calada < self.alvo + 0.3 * SR:     # o som voltou logo: foi engasgo, pede mais folga
                    self.faltas += 1
                    self.alvo = min(self.alvo + 0.02 * SR, 0.25 * SR)
                self._calada = 0
                self._p = max(float(self._w) - self.alvo, float(self._ini + meio))      # nunca antes do ponto da falta
                self._media = self._w - self._p
                y = self._le(self._p, 1.0, n)
                self._p += n
                m = min(n, 480)
                y[:m] *= np.linspace(0.0, 1.0, m, dtype=np.float32)[:, None]
                return y
            atraso = self._w - self._p
            self._media += (atraso - self._media) * min(1.0, n / (2.0 * SR))
            r = 1.0 + float(np.clip((self._media - self.alvo) / (8.0 * SR), -0.003, 0.003))
            if self._w - (self._p + r * n) < meio:             # faltou som: sai em 5 ms e recomeça com mais folga
                k = max(0, min(n, int(self._w - self._p) - meio))
                y = np.zeros((n, 2), dtype=np.float32)
                if k > 0:
                    y[:k] = self._le(self._p, 1.0, k)
                    m = min(k, 240)
                    y[k - m:k] *= np.linspace(1.0, 0.0, m, dtype=np.float32)[:, None]
                self._p, self._ini = None, self._w             # recomeça só com o que ainda vai chegar: nada se repete
                self._calada = n
                return y
            y = self._le(self._p, r, n)
            self._p += r * n
            if atraso > self.alvo + 0.25 * SR:                 # ficou para trás de uma vez: volta ao ponto, cruzando
                novo = float(self._w) - self.alvo - n
                c = np.linspace(0.0, 1.0, n, dtype=np.float32)[:, None]
                y = y * (1.0 - c) + self._le(novo, 1.0, n) * c
                self._p, self._media = novo + n, self.alvo
                self.saltos += 1
            return y


class Ramal:
    """Uma derivação do som para uma saída: a saída do Original (vai para o ar) ou o fone do PC (só quem opera ouve)."""

    TENTA_S = 5.0

    def __init__(self, atraso_s: float = 0.06):
        self.ponte = Ponte(atraso_s)
        self.ganho = 1.0
        self.mudo = False
        self._g = 0.0
        self.nivel = 0.0
        self.erro = ""
        self.dev: Optional[Dev] = None
        self._out: Optional[OutputStream] = None
        self._key: Optional[tuple] = None
        self._recusa = ""
        self._tentou_t = 0.0

    def entra(self, mono: np.ndarray, lr: Optional[np.ndarray] = None) -> None:
        if self._out is not None:
            self.ponte.escreve(mono if lr is None else lr)

    def _render(self, n: int) -> np.ndarray:
        x = self.ponte.le(n)
        alvo = 0.0 if self.mudo else self.ganho
        if self._g != alvo or alvo != 1.0:                     # volume e mudo andam em 10 ms, sem estalo
            x = x * np.linspace(self._g, alvo, n, dtype=np.float32)[:, None]
            self._g = alvo
        if alvo > 1.0:                                         # em volume normal o som passa intocado
            x = soft_limit(x)
        self.nivel = max(float(np.max(np.abs(x))), self.nivel * 0.8)
        return x

    def ajusta(self, dev: Optional[Dev], ch: str, entrada: Optional[Dev] = None, pedido: str = "", recusa: str = "") -> None:
        """Deixa a saída pedida aberta (dev=None: nenhuma). pedido: o nome escolhido, para dizer que ele sumiu.
        recusa: motivo para não abrir esta saída agora (vazio = pode)."""
        key = (dev.label, dev.index, ch) if dev is not None else (pedido, -1, ch) if pedido else None
        agora = time.monotonic()
        recusa = CIRCULO if mesmo_cabo(entrada, dev) else recusa
        if key == self._key and recusa == self._recusa:
            if key is None or recusa or self.ativo() or agora - self._tentou_t < self.TENTA_S:
                return
        self.fecha()
        self._key, self._tentou_t, self._recusa = key, agora, recusa
        if key is None:
            return
        if dev is None:
            self.erro = "Saída não encontrada"
            return
        if recusa:
            self.erro = recusa
            return
        try:
            self.ponte.zera()
            out = OutputStream(dev, ch, self._render, lados=2, folga_s=LATENCIA_RAMAL)
            out.start()
            self.dev, self._out = dev, out
        except Exception as e:  # noqa: BLE001
            log.warning("não consegui abrir a saída %s: %s", dev.label, e)
            self.erro = f"Não abriu: {e}"

    def fecha(self) -> None:
        st, self._out = self._out, None
        self._key = self.dev = None
        self.erro = ""
        self.nivel = 0.0
        self._g = 0.0
        if st is not None:
            st.stop()

    def ativo(self) -> bool:
        return self._out is not None and self._out.active()


class Amostra:
    """Toca um som curto uma vez, numa saída só dela (a amostra de uma voz, no fone de quem opera)."""

    def __init__(self, dev: Dev, x48: np.ndarray, ganho: float = 1.0):
        self.x = soft_limit(np.asarray(x48, dtype=np.float32) * ganho)
        self.pos = 0
        self._out = OutputStream(dev, "LR", self._render, lados=2, folga_s=LATENCIA_RAMAL)
        self._out.start()

    def _render(self, n: int) -> np.ndarray:
        y = np.zeros((n, 2), dtype=np.float32)
        b = self.x[self.pos:self.pos + n]
        y[:len(b)] = b[:, None]
        self.pos += n
        return y

    def acabou(self) -> bool:
        return self.pos > len(self.x) + SR // 2 or not self._out.active()      # meio segundo a mais: esvazia a folga

    def stop(self) -> None:
        self._out.stop()


TESTE_MAX_S = 20 * 60                       # teste com arquivo: usa no máximo os primeiros 20 minutos


def load_audio_file(path: str, max_s: float = TESTE_MAX_S) -> np.ndarray:
    """Lê áudio (WAV, MP3, FLAC, OGG...) ou o áudio de um vídeo (MP4, MOV, MKV, AVI...). Devolve mono 48 kHz."""
    nome = os.path.basename(path)
    if not os.path.isfile(path):
        raise RuntimeError(f"O arquivo de teste não está mais lá: {nome}")
    try:
        import soundfile as sf
        with sf.SoundFile(path) as f:
            sr = int(f.samplerate)
            x = f.read(int(max_s * sr), dtype="float32", always_2d=True)
        return resample(np.ascontiguousarray(x.mean(axis=1)), sr, SR)
    except Exception as e:  # noqa: BLE001
        log.info("%s não é um áudio simples (%s); tentando como vídeo", nome, e)
    try:
        import av
        with av.open(path) as c:
            if not c.streams.audio:
                raise RuntimeError(f"O arquivo {nome} não tem áudio.")
            # dois lados e média, igual ao WAV: pedindo mono direto, a conversão soma com 3 dB a mais
            rs = None
            partes: list[np.ndarray] = []
            n = 0
            for quadro in c.decode(c.streams.audio[0]):
                if rs is None:
                    lados = "mono" if quadro.layout.nb_channels == 1 else "stereo"
                    rs = av.AudioResampler(format="fltp", layout=lados, rate=SR)
                for r in rs.resample(quadro):
                    partes.append(r.to_ndarray().astype(np.float32).mean(axis=0))
                    n += len(partes[-1])
                if n >= max_s * SR:
                    break
            else:
                for r in rs.resample(None) if rs is not None else ():
                    partes.append(r.to_ndarray().astype(np.float32).mean(axis=0))
        if not partes:
            raise RuntimeError(f"O arquivo {nome} não tem áudio.")
        return np.concatenate(partes)[: int(max_s * SR)]
    except RuntimeError:
        raise
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"Não consegui ler o arquivo {nome}. Use WAV, MP3 ou MP4. ({e})") from e


class FileSource(threading.Thread):
    """Modo teste: toca um arquivo como se fosse a entrada do Original, no ritmo do relógio.

    Avisa (on_done) 4 s depois do fim e segue mandando silêncio até alguém parar: assim a última tradução termina de
    tocar mesmo num computador lento."""

    def __init__(self, x48: np.ndarray, on_block: Callable[[np.ndarray], None], loop: bool = False,
                 on_done: Optional[Callable[[], None]] = None):
        super().__init__(daemon=True, name="arquivo-teste")
        self.x = x48
        self.on_block = on_block
        self.loop = loop
        self.on_done = on_done
        self._halt = threading.Event()
        self.pos = 0

    def run(self) -> None:
        t0 = time.perf_counter()
        sent = 0
        blk = 960
        total = len(self.x) + int(4 * SR)
        avisou = False
        while not self._halt.is_set():
            if self.pos >= total:
                if self.loop:
                    self.pos = 0
                elif not avisou:
                    avisou = True
                    if self.on_done:
                        self.on_done()
            b = self.x[self.pos:self.pos + blk]
            if len(b) < blk:
                b = np.concatenate([b, np.zeros(blk - len(b), np.float32)])
            self.on_block(b)
            self.pos += blk
            sent += blk
            wait = t0 + sent / SR - time.perf_counter()
            if wait > 0:
                self._halt.wait(wait)

    def stop(self) -> None:
        self._halt.set()

    def active(self) -> bool:
        return self.is_alive()
