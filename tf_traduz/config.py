"""Configuração do programa, guardada em config.json na pasta de dados."""
from __future__ import annotations

import json
import logging
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from .engine import BAFINHO_DB, BAFINHO_FAIXA, ChannelCfg, EngineCfg
from .langs import LANGS
from .paths import config_path
from .segmenter import SegCfg

log = logging.getLogger("tf_traduz.config")


def novo_id() -> str:
    return uuid.uuid4().hex[:8]


@dataclass
class AppConfig:
    input_device: str = ""           # nome do dispositivo de entrada do Original
    input_ch: str = "1+2"            # canais usados da entrada: "1", "2", "1+2", "3"...
    input_file: str = ""             # modo teste: arquivo de áudio no lugar da entrada
    orig_device: str = ""            # saída do Original, para rotear ("" = nenhuma)
    orig_ch: str = "LR"
    orig_db: float = 0.0
    orig_mudo: bool = False
    fone_device: str = ""            # por onde se ouve no PC ("" = saída padrão do Windows)
    fone_db: float = 0.0
    channels: list[ChannelCfg] = field(default_factory=list)
    delay_s: float = 2.5
    pause_s: float = 0.40
    extra_langs: list[str] = field(default_factory=list)
    mt_pref: str = "auto"            # auto | cpu | vulkan
    match_level: bool = True
    asio: bool = False               # mostrar dispositivos ASIO (precisa reiniciar o programa)
    auto_iniciar: bool = False       # ligar a tradução sozinho ao abrir o programa
    window: dict = field(default_factory=dict)

    @staticmethod
    def padrao() -> "AppConfig":
        c = AppConfig()
        c.channels = [ChannelCfg(id=novo_id(), lang="pt"), ChannelCfg(id=novo_id(), lang="en")]
        return c

    def engine_cfg(self) -> EngineCfg:
        seg = SegCfg(min_silence=float(self.pause_s))
        return EngineCfg(delay_s=float(self.delay_s), extra_langs=list(self.extra_langs),
                         match_level=bool(self.match_level), seg=seg)

    def langs(self) -> list[str]:
        out = []
        for c in self.channels:
            if c.lang not in out:
                out.append(c.lang)
        return out


def load(path: Optional[Path] = None) -> AppConfig:
    p = path or config_path()
    if not p.exists():
        return AppConfig.padrao()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        chans = []
        for c in d.pop("channels", []):
            if c.get("lang") in LANGS:
                # até a 0.1.3 o fundo era um campo só: bed_db vazio queria dizer desligado
                c.setdefault("bed_on", c.get("bed_db") is not None)
                db = c.get("bed_db")
                c["bed_db"] = float(min(BAFINHO_FAIXA[1], max(BAFINHO_FAIXA[0], BAFINHO_DB if db is None else db)))
                known = {k: v for k, v in c.items() if k in ChannelCfg.__dataclass_fields__}
                chans.append(ChannelCfg(**known))
        known = {k: v for k, v in d.items() if k in AppConfig.__dataclass_fields__}
        cfg = AppConfig(**known)
        cfg.input_file = ""              # teste com arquivo vale só até fechar: num evento, INICIAR tem de usar o cabo
        cfg.channels = chans
        cfg.extra_langs = [c for c in cfg.extra_langs if c in LANGS]
        cfg.delay_s = float(min(8.0, max(1.5, cfg.delay_s)))
        cfg.pause_s = float(min(1.2, max(0.2, cfg.pause_s)))
        return cfg
    except Exception:  # noqa: BLE001
        log.exception("config.json ilegível; usando o padrão")
        try:
            p.rename(p.with_suffix(".json.ruim"))
        except Exception:  # noqa: BLE001
            pass
        return AppConfig.padrao()


def save(cfg: AppConfig, path: Optional[Path] = None) -> None:
    p = path or config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
