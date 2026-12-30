"""A tela como a pessoa usa: escutar sem INICIAR, preparar em segundo plano, baixar, errar e fechar.

Todos nasceram de coisa que aconteceu com o usuário ou que poderia prender a tela no meio de um evento."""
import os
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from test_sessao import _sessao  # noqa: E402

from tf_traduz import audio_io, models  # noqa: E402
from tf_traduz.audio_io import Dev  # noqa: E402
from tf_traduz.engine import ChannelCfg  # noqa: E402
from tf_traduz.erros import Avisador  # noqa: E402
from tf_traduz.session import Session  # noqa: E402
from tf_traduz.ui import dialogs, main_window  # noqa: E402
from tf_traduz.ui.dialogs import Andamento, DownloadDialog, SettingsDialog  # noqa: E402

CABO = Dev(3, "____vCable A____ (Virtual Audio Cable)", "Windows WASAPI", 2, 0, 48000)


@pytest.fixture
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def sem_erros(monkeypatch):
    """Qualquer erro que escape de um clique ou de um sinal do Qt reprova o teste."""
    erros = []
    monkeypatch.setattr(sys, "excepthook", lambda tp, v, tb: erros.append((tp.__name__, str(v))))
    yield erros
    assert erros == []


def roda(app, seg, ate=lambda: False):
    t0 = time.time()
    while time.time() - t0 < seg:
        app.processEvents()
        if ate():
            return True
        time.sleep(0.01)
    return False


class EntradaFalsa:
    """Faz o papel do cabo virtual: entrega o som que o teste mandar."""
    abertas = []
    volume = 0.0
    defeito = ""

    def __init__(self, dev, ch, on_block):
        self.dev, self.ch, self.on_block, self.viva = dev, ch, on_block, False

    def start(self):
        if EntradaFalsa.defeito:
            raise RuntimeError(EntradaFalsa.defeito)
        self.viva = True
        EntradaFalsa.abertas.append(self)
        threading.Thread(target=self._toca, daemon=True).start()

    def _toca(self):
        t = np.arange(480) / 48000
        while self.viva:
            x = (EntradaFalsa.volume * np.sin(2 * np.pi * 500 * t)).astype(np.float32)
            self.on_block(x, np.stack([x, 0.5 * x], axis=1))
            time.sleep(0.01)

    def stop(self):
        self.viva = False
        if self in EntradaFalsa.abertas:
            EntradaFalsa.abertas.remove(self)

    def active(self):
        return self.viva


@pytest.fixture
def cabo(monkeypatch):
    EntradaFalsa.abertas, EntradaFalsa.volume, EntradaFalsa.defeito = [], 0.0, ""
    monkeypatch.setattr(audio_io, "InputStream", EntradaFalsa)
    monkeypatch.setattr(audio_io, "list_devices", lambda kind: [CABO] if kind == "input" else [])
    yield EntradaFalsa
    for e in list(EntradaFalsa.abertas):
        e.stop()


def _janela(tmp_path, monkeypatch, entrada=CABO.label, prepara=None):
    s, cfg, tr = _sessao(tmp_path, monkeypatch)
    cfg.input_file, cfg.input_device, cfg.input_ch = "", entrada, "1+2"
    monkeypatch.setattr(Session, "missing_assets", lambda self: [])
    if prepara is not None:
        monkeypatch.setattr(Session, "prepare", prepara)
    w = main_window.MainWindow(cfg, s)
    w.show()
    return w, s, cfg


# ------------------------------------------------------------------ "não precisa clicar em INICIAR"
def test_original_e_idiomas_recebem_o_som_sem_iniciar(app, cabo, tmp_path, monkeypatch, sem_erros):
    w, s, cfg = _janela(tmp_path, monkeypatch)
    pt = next(iter(w.cards.values()))
    assert len(cabo.abertas) == 1 and not s.running                   # abriu o programa: já está escutando
    roda(app, 0.5)
    assert not w.original.sinal.isOn() and not pt.feed.isOn()
    assert w.status.text().startswith("Escutando")
    cabo.volume = 0.3
    assert roda(app, 2, lambda: w.original.sinal.isOn() and all(c.feed.isOn() for c in w.cards.values()))
    assert w.original.sinal.label.text() == "com sinal" and w.original.meter._db > -15
    assert not s.running and w.b_start.text().endswith("Iniciar")
    cabo.volume = 0.0
    assert roda(app, 3, lambda: not w.original.sinal.isOn() and not pt.feed.isOn())
    # INICIAR: a escuta dá lugar à entrada de verdade (uma abertura só); PARAR devolve
    w.b_start.click()
    assert roda(app, 5, lambda: s.running)
    assert len(cabo.abertas) == 1 and s.entrada.ativo()
    w.b_start.click()
    assert not s.running and len(cabo.abertas) == 1 and s.entrada.ativo()
    w.close()
    assert cabo.abertas == []


def test_cabo_calado_diz_o_que_conferir_no_vmix(app, cabo, tmp_path, monkeypatch, sem_erros):
    w, s, cfg = _janela(tmp_path, monkeypatch)
    roda(app, 0.3)
    assert not w.original.aviso.isVisible()
    s.entrada._som_t -= 10                                            # como se 10 s de silêncio tivessem passado
    assert roda(app, 1, lambda: w.original.aviso.isVisible())
    assert "vMix" in w.original.aviso.text() and "Audio Outputs" in w.original.aviso.text()
    cabo.volume = 0.2
    assert roda(app, 2, lambda: not w.original.aviso.isVisible())
    # se quem cala tudo é o Windows (privacidade do microfone), o aviso é outro
    monkeypatch.setattr(audio_io, "microfone_bloqueado", lambda: True)
    cabo.volume = 0.0
    roda(app, 0.2)
    s.entrada._som_t -= 10
    assert roda(app, 1, lambda: w.original.aviso.isVisible()) and "Privacidade" in w.original.aviso.text()
    w.close()


def test_entrada_que_nao_abre_mostra_o_motivo_e_tenta_de_novo(app, cabo, tmp_path, monkeypatch, sem_erros):
    cabo.defeito = "dispositivo em uso"
    w, s, cfg = _janela(tmp_path, monkeypatch)
    assert roda(app, 1, lambda: "dispositivo em uso" in w.original.err.text())
    cabo.defeito = ""
    s.escuta()
    assert not s.entrada.ativo()                                      # não insiste a cada volta da tela
    s.entrada._tentou_t -= 6
    s.escuta()
    assert s.entrada.ativo()                                          # 5 s depois, tenta e consegue
    assert roda(app, 1, lambda: not w.original.err.text())
    w.close()


def test_trocar_a_entrada_ou_usar_arquivo_troca_a_escuta(app, cabo, tmp_path, monkeypatch, sem_erros):
    w, s, cfg = _janela(tmp_path, monkeypatch, entrada="")
    roda(app, 0.2)
    assert cabo.abertas == [] and w.status.text() == "Escolha a entrada"
    w.original.dev.setCurrentIndex(w.original.dev.findData(CABO.label))
    assert len(cabo.abertas) == 1                                     # escolheu: escuta na hora
    w.original.ch.setCurrentIndex(w.original.ch.findData("2"))
    assert len(cabo.abertas) == 1 and cabo.abertas[0].ch == "2"
    cfg.input_file = str(tmp_path / "teste.wav")
    w._entrada_mudou()
    assert cabo.abertas == []                                         # testando com arquivo: solta o cabo
    w.original._clear_file()
    assert len(cabo.abertas) == 1
    w.b_dev.click()                                                   # ⟳ Dispositivos fecha, relê e volta a escutar
    assert len(cabo.abertas) == 1
    w.close()


# ------------------------------------------------------------------ preparo em segundo plano
def _preparo_lento(liberar, vezes, original=Session.prepare, erro=None):
    def prepare(self, progress=None):
        vezes.append(time.time())
        if len(vezes) == 1:
            with self._lock:                                          # o preparo de verdade segura a sessão
                (progress or print)("Ligando o tradutor…")
                assert liberar.wait(20)
                if erro is not None:
                    raise erro
        original(self, progress)
    return prepare


def test_prepara_sozinho_ao_abrir_e_iniciar_no_meio_espera_e_entra_no_ar(app, cabo, tmp_path, monkeypatch, sem_erros):
    liberar, vezes = threading.Event(), []
    w, s, cfg = _janela(tmp_path, monkeypatch, prepara=_preparo_lento(liberar, vezes))
    assert roda(app, 3, lambda: vezes and "segundo plano" in w.sb_msg.text())
    assert w.b_start.isEnabled() and w.b_start.text().endswith("Iniciar")
    t0 = time.time()                                                  # com o preparo segurando a sessão, nada trava
    pt = next(iter(w.cards.values()))
    pt.vol.setValue(-9)
    pt.bed_on.click()
    monkeypatch.setattr(SettingsDialog, "exec", lambda self: (self._save(), QtWidgets.QDialog.Accepted)[1])
    w._settings()
    cfg.channels.append(ChannelCfg(id="novo", lang="es"))
    w._after_structure_change()
    assert time.time() - t0 < 1.0
    w.b_start.click()
    roda(app, 0.3)
    assert w.b_start.text() == "Preparando…" and not s.running
    liberar.set()
    assert roda(app, 5, lambda: s.running) and len(vezes) == 2
    ch = s.engine.channel(pt.cfg.id)
    assert abs(ch.gain - 10 ** (-9 / 20)) < 1e-6 and ch.bed_gain > 0  # o que foi mexido no meio vale na partida
    assert [c.lang for c in s.engine.channels] == ["pt", "en", "es"]
    w.close()


def test_preparo_que_falha_avisa_no_rodape_e_iniciar_tenta_de_novo(app, cabo, tmp_path, monkeypatch, sem_erros):
    liberar, vezes = threading.Event(), []
    liberar.set()
    w, s, cfg = _janela(tmp_path, monkeypatch, prepara=_preparo_lento(liberar, vezes, erro=OSError("porta ocupada")))
    assert roda(app, 3, lambda: "porta ocupada" in w.sb_msg.text())   # sem janela de erro: ninguém pediu nada ainda
    w.b_start.click()
    assert roda(app, 5, lambda: s.running)
    w.close()


def test_fechar_no_meio_do_preparo_nao_espera(app, cabo, tmp_path, monkeypatch, sem_erros):
    liberar, vezes = threading.Event(), []
    w, s, cfg = _janela(tmp_path, monkeypatch, prepara=_preparo_lento(liberar, vezes))
    assert roda(app, 3, lambda: vezes)
    t0 = time.time()
    w.close()
    assert time.time() - t0 < 1.0 and w.preparo_abandonado and not w.isVisible()
    liberar.set()


def test_trocar_o_motor_de_traducao_religa_o_tradutor(tmp_path, monkeypatch):
    s, cfg, tr = _sessao(tmp_path, monkeypatch)
    ligados = []

    class Tr:
        backend, gpu_name = "CPU", ""

        def alive(self):
            return True

        def stop(self):
            ligados.append("parou")

    monkeypatch.setattr(Session, "_start_translator", lambda self: (ligados.append(self.cfg.mt_pref), Tr())[1])
    s._own_translator, s.translator = True, None
    s.prepare()
    s.prepare()
    cfg.mt_pref = "cpu"
    s.prepare()
    assert ligados == ["auto", "parou", "cpu"]


# ------------------------------------------------------------------ arquivo de teste
def test_arquivo_de_teste_espera_a_ultima_traducao_tocar(tmp_path, monkeypatch):
    s, cfg, tr = _sessao(tmp_path, monkeypatch)
    certo = tr.translate
    monkeypatch.setattr(tr, "translate", lambda *a, **k: (time.sleep(6.5), certo(*a, **k))[1])      # computador lento
    s.prepare()
    s.start()
    t0 = time.time()
    while time.time() - t0 < 40 and not s.snapshot()["file_done"]:
        time.sleep(0.05)
    en = next(c for c in s.snapshot()["channels"] if c["lang"] == "en")
    s.shutdown()
    assert en["n_tts"] == 1 and 13 < time.time() - t0 < 35


@pytest.mark.parametrize("lados", ["stereo", "mono"])
def test_le_o_audio_de_um_video_mp4(tmp_path, lados):
    av = pytest.importorskip("av")
    sr = 44100
    x = (0.3 * np.sin(2 * np.pi * 440 * np.arange(3 * sr) / sr)).astype(np.float32)
    f = tmp_path / "gravação do vMix.mp4"
    with av.open(str(f), "w") as c:
        vid = c.add_stream("mpeg4", rate=25)
        vid.codec_context.width, vid.codec_context.height, vid.codec_context.pix_fmt = 64, 48, "yuv420p"
        st = c.add_stream("aac", rate=sr, layout=lados)
        for i in range(75):
            for p in vid.encode(av.VideoFrame.from_ndarray(np.zeros((48, 64, 3), np.uint8), format="rgb24")):
                c.mux(p)
        for i in range(0, len(x) - 1024, 1024):
            q = av.AudioFrame.from_ndarray(np.stack([x[i:i + 1024]] * (2 if lados == "stereo" else 1)), format="fltp",
                                           layout=lados)
            q.sample_rate, q.pts = sr, i
            for p in st.encode(q):
                c.mux(p)
        for s_ in (vid, st):
            for p in s_.encode(None):
                c.mux(p)
    y = audio_io.load_audio_file(str(f))
    assert abs(len(y) / 48000 - 3.0) < 0.1
    m = y[48000:96000]
    esp = np.abs(np.fft.rfft(m * np.hanning(len(m))))
    assert abs(np.argmax(esp) - 440) <= 1 and 0.25 < np.max(np.abs(m)) < 0.36
    assert len(audio_io.load_audio_file(str(f), max_s=1.0)) == 48000
    mudo = tmp_path / "x.mp4"
    mudo.write_bytes(b"isto nao e um video")
    with pytest.raises(RuntimeError, match="Não consegui ler"):
        audio_io.load_audio_file(str(mudo))
    with pytest.raises(RuntimeError, match="não está mais lá"):
        audio_io.load_audio_file(str(tmp_path / "sumiu.wav"))


# ------------------------------------------------------------------ "Baixar agora": o defeito da 0.1.4
class _Quieto(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture
def servidor(tmp_path):
    raiz = tmp_path / "www"
    raiz.mkdir()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), lambda *a: _Quieto(*a, directory=str(raiz)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield raiz, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _item(id, url, size, nome="Tradutor"):
    return models.Asset(id, nome, [(url, None)], size, "file", f"{id}.bin", f"{id}.bin")


def test_download_com_mais_de_2_gb_nao_da_erro_na_tela(app, servidor, tmp_path, monkeypatch, sem_erros):
    raiz, base = servidor
    monkeypatch.setattr(models, "confere_espaco", lambda *a: None)
    for i in range(4):
        (raiz / f"a{i}.bin").write_bytes(os.urandom(700_000))
    itens = [_item(f"a{i}", f"{base}/a{i}.bin", 1_500_000_000) for i in range(4)]       # 6 GB declarados
    d = DownloadDialog(None, itens, tmp_path / "modelos")
    d.show()
    d.go.click()
    assert roda(app, 20, lambda: not d.isVisible())
    assert d.result() == QtWidgets.QDialog.Accepted and d.bar.value() == 1000
    assert models.missing(itens, tmp_path / "modelos") == []


def test_cancelar_o_download_fecha_na_hora_e_continua_depois(app, tmp_path, monkeypatch, sem_erros):
    comecou, soltar = threading.Event(), threading.Event()

    def instala(assets, md, progress, cancel):
        comecou.set()
        progress(assets[0], "baixando", 3_000_000_000, 4_000_000_000, 3_000_000_000, 4_000_000_000)
        soltar.wait(10)                                               # rede parada: demora a perceber o cancelamento
        if cancel.is_set():
            raise models.Cancelled()

    monkeypatch.setattr(models, "install_all", instala)
    d = DownloadDialog(None, [_item("mt", "http://127.0.0.1:9/x", 4_000_000_000)], tmp_path)
    d.show()
    d.go.click()
    assert comecou.wait(5) and roda(app, 3, lambda: d.bar.value() == 750)
    t0 = time.time()
    d.cancel.click()
    assert not d.isVisible() and time.time() - t0 < 0.5
    soltar.set()
    roda(app, 0.3)                                                    # o aviso atrasado do download não reabre nada


def test_falha_no_download_explica_e_deixa_tentar_de_novo(app, tmp_path, monkeypatch, sem_erros):
    monkeypatch.setattr(models, "confere_espaco", lambda *a: None)
    monkeypatch.setattr(models.time, "sleep", lambda s: None)
    caixas = []
    monkeypatch.setattr(dialogs.QMessageBox, "warning", lambda *a: caixas.append(a[2]))
    d = DownloadDialog(None, [_item("x", "http://127.0.0.1:9/x.bin", 1000, "Detector de fala")], tmp_path / "m")
    d.show()
    d.go.click()
    assert roda(app, 20, lambda: caixas)
    assert "Detector de fala" in caixas[0] and "tentar de novo" in caixas[0]
    assert d.isVisible() and d.go.isEnabled() and d.go.text() == "Tentar de novo"
    d.close()


def test_andamento_diz_velocidade_e_tempo_que_falta():
    relogio = iter([0.0, 5.0, 10.0, 11.0])
    a = Andamento(relogio=lambda: next(relogio))
    assert a("Tradutor", "baixando", 0, 2_500_000_000, 0, 4_000_000_000) == ("Tradutor: baixando (0 MB de 2,5 GB)", "0 MB de 4,0 GB", 0)
    a("Tradutor", "baixando", 50_000_000, 2_500_000_000, 50_000_000, 4_000_000_000)
    item, tudo, mil = a("Tradutor", "baixando", 100_000_000, 2_500_000_000, 100_000_000, 4_000_000_000)
    assert item == "Tradutor: baixando (100 MB de 2,5 GB)" and tudo == "100 MB de 4,0 GB  ·  10,0 MB/s  ·  faltam uns 6 min"
    assert mil == 25
    assert a("Tradutor", "conferindo", 0, 1, 2_500_000_000, 4_000_000_000)[0] == "Tradutor: conferindo o arquivo"


def test_sem_espaco_em_disco_avisa_antes_de_baixar(tmp_path, monkeypatch):
    monkeypatch.setattr(models.shutil, "disk_usage", lambda p: type("U", (), {"free": 3_000_000_000})())
    with pytest.raises(RuntimeError, match=r"Falta espaço em disco: são precisos cerca de \d+,\d GB livres e há 3,0 GB"):
        models.install_all(models.tudo_para_windows(), tmp_path / "m")


# ------------------------------------------------------------------ erros inesperados
def _estoura(texto=""):
    try:
        raise OverflowError(texto)
    except OverflowError:
        return sys.exc_info()


def test_erro_repetido_abre_uma_janela_so_e_diz_o_que_houve():
    caixas = []
    av = Avisador(lambda resumo, detalhe: caixas.append((resumo, detalhe)))
    for _ in range(500):
        av(*_estoura())
    assert len(caixas) == 1
    assert caixas[0][0].startswith("OverflowError (test_tela.py, linha ") and "Traceback" in caixas[0][1]


def test_erro_novo_com_a_janela_aberta_nao_empilha():
    caixas = []

    def mostra(resumo, detalhe):
        caixas.append(resumo)
        try:
            raise ValueError("outro")
        except ValueError:
            av(*sys.exc_info())                                       # aconteceu enquanto a primeira estava aberta
    av = Avisador(mostra)
    av(*_estoura("primeiro"))
    assert len(caixas) == 1 and "primeiro" in caixas[0]


def test_arquivo_de_teste_nao_fica_para_a_proxima_vez(tmp_path):
    from tf_traduz import config
    c = config.AppConfig.padrao()
    c.input_file, c.input_device = "gravação.mp4", CABO.label
    config.save(c, tmp_path / "config.json")
    lido = config.load(tmp_path / "config.json")
    assert lido.input_file == "" and lido.input_device == CABO.label      # no evento, INICIAR usa o cabo


# ------------------------------------------------------------------ instalador completo
def test_modelos_do_instalador_valem_antes_da_pasta_do_usuario(tmp_path, monkeypatch):
    from tf_traduz import paths
    monkeypatch.setenv("TF_TRADUZ_HOME", str(tmp_path / "dados"))
    exe = tmp_path / "TF Traduz" / "TF Traduz.exe"
    (exe.parent / "modelos").mkdir(parents=True)
    exe.write_bytes(b"")
    assert paths.models_dir() == tmp_path / "dados" / "modelos"       # rodando pelo código
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert paths.models_dir() == tmp_path / "dados" / "modelos"       # instalado, mas sem os modelos ao lado
    (exe.parent / "modelos" / ".ok-vad").write_text("x")
    assert paths.models_dir() == exe.parent / "modelos"


def test_instalador_leva_tudo_que_qualquer_uso_no_windows_precisa(monkeypatch):
    from tf_traduz.langs import ORDEM
    monkeypatch.setattr(models.sys, "platform", "win32")
    pacote = {a.id for a in models.tudo_para_windows()}
    for nvidia in (True, False):
        monkeypatch.setattr(models, "has_nvidia", lambda n=nvidia: n)
        for pref in ("auto", "cpu", "vulkan"):
            assert {a.id for a in models.needed(list(ORDEM), pref)} <= pacote


def test_avisa_quando_a_memoria_do_computador_esta_no_fim(app, sem_erros, tmp_path, monkeypatch):
    """Com a memória cheia o Windows para tudo por instantes, inclusive o som. Quem opera precisa saber antes."""
    s, _, _ = _sessao(tmp_path, monkeypatch)
    livre = [6.0]
    monkeypatch.setattr(main_window, "memoria_gb", lambda: (livre[0], 16.0))
    w = main_window.MainWindow(s.cfg, s)
    try:
        w.show()
        assert roda(app, 1.5) is False and not w.sb_mem.isVisible()
        livre[0] = 0.4
        assert roda(app, 3, w.sb_mem.isVisible) and "0,4 GB" in w.sb_mem.text()
        livre[0] = 0.9                                                  # voltou um pouco: ainda não basta para apagar
        roda(app, 1.5)
        assert w.sb_mem.isVisible() and "0,9 GB" in w.sb_mem.text()
        livre[0] = 3.0
        assert roda(app, 3, lambda: not w.sb_mem.isVisible())
        livre[0] = 0.0                                                  # não deu para ler: não assusta ninguém
        monkeypatch.setattr(main_window, "memoria_gb", lambda: (0.0, 0.0))
        roda(app, 1.5)
        assert not w.sb_mem.isVisible()
    finally:
        w.close()
