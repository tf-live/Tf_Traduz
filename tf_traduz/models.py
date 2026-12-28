"""Arquivos que o programa baixa no primeiro uso (modelos e o motor de tradução) e como instalá-los.

Tudo vem de fontes públicas (GitHub e Hugging Face) e é conferido por SHA-256 quando o valor é
conhecido. Depois de baixado, o programa funciona sem internet.
"""
from __future__ import annotations

import hashlib
import logging
import platform
import shutil
import ssl
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .langs import LANGS
from .mt import MODEL_FILE, has_nvidia

log = logging.getLogger("tf_traduz.models")

LLAMA_BUILD = "b12939"
_GH_SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
_GH_LLAMA = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_BUILD}"
_UA = {"User-Agent": "TF-Traduz/0.1"}


@dataclass
class Asset:
    id: str
    nome: str                          # descrição para a tela
    urls: list[tuple[str, Optional[str]]]   # (endereço, sha256 ou None)
    size: int                          # tamanho aproximado, para a barra de progresso
    kind: str                          # file | tar.bz2 | tar.gz | zip
    dest: str                          # pasta (ou arquivo) de destino, relativa à pasta de modelos
    check: str                         # caminho que precisa existir depois de instalado
    extra: dict = field(default_factory=dict)


def _a(id, nome, url, sha, size, kind, dest, check) -> Asset:
    return Asset(id, nome, [(url, sha)], size, kind, dest, check)


ASSETS: dict[str, Asset] = {a.id: a for a in [
    _a("vad", "Detector de fala", f"{_GH_SHERPA}/asr-models/silero_vad_v5.onnx",
       "6b99cbfd39246b6706f98ec13c7c50c6b299181f2474fa05cbc8046acc274396", 2313101,
       "file", "silero_vad_v5.onnx", "silero_vad_v5.onnx"),
    _a("stt", "Reconhecimento de fala no processador (Whisper turbo)", f"{_GH_SHERPA}/asr-models/sherpa-onnx-whisper-turbo.tar.bz2",
       "b11acbbcd660b44a8e0df33724feb5aaa709cf65668f2823d59f656312544f22", 563790207,
       "tar.bz2", ".", "sherpa-onnx-whisper-turbo/turbo-encoder.int8.onnx"),
    _a("tagger", "Detector de voz masculina/feminina",
       f"{_GH_SHERPA}/audio-tagging-models/sherpa-onnx-ced-tiny-audio-tagging-2024-04-19.tar.bz2",
       "84baf315b57d61aa69480c4fee878dab54cbc7be3e877db334e65d8b087e23c3", 28531989,
       "tar.bz2", ".", "sherpa-onnx-ced-tiny-audio-tagging-2024-04-19/model.int8.onnx"),
    _a("quem", "Reconhecimento de quem fala (assinatura da voz)",
       f"{_GH_SHERPA}/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
       "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b", 28281165,
       "file", "voz/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
       "voz/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"),
    _a("ouvido", "Reconhecimento de fala na placa de vídeo (Whisper turbo)",
       "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin",
       "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2", 574041195,
       "file", "ouvido/ggml-large-v3-turbo-q5_0.bin", "ouvido/ggml-large-v3-turbo-q5_0.bin"),
    _a("voz", "Vozes (Supertonic 3, 31 idiomas)",
       f"{_GH_SHERPA}/tts-models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2",
       "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427", 128774318,
       "tar.bz2", ".", "sherpa-onnx-supertonic-3-tts-int8-2026-05-11/voice.bin"),
    _a("voz_zh", "Vozes do mandarim (Kokoro)", f"{_GH_SHERPA}/tts-models/kokoro-multi-lang-v1_0.tar.bz2",
       "554078e536e7f426be00f3bda601307dbc26b3baa3607af962abe61fe167c25c", 349894751,
       "tar.bz2", ".", "kokoro-multi-lang-v1_0/model.onnx"),
    Asset("mt", "Tradutor (TranslateGemma 4B)", [
        ("https://huggingface.co/Menterium/translategemma-4b-it-GGUF/resolve/main/translategemma-4b-it-Q4_K_M.gguf",
         "e7d9523174272fca61264b339f06d10c6115426267bb0f752b0124084e487b8e"),
        ("https://huggingface.co/mradermacher/translategemma-4b-it-GGUF/resolve/main/translategemma-4b-it.Q4_K_M.gguf",
         None),
    ], 2_490_000_000, "file", f"tradutor/{MODEL_FILE}", f"tradutor/{MODEL_FILE}"),
    _a("llama-win-cuda", "Motor de tradução (placa NVIDIA)", f"{_GH_LLAMA}/llama-{LLAMA_BUILD}-bin-win-cuda-12.4-x64.zip",
       "811c10c86ebef91d22bc03cf74c031f6f34f7fdfd1861002525cce0d5e05417b", 375371797,
       "zip", "llama/win-cuda", "llama/win-cuda/llama-server.exe"),
    _a("cudart", "Bibliotecas NVIDIA do motor de tradução", f"{_GH_LLAMA}/cudart-llama-bin-win-cuda-12.4-x64.zip",
       "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6", 391443627,
       "zip", "llama/win-cuda", "llama/win-cuda/cudart64_12.dll"),
    _a("llama-win-vulkan", "Motor de tradução (placa de vídeo, Vulkan)",
       f"{_GH_LLAMA}/llama-{LLAMA_BUILD}-bin-win-vulkan-x64.zip",
       "c12b1deb323c3ec7158d6c16184fcd701b7da2ec5ad1c7d929c50931d3c14edf", 38115951,
       "zip", "llama/win-vulkan", "llama/win-vulkan/llama-server.exe"),
    _a("llama-win-cpu", "Motor de tradução (processador)", f"{_GH_LLAMA}/llama-{LLAMA_BUILD}-bin-win-cpu-x64.zip",
       "68a6b1fa1c3ed2ee6e0944fb2b377b6f751c6f6942d45d12ba186773332978be", 25586205,
       "zip", "llama/win-cpu", "llama/win-cpu/llama-server.exe"),
    _a("llama-linux-x64", "Motor de tradução (Linux)", f"{_GH_LLAMA}/llama-{LLAMA_BUILD}-bin-ubuntu-x64.tar.gz",
       "eebe8be35ecdb31d4c34ee1c80bcc3e8b197c5373874a37818e170d60679cdd6", 23748482,
       "tar.gz", "llama/linux-x64", f"llama/linux-x64/llama-{LLAMA_BUILD}/llama-server"),
    _a("llama-linux-arm64", "Motor de tradução (Linux ARM)", f"{_GH_LLAMA}/llama-{LLAMA_BUILD}-bin-ubuntu-arm64.tar.gz",
       "5053685e9da677cd272417ce2cc219dbf6667b004b71263a22d54c206bc2a1c8", 19284412,
       "tar.gz", "llama/linux-arm64", f"llama/linux-arm64/llama-{LLAMA_BUILD}/llama-server"),
]}


def translator_chain(pref: str = "auto") -> list[tuple[str, str]]:
    """Ordem de tentativa do motor de tradução nesta máquina: (variante, dispositivo).

    dispositivo "auto" = usa a placa de vídeo; "cpu" = só o processador.
    pref: auto | cpu | vulkan.
    """
    if sys.platform == "win32":
        if pref == "cpu":
            return [("win-cpu", "cpu")]
        if pref == "vulkan":
            return [("win-vulkan", "auto"), ("win-cpu", "cpu")]
        chain = [("win-cuda", "auto")] if has_nvidia() else []
        return chain + [("win-vulkan", "auto"), ("win-cpu", "cpu")]
    v = "linux-arm64" if platform.machine().lower() in ("aarch64", "arm64") else "linux-x64"
    return [(v, "cpu")]


def llama_dir(models_dir: Path, variant: str) -> Path:
    return Path(models_dir) / "llama" / variant


def needed(langs: list[str], mt_pref: str = "auto") -> list[Asset]:
    """Lista do que este uso precisa (depende dos idiomas dos canais e da placa de vídeo)."""
    ids = ["vad", "stt", "tagger", "quem", "voz"]
    if any(dev == "auto" for _v, dev in translator_chain(mt_pref)):
        ids.append("ouvido")                       # com placa de vídeo, é ela que ouve; o do processador fica de reserva
    if any(LANGS[c].tts == "kokoro" for c in langs if c in LANGS):
        ids.append("voz_zh")
    for variant, _dev in translator_chain(mt_pref):
        ids.append(f"llama-{variant}")
        if variant == "win-cuda":
            ids.append("cudart")
    ids.append("mt")
    return [ASSETS[i] for i in ids]


def tudo_para_windows() -> list[Asset]:
    """O que vai dentro do instalador completo: serve para qualquer idioma e qualquer placa de vídeo."""
    return [ASSETS[i] for i in ("vad", "stt", "ouvido", "tagger", "quem", "voz", "voz_zh", "llama-win-cuda", "cudart",
                                "llama-win-vulkan", "llama-win-cpu", "mt")]


def _marker(models_dir: Path, a: Asset) -> Path:
    return Path(models_dir) / f".ok-{a.id}"


def installed(a: Asset, models_dir: Path) -> bool:
    return _marker(models_dir, a).exists() and (Path(models_dir) / a.check).exists()


def missing(assets: list[Asset], models_dir: Path) -> list[Asset]:
    return [a for a in assets if not installed(a, models_dir)]


class Cancelled(Exception):
    pass


# Um download por vez: se a pessoa cancela e clica de novo, o segundo espera o primeiro soltar o arquivo.
_VEZ = threading.Lock()


def _contexto_ssl() -> ssl.SSLContext:
    """Certificados do Windows mais os que viajam com o programa: num Windows recém-instalado a lista do sistema
    pode estar incompleta, e aí o download falharia por "certificado"."""
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except Exception:  # noqa: BLE001
        log.debug("sem os certificados extras", exc_info=True)
    return ctx


def espaco_preciso(assets: list[Asset]) -> int:
    """Espaço em disco para baixar e descompactar (os pacotes crescem até umas 2 vezes; medido)."""
    pacotes = [a.size for a in assets if a.kind != "file"]
    return int(sum(a.size for a in assets if a.kind == "file") + 2.0 * sum(pacotes) + max(pacotes, default=0))


def confere_espaco(assets: list[Asset], models_dir: Path) -> None:
    try:
        livre = shutil.disk_usage(models_dir).free
    except OSError:
        return
    preciso = espaco_preciso(assets)
    if livre < preciso:
        raise RuntimeError(f"Falta espaço em disco: são precisos cerca de {preciso / 1e9:.1f} GB livres".replace(".", ",")
                           + f" e há {livre / 1e9:.1f} GB".replace(".", ",") + f" em {Path(models_dir).anchor or models_dir}")


def _sha256(path: Path, cancel: Optional[threading.Event] = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _download(url: str, part: Path, size_hint: int, progress: Callable[[int, int], None],
              cancel: Optional[threading.Event]) -> None:
    """Baixa com retomada: se a queda for no meio, continua de onde parou."""
    tries = 0
    while True:
        have = part.stat().st_size if part.exists() else 0
        req = urllib.request.Request(url, headers=dict(_UA, **({"Range": f"bytes={have}-"} if have else {})))
        try:
            with urllib.request.urlopen(req, timeout=60, context=_contexto_ssl()) as r:
                if have and r.status != 206:      # servidor ignorou a retomada: recomeça
                    have = 0
                    part.unlink(missing_ok=True)
                total = have + int(r.headers.get("Content-Length") or 0) or size_hint
                with open(part, "ab" if have else "wb") as f:
                    done = have
                    last = 0.0
                    while True:
                        if cancel is not None and cancel.is_set():
                            raise Cancelled()
                        b = r.read(1 << 18)
                        if cancel is not None and cancel.is_set():
                            raise Cancelled()
                        if not b:
                            break
                        f.write(b)
                        done += len(b)
                        now = time.time()
                        if now - last > 0.2:
                            progress(done, total)
                            last = now
                    progress(done, total)
            return
        except Cancelled:
            raise
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:            # já estava completo
                return
            tries += 1
            if tries >= 4 or e.code in (401, 403, 404):
                raise
        except Exception:  # noqa: BLE001
            tries += 1
            if tries >= 4:
                raise
        time.sleep(1.5 * tries)


def _extract(archive: Path, kind: str, dest: Path, cancel: Optional[threading.Event]) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    if kind == "zip":
        with zipfile.ZipFile(archive) as z:
            for m in z.infolist():
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                target = (dest / m.filename).resolve()
                if dest.resolve() not in target.parents and target != dest.resolve():
                    raise RuntimeError(f"arquivo suspeito no pacote: {m.filename}")
                z.extract(m, dest)
    else:
        mode = "r:bz2" if kind == "tar.bz2" else "r:gz"
        with tarfile.open(archive, mode) as t:
            try:
                t.extractall(dest, filter="data")
            except TypeError:                     # Python antigo, sem o filtro de segurança
                for m in t.getmembers():
                    target = (dest / m.name).resolve()
                    if dest.resolve() not in target.parents:
                        raise RuntimeError(f"arquivo suspeito no pacote: {m.name}")
                t.extractall(dest)


def install(a: Asset, models_dir: Path, progress: Optional[Callable[[str, int, int], None]] = None,
            cancel: Optional[threading.Event] = None) -> None:
    """Baixa, confere e instala um item. progress(etapa, feito, total)."""
    models_dir = Path(models_dir)
    say = progress or (lambda etapa, done, total: None)
    if installed(a, models_dir):
        return
    tmp = models_dir / "_baixando"
    tmp.mkdir(parents=True, exist_ok=True)
    erro: Optional[Exception] = None
    for url, sha in a.urls:
        nome = url.rsplit("/", 1)[-1]
        part = tmp / (f"{a.id}-" + nome + ".part")
        try:
            _download(url, part, a.size, lambda d, t: say("baixando", d, t), cancel)
            if sha:
                say("conferindo", 0, 1)
                got = _sha256(part, cancel)
                if got != sha:
                    part.unlink(missing_ok=True)
                    raise RuntimeError(f"{a.nome}: arquivo corrompido no download (confira a internet e tente de novo)")
            if a.kind == "file":
                dest = models_dir / a.dest
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(part), str(dest))
            else:
                say("descompactando", 0, 1)
                _extract(part, a.kind, models_dir / a.dest, cancel)
                part.unlink(missing_ok=True)
            if not (models_dir / a.check).exists():
                raise RuntimeError(f"{a.nome}: instalação incompleta (faltou {a.check})")
            _marker(models_dir, a).write_text(url, encoding="utf-8")
            say("pronto", 1, 1)
            return
        except Cancelled:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("falha ao instalar %s de %s: %s", a.id, url, e)
            erro = e
    raise RuntimeError(f"Não consegui baixar: {a.nome}. {erro}")


def install_all(assets: list[Asset], models_dir: Path,
                progress: Optional[Callable[[Asset, str, int, int, int, int], None]] = None,
                cancel: Optional[threading.Event] = None) -> None:
    """Instala a lista. progress(item, etapa, feito, total, feito_geral, total_geral)."""
    while not _VEZ.acquire(timeout=0.2):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
    try:
        todo = missing(assets, models_dir)
        Path(models_dir).mkdir(parents=True, exist_ok=True)
        confere_espaco(todo, models_dir)
        total_all = sum(a.size for a in todo)
        base = 0
        for a in todo:
            def cb(etapa, done, total, a=a, base=base):
                if progress:
                    feito = base + (min(done, a.size) if etapa == "baixando" else a.size)
                    try:
                        progress(a, etapa, done, total, feito, total_all)
                    except Exception:  # noqa: BLE001  (um defeito na tela não pode derrubar o download)
                        log.exception("erro ao mostrar o progresso")
            install(a, models_dir, cb, cancel)
            base += a.size
    finally:
        _VEZ.release()


def total_size(assets: list[Asset]) -> int:
    return sum(a.size for a in assets)
