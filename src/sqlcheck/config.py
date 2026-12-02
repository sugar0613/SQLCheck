# -*- coding: utf-8 -*-
"""配置读取：默认值 + config.ini 覆盖。密码只放本地 config.ini，不进版本库。"""

from __future__ import annotations

import configparser
from pathlib import Path

from .paths import CONFIG_EXAMPLE, CONFIG_INI

DEFAULT_CONFIG = {
    "host": "localhost",
    "port": 3306,
    "user": "root",
    "password": "",
    "database": "lcgsbackup",
    "charset": "utf8mb4",
}


def load_config(path: Path | str | None = None) -> dict:
    """
    读取数据库配置。
    优先 config.ini；不存在时退回默认值，并提示从 config.example.ini 复制。
    """
    cfg = dict(DEFAULT_CONFIG)
    target = Path(path) if path else CONFIG_INI

    if target.exists():
        parser = configparser.ConfigParser()
        parser.read(target, encoding="utf-8")
        if parser.has_section("mysql"):
            for key in cfg:
                if parser.has_option("mysql", key):
                    cfg[key] = parser.get("mysql", key)
        cfg["port"] = int(cfg["port"])
    else:
        print(f"[提示] 未找到 {target.name}，将使用默认配置；"
              f"建议复制 {CONFIG_EXAMPLE.name} 为 {CONFIG_INI.name} 后填写账号密码。")
    return cfg
