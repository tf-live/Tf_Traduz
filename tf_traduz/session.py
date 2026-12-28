"""Sessão de trabalho: junta configuração, modelos, motor, tradutor e dispositivos de áudio."""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from . import audio_io, models, ouvido
from .config import AppConfig
from .dsp import from_db
from .engine import STT_DIR, Engine, auto_threads
from .langs import LANGS
from .mt import MODEL_FILE, LlamaTranslator, find_server, list_gpu_devices, placa_principal
from .paths import logs_dir
from .prioridade import trabalho_pesado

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
        self.entrada = audio_io.Entrada()            # o Original: aberto desde que o programa abre
        self.rota = audio_io.Ramal()                 # saída do Original (para rotear)
        self.fone = audio_io.Ramal()                 # ouvir um canal só no PC
        self.ouvindo = ""                            # "" | "original" | id do canal
        self._amostra: Optional[audio_io.Amostra] = None      # voz sendo experimentada na janela do idioma
        self._arquivo: Optional[tuple] = None        # (caminho, data, áudio) já lido, para não travar a tela
        self._tr_subindo = None                      # tradutor em teste, para poder desistir no meio
        self._tr_pref = cfg.mt_pref                  # com que ajuste o tradutor atual foi ligado
        self._desistiu = False
        self._file_t = 0.0
        self._file_feito = None

        self._religando = threading.Lock()           # um motor caiu e está sendo ligado de novo

    # ------------------------------------------------------------------ modelos
    def needed_assets(self) -> list[models.Asset]:
        lista = models.needed(self.cfg.langs(), self.cfg.mt_pref)
        if not self._own_translator:                 # o tradutor veio de fora (testes): não precisa do motor
            lista = [a for a in lista if a.id not in ("mt", "cudart") and not a.id.startswith("llama-")]
        return lista

    def missing_assets(self) -> list[models.Asset]:
        return models.missing(self.needed_assets(), self.models_dir)

    # ------------------------------------------------------------------ preparo (demorado: roda fora da tela)
    def prepare(self, progress: Optional[Callable[[str], None]] = None) -> None:
        say = progress or (lambda s: None)
        with self._lock:
            if self.cfg.input_file:
                say("Lendo o arquivo de teste…")
                self._le_arquivo()
            if self.translator is not None and self._own_translator and self._tr_pref != self.cfg.mt_pref:
                self.translator.stop()               # trocou o motor de tradução nos Ajustes
                self.translator = None
            if self.translator is None:
                say("Ligando o tradutor… (na primeira vez a placa de vídeo pode levar alguns minutos)")
                self._tr_pref = self.cfg.mt_pref
                self.translator = self._start_translator()
            elif hasattr(self.translator, "alive") and not self.translator.alive():
                say("Religando o tradutor…")
                self.translator.start()
            if self.engine is None:
                say("Ligando o reconhecimento de fala…")
                self.engine = Engine(self.cfg.engine_cfg(), self.models_dir, translator=self.translator, stt=self._liga_ouvido())
                self.engine.set_channels(self.cfg.channels)
                self.engine.load(say)
            else:
                self.engine.translator = self.translator
                self.engine.set_channels(self.cfg.channels)
                self.engine.load_voices()            # idioma adicionado com o programa parado
            say("Pronto")

    def _le_arquivo(self):
        f = self.cfg.input_file
        try:
            chave = (f, os.path.getmtime(f))
        except OSError:
            chave = (f, None)
        if self._arquivo is None or self._arquivo[0] != chave:
            self._arquivo = (chave, audio_io.load_audio_file(f))
        return self._arquivo[1]

    def desiste(self) -> None:
        """Fechar o programa no meio do preparo: derruba o tradutor que estiver subindo, sem esperar a vez."""
        self._desistiu = True
        for tr in (self._tr_subindo, self.translator if self._own_translator else None):
            if tr is not None:
                try:
                    tr.stop()
                except Exception:  # noqa: BLE001
                    log.debug("ao desistir do tradutor", exc_info=True)

    def _start_translator(self):
        """Liga o tradutor tentando, em ordem: placa NVIDIA (CUDA), placa de vídeo (Vulkan), processador.

        Cada tentativa só vale depois de traduzir duas frases de verdade: a primeira carrega e aquece,
        a segunda mede a velocidade. Se algo falhar, passa para a próxima sem incomodar ninguém."""
        model = self.models_dir / "tradutor" / MODEL_FILE
        logf = logs_dir() / "tradutor.log"
        falhas: list[tuple[str, str]] = []
        for variant, device in models.translator_chain(self.cfg.mt_pref):
            if self._desistiu:
                raise RuntimeError("cancelado")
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
            self._tr_subindo = tr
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

    def _liga_ouvido(self):
        """Liga o reconhecimento de fala na placa de vídeo, com o mesmo motor em que o tradutor subiu (NVIDIA ou Vulkan).
        Cada tentativa só vale depois de entender uma frase gravada. Sem placa que sirva, fica no processador."""
        exe, modelo = ouvido.acha_programa(), self.models_dir / ouvido.MODELO
        falhas: list[tuple[str, str]] = []
        if exe is None or not modelo.is_file():
            falhas.append(("placa", "o reconhecimento novo não está instalado"))
        else:
            for variant, device in models.translator_chain(self.cfg.mt_pref):
                srv = find_server(models.llama_dir(self.models_dir, variant))
                if device != "auto" or srv is None or self._desistiu:
                    continue
                o = ouvido.Ouvido(exe, modelo, srv.parent, placa=True, log_path=logs_dir() / "ouvido.log")
                try:
                    o.start(timeout=600.0 if variant == "win-cuda" else 180.0)
                    o.confere()
                    if o.ms_prova > 2500:
                        raise RuntimeError(f"lento demais ({o.ms_prova:.0f} ms por frase)")
                except Exception as e:  # noqa: BLE001
                    log.warning("reconhecimento em %s não serviu: %s", variant, e)
                    o.stop()
                    falhas.append((variant, str(e)))
                    continue
                log.info("reconhecimento: %s, %s, %.0f ms por frase", variant, o.nome, o.ms_prova)
                return o
        from .stt import Stt
        if (self.models_dir / STT_DIR).is_dir():
            log.info("reconhecimento no processador; tentativas anteriores: %s", falhas or "nenhuma placa")
            with trabalho_pesado("reconhecimento"):
                return Stt(self.models_dir / STT_DIR, num_threads=auto_threads())
        raise RuntimeError("Não consegui ligar o reconhecimento de fala: " + (falhas[-1][1] if falhas else "modelo não instalado"))

    def vigia_motores(self) -> None:
        """Tradutor ou reconhecimento caiu no meio do evento: liga de novo, em segundo plano. Até voltar, as frases são
        puladas; nenhum canal troca de lugar."""
        eng = self.engine
        if not self.running or eng is None:
            return
        caiu = [nome for nome, m in (("tradutor", self.translator if self._own_translator else None), ("reconhecimento", eng.stt))
                if m is not None and hasattr(m, "alive") and not m.alive()]
        if not caiu or not self._religando.acquire(blocking=False):
            return

        def religa():
            try:
                for nome in caiu:
                    log.warning("%s caiu: ligando de novo", nome)
                    eng._error(f"O {nome} parou. Ligando de novo…")
                    t0 = time.time()
                    if nome == "tradutor":
                        self.translator.start(timeout=300.0)
                    else:
                        eng.stt = self._liga_ouvido()
                    log.info("%s de volta em %.1f s", nome, time.time() - t0)
            except Exception as e:  # noqa: BLE001
                log.exception("não religou")
                eng._error(f"Não consegui ligar o {caiu[0]} de novo: {e}")
                time.sleep(5.0)                  # tenta outra vez, mas sem insistir sem parar
            finally:
                self._religando.release()
        threading.Thread(target=religa, name="religa", daemon=True).start()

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
            try:
                if self.cfg.input_file:
                    x = self._le_arquivo()
                    self.entrada.fecha()             # o arquivo entra no lugar do cabo
                    self.inp = audio_io.FileSource(x, self.entrada.recebe, on_done=self._file_done)
                else:
                    if not self.cfg.input_device:
                        raise RuntimeError("Escolha a entrada do Original")
                    # já estava aberta: INICIAR só liga o motor nela, sem interromper o que está sendo roteado
                    self.entrada.ajusta(self.cfg.input_device, self.cfg.input_ch, precisa=True)
                    if not self.entrada.ativo():
                        raise RuntimeError(f"{self.entrada.erro or 'A entrada não abriu'}: {self.cfg.input_device}")
                self._sync_outputs()
                self.entrada.inscreve("motor", self._para_o_motor)
                if self.inp is not None:
                    self.inp.start()
            except Exception as e:  # noqa: BLE001
                self.in_err = str(e)
                self.entrada.tira("motor")
                self._stop_outputs()
                eng.stop()
                raise
            self.running = True
            self._liga_fone()

    def _para_o_motor(self, mono, lr) -> None:
        self.engine.push(mono)

    def _file_done(self) -> None:
        self._file_t = time.monotonic()
        self.file_done = True

    def arquivo_acabou(self) -> bool:
        """O arquivo de teste terminou e a última tradução já tocou (ou nada anda há um minuto e meio)."""
        if not (self.running and self.file_done and self.cfg.input_file):
            return False
        eng = self.engine
        if eng is None or eng.ocioso():
            return True
        feito = [eng.stats["segs"]] + [ch.n_tts + ch.n_pass + ch.n_perdidas for ch in eng.channels]
        if feito != self._file_feito:                # computador lento: enquanto as frases andam, espera
            self._file_feito, self._file_t = feito, time.monotonic()
        return time.monotonic() - self._file_t > 90.0

    def stop(self) -> None:
        with self._lock:
            self.entrada.tira("motor")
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

    def solta_audio(self) -> None:
        """Fecha tudo o que esta sessão mantém aberto fora do INICIAR."""
        self.entrada.fecha()
        self.rota.fecha()
        self.fone.fecha()
        self._cala_amostra()

    def shutdown(self) -> None:
        self.solta_audio()
        self.stop()
        for m in (self.translator if self._own_translator else None, getattr(self.engine, "stt", None)):
            try:
                if m is not None:
                    m.stop()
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
                elif not self.cfg.input_file and audio_io.mesmo_cabo(self.entrada.dev, dev):
                    self.out_err[c.id] = audio_io.CIRCULO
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
        """Depois de editar canais (volume, saída, idioma, novo canal...). Chamado pela tela: não pode esperar.
        Durante o preparo (que pode levar minutos na primeira vez) não faz nada: a partida aplica tudo."""
        if not self._lock.acquire(blocking=self.running):
            return
        try:
            if self.engine is None:
                return
            self.engine.set_channels(self.cfg.channels)
            if self.running:
                self._sync_outputs()
            self._liga_fone()
        finally:
            self._lock.release()

    # ------------------------------------------------------------------ o que funciona com ou sem INICIAR
    def escuta(self) -> None:
        """Mantém abertas a entrada, a saída do Original e a do "ouvir no PC". A tela chama ao mudar algo e a cada
        segundo: o que caiu (cabo que sumiu, formato trocado no Windows) volta sozinho."""
        c = self.cfg
        if not (self.running and c.input_file):
            self.entrada.ajusta("" if c.input_file else c.input_device, c.input_ch,
                                precisa=self.running or bool(c.orig_device) or self.ouvindo == "original")
        dev_in = None if c.input_file else self.entrada.dev
        self.rota.ganho, self.rota.mudo = from_db(c.orig_db), c.orig_mudo
        if c.orig_device:
            self.entrada.inscreve("rota", self.rota.entra)
            self.rota.ajusta(audio_io.find(c.orig_device, "output"), c.orig_ch, dev_in, c.orig_device)
        else:
            self.entrada.tira("rota")
            self.rota.ajusta(None, "")
        self.fone.ganho = from_db(c.fone_db)
        if self.ouvindo:
            dev = self._dev_fone()
            self.fone.ajusta(dev, "LR", dev_in, c.fone_device or "saída padrão do Windows", self._fone_vazaria(dev))
        else:
            self.fone.ajusta(None, "")
        if self._amostra is not None and self._amostra.acabou():
            self._cala_amostra()
        self.vigia_motores()

    def _dev_fone(self):
        return audio_io.find(self.cfg.fone_device, "output") if self.cfg.fone_device else audio_io.saida_padrao()

    def _fone_vazaria(self, dev) -> str:
        """Ouvir no PC é só para quem opera: não pode sair por um cabo que leva som para o público."""
        if dev is None:
            return ""
        troque = "Escolha o seu fone ou caixa no alto da tela."
        for c in self.cfg.channels:
            if c.device == dev.label:
                return f"“{dev.name}” já leva o canal {LANGS[c.lang].nome}: o público ouviria junto. {troque}"
        if self.cfg.orig_device == dev.label:
            return f"“{dev.name}” já leva o Original: o público ouviria junto. {troque}"
        if not self.cfg.fone_device and dev.is_vac:
            return f"A saída padrão do Windows é um cabo virtual (“{dev.name}”). {troque}"
        return ""

    def _cala_amostra(self) -> None:
        a, self._amostra = self._amostra, None
        if a is not None:
            a.stop()

    def toca_amostra(self, x48) -> str:
        """Toca a amostra de uma voz só no PC, nunca na saída do canal: ela pode estar no ar. Devolve o motivo se não der.
        Chamar da tarefa da tela: no Windows, uma saída aberta por outra tarefa não toca."""
        self._cala_amostra()
        dev = self._dev_fone()
        if dev is None:
            return "Não achei o fone. Escolha em “Ouvir no PC em”, no alto da tela."
        motivo = self._fone_vazaria(dev)
        if not motivo and not self.cfg.input_file and audio_io.mesmo_cabo(self.entrada.dev, dev):
            motivo = audio_io.CIRCULO
        if motivo:
            return motivo
        try:
            self._amostra = audio_io.Amostra(dev, x48, from_db(self.cfg.fone_db))
        except Exception as e:  # noqa: BLE001
            log.warning("não consegui tocar a amostra em %s: %s", dev.label, e)
            return f"“{dev.name}” não abriu: {e}"
        return ""

    def ouve(self, fonte: str) -> None:
        """Escolhe o que se ouve só no PC: "original", o id de um canal ou "" para nada."""
        self.ouvindo = fonte
        self.fone.ponte.zera()
        self._liga_fone()
        self.escuta()

    def _liga_fone(self) -> None:
        """Liga o fone no canal escolhido (de novo a cada partida: trocar o idioma cria um canal novo no motor)."""
        if self.ouvindo == "original":
            self.entrada.inscreve("fone", self.fone.entra)
        else:
            self.entrada.tira("fone")
        for ch in self.engine.channels if self.engine is not None else ():
            ch.escuta = self.fone.entra if ch.cid == self.ouvindo else None

    # ------------------------------------------------------------------ tela
    def snapshot(self) -> dict:
        eng = self.engine
        snap = eng.snapshot() if eng is not None else {"running": False, "in_level": 0.0, "speaking": False,
                                                       "lang": None, "gender": None, "f0": 0.0, "text": "",
                                                       "text_lang": None, "channels": [], "stats": {}, "errors": [],
                                                       "candidates": []}
        snap["running"] = self.running
        snap["in_level"] = self.entrada.nivel()
        snap["in_err"] = self.entrada.erro or self.in_err
        snap["silencio_s"] = 0.0 if self.cfg.input_file else self.entrada.silencio_s()
        snap["rota_err"] = self.rota.erro
        snap["rota_nivel"] = self.rota.nivel if self.rota.ativo() else 0.0
        snap["ouvindo"] = self.ouvindo
        snap["fone_err"] = self.fone.erro
        snap["out_err"] = dict(self.out_err)
        snap["mt_backend"] = getattr(self.translator, "backend", "") if self.translator is not None else ""
        snap["mt_gpu"] = getattr(self.translator, "gpu_name", "") if self.translator is not None else ""
        snap["mt_note"] = self.mt_note
        stt = getattr(eng, "stt", None)
        snap["stt_onde"] = getattr(stt, "onde", "") if stt is not None else ""
        snap["stt_nome"] = getattr(stt, "nome", "") if stt is not None else ""
        snap["file_done"] = self.arquivo_acabou()
        if self.running:
            # dispositivo que some no meio do uso (cabo USB solto, cabo virtual removido)
            if not self.cfg.input_file and not self.entrada.ativo():
                snap["in_err"] = "A entrada parou. O dispositivo foi desconectado?"
            for cid, o in self.outs.items():
                if not o.active() and cid not in snap["out_err"]:
                    snap["out_err"][cid] = "A saída parou. O dispositivo foi desconectado?"
        return snap

