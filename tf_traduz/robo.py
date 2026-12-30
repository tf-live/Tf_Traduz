"""Robô de teste: abre o programa de verdade e clica nos botões, como uma pessoa faria.

Nasceu do defeito da 0.1.4: tudo estava testado por programa, mas ninguém tinha clicado em "Baixar agora". Desde então
cada versão só é publicada depois que o robô instala, abre, inicia, mexe em tudo, para e fecha, sem nenhum aviso de erro.

    "TF Traduz.exe" --robo pasta-do-resultado
"""
from __future__ import annotations

import json
import logging
import platform
import sys
import time
import traceback
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from . import __version__
from .dsp import SR
from .langs import LANGS
from .ui.cards import EDITAR, REMOVER
from .ui.dialogs import OUVIR_VOZ

log = logging.getLogger("tf_traduz.robo")

# conversa de teste: (idioma, voz, fala)
CENA = [("en", 6, "Good morning everyone. Today we will talk about the results of the third quarter."),
        ("pt", 1, "Muito obrigada. Eu vou apresentar os planos para o próximo ano."),
        ("en", 6, "Thank you very much for the invitation.")]


class Falhou(Exception):
    pass


class _Ate:
    def __init__(self, cond, seg: float, msg: str):
        self.cond, self.seg, self.msg = cond, seg, msg


def _botao(w, texto: str) -> QPushButton:
    for b in w.findChildren(QPushButton):
        if b.text().replace("&", "").strip() == texto:
            return b
    raise Falhou(f"não achei o botão “{texto}”")


class Robo(QObject):
    def __init__(self, win, out: Path, app, completo: bool = False, cabo: str = ""):
        super().__init__()
        self.w, self.app, self.completo, self.cabo = win, app, completo, cabo
        win.pergunta_ao_fechar = False
        self.out = Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.linhas: list[str] = []
        self.falhas = 0
        self.erros: list[str] = []            # erros inesperados que o programa tentou mostrar
        self._gen = self._roteiro()
        self._espera: _Ate | None = None
        self._t0 = 0.0
        self._ocupado = False
        self._fim = False
        self._ini = time.monotonic()
        self.luzes: list[str] = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._passo)
        self.timer.start(50)

    # ------------------------------------------------------------------ utilidades do roteiro
    def diz(self, ok: bool, texto: str) -> None:
        self.falhas += 0 if ok else 1
        l = f"- {'✓' if ok else '✗'} [{time.monotonic() - self._ini:5.0f} s] {texto}"
        self.linhas.append(l)
        log.info("ROBÔ %s", l)

    def exige(self, ok, texto: str) -> None:
        self.diz(bool(ok), texto)
        if not ok:
            raise Falhou(texto)

    def foto(self, nome: str) -> None:
        for i, w in enumerate([self.w, QApplication.activeModalWidget()]):
            if w is not None and w.isVisible():
                w.grab().save(str(self.out / f"{nome}{'-janela' if i else ''}.png"))

    def clica(self, botao) -> None:
        if not botao.isEnabled():
            raise Falhou(f"o botão “{botao.text()}” está desligado")
        QTimer.singleShot(0, botao.click)     # fora do roteiro: o clique pode abrir uma janela que prende a tela

    def ate(self, cond, seg: float, msg: str) -> _Ate:
        return _Ate(cond, seg, msg)

    def janela(self, tipo, seg: float = 20.0) -> _Ate:
        def cond():
            m = QApplication.activeModalWidget()
            return m if isinstance(m, tipo) else None
        return _Ate(cond, seg, f"a janela {tipo.__name__} não abriu")

    # ------------------------------------------------------------------ motor
    def erro_inesperado(self, resumo: str, detalhe: str) -> None:
        self.erros.append(f"{resumo}\n{detalhe}")

    def _passo(self) -> None:
        if self._ocupado or self._fim:
            return
        self._ocupado = True
        try:
            lang = (self.w.session.snapshot() or {}).get("lang") if self.w.session.running else None
            if lang and (not self.luzes or self.luzes[-1] != lang):
                self.luzes.append(lang)
            if self.erros:
                raise Falhou("erro inesperado na tela: " + self.erros[0])
            m = QApplication.activeModalWidget()
            if isinstance(m, QMessageBox) and not getattr(self, "_caixa_esperada", False):
                self.foto("aviso-inesperado")
                raise Falhou(f"apareceu um aviso: {m.windowTitle()}: {m.text()}")
            valor = None
            if self._espera is not None:
                valor = self._espera.cond()
                if not valor:
                    if time.monotonic() - self._t0 > self._espera.seg:
                        raise Falhou(f"{self._espera.msg} (esperei {self._espera.seg:.0f} s)")
                    return
                self._espera = None
            pedido = self._gen.send(valor)
            if isinstance(pedido, _Ate):
                self._espera = pedido
            else:                              # número: só esperar esse tempo
                fim = time.monotonic() + float(pedido or 0)
                self._espera = _Ate(lambda: time.monotonic() >= fim, float(pedido or 0) + 60, "relógio")
            self._t0 = time.monotonic()
        except StopIteration:
            self._acaba()
        except Falhou as e:
            self.diz(False, str(e))
            self.foto("falha")
            self._acaba()
        except Exception:  # noqa: BLE001
            self.diz(False, "o roteiro do robô quebrou:\n" + traceback.format_exc())
            self._acaba()
        finally:
            self._ocupado = False

    def _acaba(self) -> None:
        self._fim = True
        self.timer.stop()
        ok = self.falhas == 0
        cab = [f"# TF Traduz {__version__} — robô clicando na tela", "",
               f"- sistema: {platform.platform()} · executável: {'sim' if getattr(sys, 'frozen', False) else 'não'}",
               f"- pasta dos modelos: {self.w.session.models_dir}", ""]
        (self.out / "relatorio-robo.md").write_text(
            "\n".join(cab + self.linhas + ["", f"**RESULTADO: {'PASSOU' if ok else 'FALHOU'}**"]), encoding="utf-8")
        (self.out / "robo.json").write_text(json.dumps({"ok": ok, "falhas": self.falhas}), encoding="utf-8")
        self.resultado = 0 if ok else 1
        for _ in range(5):                     # fecha o que tiver ficado aberto por cima e sai
            m = QApplication.activeModalWidget()
            if m is None:
                break
            m.close()
        QTimer.singleShot(300, lambda: (self.w.close(), self.app.exit(self.resultado)))

    # ------------------------------------------------------------------ roteiro
    def _roteiro(self):
        w, s = self.w, self.w.session
        yield 0.5
        self.foto("1-aberto")
        nomes = [c.title.text() for c in w.cards.values()]
        self.exige(nomes == ["Português", "Inglês"], f"abriu com os canais {', '.join(nomes)}")
        falta = s.missing_assets()
        if self.completo:
            self.exige(not falta, "o instalador trouxe tudo: nada para baixar" if not falta
                       else "o instalador não trouxe: " + ", ".join(a.nome for a in falta))
        if self.cabo:
            yield from self._escuta_sem_iniciar()

        # 1ª partida, com um arquivo curto. Clica logo, no meio do preparo que começou sozinho ao abrir
        curto = self.out / "silencio.wav"
        import soundfile as sf
        sf.write(str(curto), np.zeros(SR, np.float32), SR)
        self._usa_arquivo(curto)
        t0 = time.monotonic()
        self.clica(w.b_start)
        if falta:
            yield from self._download(len(falta))
        yield self.ate(lambda: w._busy or s.running, 30, "INICIAR não fez nada")
        yield from self._mexe_preparando()
        yield self.ate(lambda: s.running, 900, "não entrou no ar")
        self.diz(True, f"INICIAR: entrou no ar em {time.monotonic() - t0:.0f} s, contando o preparo "
                       f"(tradução: {getattr(s.translator, 'backend', '?')} {getattr(s.translator, 'gpu_name', '')})")
        # esta prova confere os botões e o caminho do som, não a velocidade: num computador lento, espera a tradução
        s.engine.cfg.timeout_s = s.engine.cfg.max_lag_s = 180.0
        yield 0.5
        self.exige(w.b_start.text().endswith("Parar"), "o botão virou PARAR")
        yield self.ate(lambda: not s.running, 40, "o arquivo curto não terminou")
        self.exige(w.b_start.text().endswith("Iniciar"), "terminou o arquivo e voltou para INICIAR")

        # conversa de verdade, num MP4, com os controles mexidos no ar
        video, dur, conversa = self._conversa()
        self._usa_arquivo(video)
        grav = None
        if self.cabo:                          # o ORIGINAL sai pelo cabo, escolhido na tela; a prova grava o cabo
            grav = yield from self._roteia_o_original()
        self.luzes.clear()
        t0 = time.monotonic()
        self.clica(w.b_start)
        yield self.ate(lambda: s.running, 120, "não entrou no ar com o vídeo MP4")
        self.diz(True, f"iniciou de novo em {time.monotonic() - t0:.1f} s, com um vídeo MP4 de {dur:.0f} s")
        pt, en = list(w.cards.values())[:2]
        yield 1.0
        self.clica(pt.bed_on)
        yield 0.3
        pt.bed.setValue(-10)
        self.clica(pt.mute)
        self.clica(en.force)
        yield 0.5
        ch_pt, ch_en = s.engine.channel(pt.cfg.id), s.engine.channel(en.cfg.id)
        self.exige(abs(ch_pt.bed_gain - 10 ** (-10 / 20)) < 1e-6 and ch_pt.mute and ch_en.force_original,
                   "BAFINHO, MUDO e FORÇAR ORIGINAL valeram no ar")
        self.clica(pt.mute)
        self.clica(en.force)
        yield 0.5
        self.exige(not ch_pt.mute and not ch_en.force_original, "MUDO e FORÇAR ORIGINAL desligaram")
        yield from self._lapis(pt)
        yield from self._ajustes()
        yield 3.0
        self.foto("2-no-ar")
        yield self.ate(lambda: not s.running, dur + 420, "a conversa não terminou")
        canais = {c.lang: s.engine.channel(c.id) for c in w.cfg.channels}
        pt_, en_ = canais["pt"], canais["en"]
        semtr = pt_.n_perdidas + en_.n_perdidas
        self.exige(min(pt_.n_pass, pt_.n_tts, en_.n_pass, en_.n_tts) >= 1 and semtr == 0,
                   f"cada canal tocou o original e a tradução na sua vez (Português: {pt_.n_pass} originais e {pt_.n_tts} "
                   f"traduções; Inglês: {en_.n_pass} e {en_.n_tts}; frases puladas: {semtr})")
        self.diz(True, "luzes de idioma falado: " + (" → ".join(LANGS[l].nome for l in self.luzes) or "nenhuma a tempo")
                 + f" · último texto: “{s.engine.last_text}”")
        if grav is not None:
            self._confere_a_rota(grav.stop(), conversa)
            w.original.out_dev.setCurrentIndex(0)
        st = s.engine.stats
        self.diz(True, f"tempos nesta máquina: ouvir {st['stt_ms'] / 1000:.1f} s · traduzir {st['mt_ms'] / 1000:.1f} s · "
                       f"falar {st['tts_ms'] / 1000:.1f} s")

        # no ar: adiciona o chinês pelo botão + e para no meio
        from .ui.dialogs import ChannelDialog
        self.clica(w.b_start)
        yield self.ate(lambda: s.running, 60, "não iniciou pela terceira vez")
        self.clica(w.add_card.findChild(QPushButton))
        d = yield self.janela(ChannelDialog)
        d.lang.setCurrentIndex(d.lang.findData("zh"))
        self.foto("adicionar-idioma")
        self.clica(_botao(d, "Salvar"))
        yield self.ate(lambda: len(w.cards) == 3, 10, "o idioma novo não apareceu")
        novo = list(w.cards.values())[2]
        self.diz(True, f"botão + adicionou {novo.title.text()} com o programa no ar")
        if not s.missing_assets():
            zh = s.engine.channel(novo.cfg.id)
            if self.cabo:                      # OUVIR no PC: o canal novo não tem saída nenhuma, só o "fone" (o cabo) ouve
                grav = yield from self._ouve_no_cabo(novo)
            yield self.ate(lambda: zh.n_tts >= 1, 120, "o chinês não falou nenhuma tradução")
            self.diz(True, f"o chinês já falou a tradução: “{zh.last_text}”")
            self.foto("3-chines")
            if self.cabo:
                yield 0.5
                ouvido = grav.stop()
        t0 = time.monotonic()
        self.clica(w.b_start)
        yield self.ate(lambda: not s.running, 10, "PARAR não parou")
        self.diz(True, f"PARAR no meio parou em {time.monotonic() - t0:.1f} s")
        if grav is not None and not s.missing_assets():
            yield self.ate(lambda: not s.engine._stt_thread.is_alive(), 40, "o reconhecimento não terminou")
            self._confere_o_fone(novo, ouvido)
            yield from self._amostra_no_fone(next(iter(w.cards.values())))
        self._caixa_esperada = True
        self.clica(_botao(novo, REMOVER))
        cx = yield self.janela(QMessageBox)
        QTimer.singleShot(0, cx.button(QMessageBox.Yes).click)
        yield self.ate(lambda: len(w.cards) == 2, 10, "não removeu o idioma")
        self._caixa_esperada = False
        self.diz(True, "✕ removeu o idioma")
        self.foto("4-fim")

    def _mexe_preparando(self):
        """Com PREPARANDO na tela, mexe nos controles: nada pode prender a tela esperando o preparo."""
        w = self.w
        if not w._busy:
            return
        pt = next(iter(w.cards.values()))
        t0 = time.monotonic()
        pt.vol.setValue(-6)
        pt.vol.setValue(0)
        yield 0.0
        yield from self._ajustes("Ajustes")
        dt = time.monotonic() - t0
        self.exige(dt < 8.0, f"com PREPARANDO na tela, volume e Ajustes responderam ({dt:.1f} s)")

    def _usa_arquivo(self, f: Path) -> None:
        self.w.cfg.input_file = str(f)
        self.w.original._sync_file()
        self.w._entrada_mudou()

    def _download(self, n: int):
        from .ui.dialogs import DownloadDialog
        w = self.w
        dl = yield self.janela(DownloadDialog)
        self.foto("download-1")
        self.clica(dl.go)
        yield self.ate(lambda: dl.bar.value() > 0 or not dl.isVisible(), 180, "o download não andou")
        if dl.isVisible():
            self.foto("download-2")
            self.clica(dl.cancel)
            yield self.ate(lambda: not dl.isVisible(), 3, "Cancelar não fechou a janela na hora")
            self.diz(True, "Cancelar fechou a janela na hora")
            yield 0.5
            self.clica(w.b_start)
            dl = yield self.janela(DownloadDialog)
            self.clica(dl.go)
        yield self.ate(lambda: not dl.isVisible(), 1800, "o download não terminou")
        self.exige(not w.session.missing_assets(), f"“Baixar agora” baixou e instalou {n} itens")

    def _escuta_sem_iniciar(self):
        """Escolhe o cabo na tela, toca nele por fora e confere que o medidor mexe sem INICIAR."""
        from .cabos import _Toca, cabo
        w = self.w
        c = cabo(self.cabo)
        i = w.original.dev.findData(c.grava.label)
        self.exige(i >= 0, f"a entrada “{c.grava.label}” está na lista")
        w.original.dev.setCurrentIndex(i)
        yield 0.5
        self.exige(w.session.entrada.ativo() and not w.session.running, "escolheu a entrada: já está escutando, sem INICIAR")
        yield 6.0
        self.diz(not w.original.sinal.isOn(), "sem nada tocando no cabo: “sem sinal”"
                 + (f" e o aviso “{w.original.aviso.text()}”" if w.original.aviso.isVisible() else
                    " (sem aviso: este cabo não fica em silêncio absoluto)"))
        self.foto("escuta-silencio")
        t = np.arange(4 * SR) / SR
        toca = _Toca(c.toca, (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32))
        toca.start()
        try:
            pt = next(iter(w.cards.values()))
            yield self.ate(lambda: w.original.sinal.isOn() and pt.feed.isOn(), 4,
                           "o som tocado no cabo não apareceu no medidor")
            self.diz(True, "o som chegou: “com sinal” no ORIGINAL e “Recebendo o Original” nos idiomas, sem INICIAR")
            yield 0.4
            self.foto("escuta-com-sinal")
            self.exige(not w.original.aviso.isVisible(), "o aviso de silêncio sumiu")
        finally:
            toca.stop()
        self.clica(next(b for b in w.findChildren(QPushButton) if "Dispositivos" in b.text()))
        yield 1.0
        self.exige(w.session.entrada.ativo() and w.original.dev.currentData() == c.grava.label,
                   f"⟳ Dispositivos procurou de novo ({len(w._in_devs)} entradas, {len(w._out_devs)} saídas) e voltou a escutar")
        from .audio_io import mesmo_cabo
        if mesmo_cabo(c.grava, c.toca):
            o = w.original
            o.out_dev.setCurrentIndex(o.out_dev.findData(c.toca.label))
            yield self.ate(lambda: "mesmo cabo" in o.err_saida.text(), 3, "deixou o Original sair pelo próprio cabo da entrada")
            self.diz(not w.session.rota.ativo(), "sair pelo mesmo cabo da entrada: não deixa e explica")
            o.out_dev.setCurrentIndex(0)

    def _roteia_o_original(self):
        """Escolhe o cabo na saída do ORIGINAL e começa a gravar o que chega do outro lado."""
        from .cabos import GravaFora, cabo
        c = cabo(self.cabo)
        o = self.w.original
        o.out_dev.setCurrentIndex(o.out_dev.findData(c.toca.label))
        yield self.ate(lambda: self.w.session.rota.ativo(), 5, "a saída do Original não abriu")
        g = GravaFora(self.cabo, self.out / "cabo.npy")
        yield self.ate(g.pronto, 30, "o gravador da prova não começou")
        return g

    def _confere_a_rota(self, y: np.ndarray, x: np.ndarray) -> None:
        """O que chegou pelo cabo é a conversa inteira? Acha o atraso e compara amostra por amostra."""
        import soundfile as sf
        sf.write(str(self.out / "original-pela-saida.mp3"), y, SR, format="MP3")
        n = 1 << int(np.ceil(np.log2(len(x) + len(y))))
        i = int(np.argmax(np.fft.irfft(np.fft.rfft(y, n) * np.conj(np.fft.rfft(x, n)), n)[: len(y)]))
        # em janelas de 0,2 s, cada uma com o seu ajuste: a ponte entre os relógios anda milésimos mais rápido ou devagar
        jan, folga, m = SR // 5, int(0.15 * SR), 1 << 15
        notas = []
        for a in range(0, len(x) - jan, jan):
            t = x[a:a + jan]
            if np.sqrt(np.mean(t * t)) < 0.01:
                continue                       # pausa entre as falas
            z = y[max(0, i + a - folga):max(0, i + a - folga) + jan + 2 * folga]
            z = np.concatenate([z, np.zeros(max(0, jan + 2 * folga - len(z)), np.float32)])
            j = int(np.argmax(np.fft.irfft(np.fft.rfft(z, m) * np.conj(np.fft.rfft(t, m)), m)[: 2 * folga]))
            w = z[j:j + jan]
            notas.append(float(np.dot(w, t) / (np.linalg.norm(w) * np.linalg.norm(t) + 1e-9)))
        ruins = sum(1 for v in notas if v < 0.9)
        ponte, vigia = self.w.session.rota.ponte, getattr(self.w.session, "vigia", None)
        faltas = (f"{ponte.faltas}, saltos: {ponte.saltos}; o programa parou {len(vigia.travas)} vezes por mais de 0,1 s, a "
                  f"pior de {vigia.pior_ms():.0f} ms" if vigia is not None else ponte.faltas)
        ok = bool(notas) and np.median(notas) > 0.95 and ruins <= 0.15 * len(notas)
        # no Linux, que só serve de teste, o som não tem prioridade: com o processador no limite, o número é só informação
        self.exige(ok if sys.platform == "win32" else bool(notas) and np.median(notas) > 0.8,
                   f"a saída do ORIGINAL levou a conversa pelo cabo (semelhança {np.median(notas):.3f} de 1; "
                   f"{len(notas) - ruins} de {len(notas)} trechos de 0,2 s intactos; faltas de som: {faltas})")

    def _ouve_no_cabo(self, card):
        from .cabos import GravaFora, cabo
        c = cabo(self.cabo)
        w = self.w
        w.fone_dev.setCurrentIndex(w.fone_dev.findData(c.toca.label))
        card.b_ouvir.click()
        g = GravaFora(self.cabo, self.out / "cabo.npy")
        yield self.ate(g.pronto, 30, "o gravador da prova não começou")
        return g

    def _confere_o_fone(self, card, y: np.ndarray) -> None:
        import soundfile as sf

        from .dsp import SR_ANA, resample
        sf.write(str(self.out / "ouvir-no-pc.mp3"), y, SR, format="MP3")
        s = self.w.session
        som = np.flatnonzero(np.abs(y) > 0.01)
        self.exige(len(som) > SR // 4, "OUVIR no PC: chegou som ao fone")
        o = s.engine.stt.transcribe(resample(y[som[0]:som[-1]], SR, SR_ANA), ["zh", "pt", "en"])
        lang, texto = o.lang, o.texto
        falso = getattr(s.translator, "backend", "") == "teste"      # o tradutor de mentira devolve o texto em inglês
        self.exige((falso or lang == card.cfg.lang) and s.ouvindo == card.cfg.id and card.b_ouvir.isChecked(),
                   f"OUVIR no PC: o fone recebeu só o canal escolhido ({LANGS[lang].nome}: “{texto}”)")
        card.b_ouvir.click()
        self.exige(s.ouvindo == "" and not s.fone.ativo(), "clicar de novo em OUVIR solta o fone")

    def _amostra_no_fone(self, card):
        """▶ Ouvir, na janela do idioma: a voz toca só no fone do PC (que nesta prova é o cabo)."""
        import soundfile as sf

        from .cabos import GravaFora
        from .ui.dialogs import ChannelDialog
        g = GravaFora(self.cabo, self.out / "cabo.npy")
        yield self.ate(g.pronto, 30, "o gravador da prova não começou")
        self.clica(_botao(card, EDITAR))
        d = yield self.janela(ChannelDialog)
        self.clica(_botao(d, OUVIR_VOZ))
        yield self.ate(lambda: "Tocando" in d.aviso.text() or "não" in d.aviso.text().lower(), 60, "a amostra não ficou pronta")
        self.exige("só no PC" in d.aviso.text(), f"▶ Ouvir uma voz no lápis: “{d.aviso.text()}”")
        yield self.ate(lambda: self.w.session._amostra is None, 30, "a amostra não terminou")
        self.clica(_botao(d, "Cancelar"))
        yield self.ate(lambda: not d.isVisible(), 10, "a janela do lápis não fechou")
        y = g.stop()
        sf.write(str(self.out / "amostra-no-pc.mp3"), y, SR, format="MP3")
        som = np.flatnonzero(np.abs(y) > 0.01)
        self.exige(len(som) and (som[-1] - som[0]) > SR, f"a amostra chegou ao fone ({(som[-1] - som[0]) / SR if len(som) else 0:.1f} s de voz)")

    def _lapis(self, card):
        from .ui.dialogs import ChannelDialog
        self.clica(_botao(card, EDITAR))
        d = yield self.janela(ChannelDialog)
        i = (d.vm.currentIndex() + 1) % d.vm.count()
        d.vm.setCurrentIndex(i)
        voz = d.vm.currentData()
        self.clica(_botao(d, "Salvar"))
        yield self.ate(lambda: not d.isVisible(), 10, "a janela do lápis não fechou")
        cid = card.cfg.id
        c = next(c for c in self.w.cfg.channels if c.id == cid)
        self.exige(c.voice_m == voz and c.bed_on, "o lápis trocou a voz no ar e manteve o resto")

    def _ajustes(self, dizer: str = ""):
        from .ui.dialogs import SettingsDialog
        self.clica(self.w.b_cfg)
        d = yield self.janela(SettingsDialog)
        if not dizer:
            self.foto("ajustes")
        self.clica(_botao(d, "Salvar"))
        yield self.ate(lambda: not d.isVisible(), 10, "Ajustes não fechou")
        if not dizer:
            self.diz(True, "Ajustes abriu e salvou no ar")

    def _conversa(self) -> tuple[Path, float, np.ndarray]:
        """Gera a conversa com as vozes do programa e grava num MP4 (como uma gravação do vMix)."""
        import av

        from .dsp import finish_tts
        partes = [np.zeros(SR, np.float32)]
        for lang, sid, texto in CENA:
            x, sr = self.w.session.engine.tts.synth(texto, lang, sid)
            partes += [finish_tts(x, sr, 0.1), np.zeros(int(2.5 * SR), np.float32)]
        x = np.concatenate(partes)
        f = self.out / "conversa.mp4"
        with av.open(str(f), "w") as c:
            st = c.add_stream("aac", rate=SR, layout="mono")
            for i in range(0, len(x) - 1024, 1024):
                q = av.AudioFrame.from_ndarray(x[None, i:i + 1024], format="fltp", layout="mono")
                q.sample_rate, q.pts = SR, i
                for pkt in st.encode(q):
                    c.mux(pkt)
            for pkt in st.encode(None):
                c.mux(pkt)
        return f, len(x) / SR, x
