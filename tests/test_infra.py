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
    assert ids[:4] == ["vad", "stt", "tagger", "voz"] and "mt" in ids and "voz_zh" not in ids
    assert "voz_zh" in [a.id for a in models.needed(["pt", "zh"])]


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
