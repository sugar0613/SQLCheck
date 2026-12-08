# -*- coding: utf-8 -*-
"""配置读取：默认值 + config.ini 覆盖。密码只放本地 config.ini，不进版本库。"""

from __future__ import annotations

import configparser
from pathlib import Path

from .paths import CONFIG_EXAMPLE, CONFIG_INI

DEFAULT_CONFIG = {
    "host": "",
    "port": "",
    "user": "",
    "password": "",
    "database": "",
    "charset": "utf8mb4",
}

# 连库必须齐全的项（密码允许为空，个别内网库不设密码）
REQUIRED_KEYS = ("host", "port", "user", "database")


def missing_config_keys(cfg: dict) -> list:
    """返回还没填的必填项，给报错提示用。"""
    return [k for k in REQUIRED_KEYS if not str(cfg.get(k, "") or "").strip()]


def load_config(path: Path | str | None = None) -> dict:
    """
    读取数据库配置。
    优先 config.ini；不存在时返回空配置，由调用方提示"请先填写"。
    模板 config.example.ini 里不放任何真实地址/账号/库名。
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
        if str(cfg.get("port", "")).strip():
            try:
                cfg["port"] = int(cfg["port"])
            except ValueError as exc:
                raise ValueError(
                    f"config.ini 里的 port 必须是数字（例如 3306），当前是 {cfg['port']!r}"
                ) from exc
    else:
        print(f"[提示] 未找到 {target.name}，还没有填写数据库信息；"
              f"请复制 {CONFIG_EXAMPLE.name} 为 {CONFIG_INI.name} 后填写 host/port/user/database。")
    return cfg


def load_filter_config(path: Path | str | None = None) -> dict:
    """
    读取 config.ini 的 [filter] 段（表范围筛选，v3.3 新增）。

    这一段是可选的：没写就等于全库统计。字段都用逗号分隔，可写多行：
        [filter]
        include_prefixes = demo_
        exclude_prefixes = sys_, gen_
        include_tables   = order, 客户档案
        exclude_tables   =
    """
    target = Path(path) if path else CONFIG_INI
    empty = {"include_tables": [], "include_prefixes": [],
             "exclude_tables": [], "exclude_prefixes": []}
    if not target.exists():
        return empty

    parser = configparser.ConfigParser()
    parser.read(target, encoding="utf-8")
    if not parser.has_section("filter"):
        return empty

    for key in empty:
        if parser.has_option("filter", key):
            raw = parser.get("filter", key).replace("\n", ",")
            # 逐项去空白、丢空值；更细的分隔（空格/分号）由 selector.parse_names 统一处理
            empty[key] = [p.strip() for p in raw.split(",") if p.strip()]
    return empty

