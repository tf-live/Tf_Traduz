import hashlib
import io
import sys
import tarfile
import threading
import zipfile
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

import pytest

from tf_traduz import config, models
from tf_traduz.engine import ChannelCfg
from tf_traduz.mt import LlamaTranslator, build_prompt, find_server


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture()
def http(tmp_path):
    root = tmp_path / "www"
    root.mkdir()
    srv = HTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(root)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield root, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_instala_tar_zip_e_arquivo_conferindo_o_sha(http, tmp_path):
    root, base = http
    with tarfile.open(root / "pacote.tar.bz2", "w:bz2") as t:
        data = b"modelo" * 1000
        info = tarfile.TarInfo("pasta/modelo.onnx")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    with zipfile.ZipFile(root / "motor.zip", "w") as z:
        z.writestr("llama-server.exe", b"exe")
    (root / "solto.bin").write_bytes(b"x" * 5000)
    md = tmp_path / "modelos"
    a1 = models.Asset("t", "Pacote", [(f"{base}/pacote.tar.bz2", _sha(root / "pacote.tar.bz2"))], 100, "tar.bz2", ".", "pasta/modelo.onnx")
    a2 = models.Asset("z", "Motor", [(f"{base}/motor.zip", _sha(root / "motor.zip"))], 100, "zip", "llama/x", "llama/x/llama-server.exe")
    a3 = models.Asset("f", "Solto", [(f"{base}/nao-existe.bin", None), (f"{base}/solto.bin", _sha(root / "solto.bin"))], 100, "file", "d/solto.bin", "d/solto.bin")
    etapas = []
    models.install_all([a1, a2, a3], md, lambda a, etapa, d, t, fg, tg: etapas.append((a.id, etapa)))
    assert (md / "pasta/modelo.onnx").read_bytes() == b"modelo" * 1000
    assert (md / "llama/x/llama-server.exe").exists()
    assert (md / "d/solto.bin").stat().st_size == 5000               # caiu para o segundo endereço
    assert not models.missing([a1, a2, a3], md)
    assert ("t", "descompactando") in etapas and ("f", "pronto") in etapas


def test_download_corrompido_da_erro_claro(http, tmp_path):
    root, base = http
    (root / "a.bin").write_bytes(b"abc")
    a = models.Asset("c", "Arquivo", [(f"{base}/a.bin", "0" * 64)], 3, "file", "a.bin", "a.bin")
    with pytest.raises(RuntimeError, match="Não consegui baixar"):
        models.install(a, tmp_path / "m")
    assert not models.installed(a, tmp_path / "m")


def test_download_retoma_de_onde_parou(http, tmp_path):
    root, base = http
    conteudo = bytes(range(256)) * 400
    (root / "g.bin").write_bytes(conteudo)
    md = tmp_path / "m"
    (md / "_baixando").mkdir(parents=True)
    (md / "_baixando" / "g-g.bin.part").write_bytes(conteudo[:30000])   # já tinha baixado um pedaço
    a = models.Asset("g", "Grande", [(f"{base}/g.bin", hashlib.sha256(conteudo).hexdigest())], len(conteudo), "file", "g.bin", "g.bin")
    models.install(a, md)
    assert (md / "g.bin").read_bytes() == conteudo


def test_manifesto_coerente():
    assert len({a.id for a in models.ASSETS.values()}) == len(models.ASSETS)
    for a in models.ASSETS.values():
        for url, sha in a.urls:
            assert url.startswith("https://") and (sha is None or len(sha) == 64)
    ids = [a.id for a in models.needed(["pt", "en"])]
    assert ids[:5] == ["vad", "stt", "tagger", "quem", "voz"] and ids[-1] == "mt" and "voz_zh" not in ids
    assert any(i.startswith("llama-") for i in ids)
    assert "voz_zh" in [a.id for a in models.needed(["pt", "zh"])]


def test_ordem_de_tentativa_do_tradutor_no_windows(monkeypatch):
    monkeypatch.setattr(models.sys, "platform", "win32")
    monkeypatch.setattr(models, "has_nvidia", lambda: True)
    assert models.translator_chain("auto") == [("win-cuda", "auto"), ("win-vulkan", "auto"), ("win-cpu", "cpu")]
    ids = [a.id for a in models.needed(["pt", "en"])]
    assert {"llama-win-cuda", "cudart", "llama-win-vulkan", "llama-win-cpu", "ouvido"} <= set(ids)
    monkeypatch.setattr(models, "has_nvidia", lambda: False)
    assert models.translator_chain("auto") == [("win-vulkan", "auto"), ("win-cpu", "cpu")]
    assert models.translator_chain("cpu") == [("win-cpu", "cpu")]
    assert "cudart" not in [a.id for a in models.needed(["pt"], "cpu")]


def test_pedido_de_traducao_no_formato_do_modelo():
    p = build_prompt("  Bom dia a todos. ", "pt", "en")
    assert p.startswith("<start_of_turn>user\nYou are a professional Portuguese (pt-BR) to English (en) translator. ")
    assert "Please translate the following Portuguese text into English:\n\n\nBom dia a todos.<end_of_turn>\n<start_of_turn>model\n" in p
    assert "Chinese (zh-Hans)" in build_prompt("x", "en", "zh")


def test_tradutor_sobe_traduz_e_limpa_a_resposta(tmp_path):
    script = Path(__file__).parent / "fake_llama_server.py"
    modelo = tmp_path / "m.gguf"
    modelo.write_bytes(b"gguf")
    tr = LlamaTranslator(script, modelo, tmp_path / "t.log", parallel=2, cmd_prefix=[sys.executable])
    tr.start(timeout=30)
    try:
        assert tr.alive() and tr.backend == "GPU" and tr.gpu_layers == 35
        assert tr.translate("Bom dia a todos.", "pt", "en") == "English: Bom dia a todos."
        assert tr.translate("igual", "pt", "pt") == "igual"
        assert tr.translate("   ", "pt", "en") == ""
    finally:
        tr.stop()
    assert not tr.alive()


def test_tradutor_nao_desperdica_memoria(tmp_path, monkeypatch):
    """O servidor guarda pedidos antigos (até 8 GB) se ninguém mandar parar; no processador, o modelo não pode ficar em dobro."""
    from tf_traduz import mt
    visto = []

    class Morto:
        returncode = 7

        def __init__(self, cmd, **kw):
            visto.append(cmd)

        def poll(self):
            return 7
    (tmp_path / "m.gguf").write_bytes(b"gguf")
    monkeypatch.setattr(mt.subprocess, "Popen", Morto)
    monkeypatch.setattr(mt, "_morre_com_o_pai", lambda p: None)
    for placa in ("auto", "cpu"):
        with pytest.raises(RuntimeError, match="fechou ao iniciar"):
            LlamaTranslator(tmp_path / "m.gguf", tmp_path / "m.gguf", None, parallel=2, device=placa).start(timeout=5)
    for cmd in visto:
        assert cmd[cmd.index("--cache-ram") + 1] == "0" and cmd[cmd.index("-c") + 1] == "2048"
    assert "--load-mode" not in visto[0] and visto[1][visto[1].index("--load-mode") + 1] == "none"


def test_vigia_le_a_memoria_do_computador():
    from tf_traduz.vigia import memoria_gb
    livre, total = memoria_gb()
    assert 0 < livre <= total < 5000


def test_configuracao_padrao_e_ida_e_volta(tmp_path):
    c = config.AppConfig.padrao()
    assert [ch.lang for ch in c.channels] == ["pt", "en"]            # abre com Português e Inglês
    c.channels.append(ChannelCfg(id="abc", lang="zh", device="Line 3 (Virtual Audio Cable)", voice_mode="F", volume_db=-3))
    c.input_device = "Line 1 (Virtual Audio Cable)"
    c.delay_s = 3.0
    p = tmp_path / "config.json"
    config.save(c, p)
    d = config.load(p)
    assert d.input_device == c.input_device and d.delay_s == 3.0
    assert [(ch.lang, ch.device, ch.voice_mode, ch.volume_db) for ch in d.channels][-1] == ("zh", "Line 3 (Virtual Audio Cable)", "F", -3)
    p.write_text("{isso não é json", encoding="utf-8")
    assert [ch.lang for ch in config.load(p).channels] == ["pt", "en"]   # arquivo ruim: volta ao padrão


def test_tradutor_tenta_placa_nvidia_depois_vulkan_depois_processador(tmp_path, monkeypatch):
    from pathlib import Path

    from tf_traduz import session as S
    from tf_traduz.config import AppConfig

    cena = {"falha_start": {"win-cuda"}, "falha_frase": set(), "placas": True}
    ligados, parados = [], []

    class Falso:
        def __init__(self, exe, model, logf, parallel=4, device="auto"):
            self.variant, self.device = Path(exe).parent.name, device
            self.backend, self.gpu_layers, self.gpu_name, self.ms_frase = "?", -1, "", 0.0

        def start(self, timeout=240.0):
            ligados.append(self.variant)
            if self.variant in cena["falha_start"]:
                raise RuntimeError("faltou uma biblioteca da placa de vídeo")

        def translate(self, texto, src, tgt, timeout=20.0, antes=("", "")):
            if self.variant in cena["falha_frase"]:
                raise TimeoutError("demorou demais")
            return "ok"

        def stop(self):
            parados.append(self.variant)

    monkeypatch.setattr(S.models, "translator_chain",
                        lambda pref: [("win-cuda", "auto"), ("win-vulkan", "auto"), ("win-cpu", "cpu")])
    monkeypatch.setattr(S, "find_server", lambda d: Path(d) / "llama-server.exe")
    monkeypatch.setattr(S, "list_gpu_devices",
                        lambda exe: ["X0: Placa Teste (8000 MiB, 7000 MiB free)"] if cena["placas"] else [])
    monkeypatch.setattr(S, "LlamaTranslator", Falso)
    monkeypatch.setattr(S, "logs_dir", lambda: tmp_path)

    s = S.Session(AppConfig.padrao(), tmp_path)
    tr = s._start_translator()                       # CUDA não sobe -> Vulkan serve
    assert ligados == ["win-cuda", "win-vulkan"] and parados == ["win-cuda"]
    assert (tr.variant, tr.backend, tr.gpu_name, s.mt_note) == ("win-vulkan", "GPU", "Placa Teste", "")

    ligados.clear(); parados.clear()
    cena["falha_frase"] = {"win-vulkan"}             # Vulkan sobe mas não traduz -> processador, com aviso
    tr = s._start_translator()
    assert ligados == ["win-cuda", "win-vulkan", "win-cpu"] and parados == ["win-cuda", "win-vulkan"]
    assert tr.variant == "win-cpu" and tr.backend == "CPU" and "processador" in s.mt_note

    ligados.clear()
    cena["placas"] = False                           # sem placa utilizável: nem tenta os motores de placa
    tr = s._start_translator()
    assert ligados == ["win-cpu"] and tr.backend == "CPU"

    cena["falha_start"] = {"win-cuda", "win-vulkan", "win-cpu"}   # nada serve: erro claro, com o motivo
    cena["placas"] = True
    try:
        s._start_translator()
        raise AssertionError("devia ter falhado")
    except RuntimeError as e:
        assert "Não consegui ligar o tradutor" in str(e) and "biblioteca" in str(e)
