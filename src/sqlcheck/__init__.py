# -*- coding: utf-8 -*-
"""
sqlcheck —— 数据库数据量与附件统计工具
================================================================
对外只暴露少量常用对象，便于在别的脚本里复用：

    from sqlcheck import run, MySQLAdapter, Verifier

模块分工：
    paths      路径常量（改目录只改这一个文件）
    config     读取 config.ini
    selector   表范围筛选（单表 / 批量 / 前缀 / 排除）
    dbcore     连库、表清单、计数口径（classify / count_strict / count_deep）
    verifier   核验模块
    exporters  CSV / Excel 导出
    worklog    工作日志生成
    stats      主流程编排（run）
    cli        命令行入口
    mindmap    思维导图绘制
"""

__version__ = "3.4.1"

from .dbcore import (  # noqa: E402,F401
    BaseAdapter,
    MySQLAdapter,
    classify,
    classify_independent,
    count_files_in_cell,
    count_files_independent,
)
from .selector import TableSelector  # noqa: E402,F401
from .stats import VERSION, build_record, run  # noqa: E402,F401
from .verifier import Verifier, VerifyResult  # noqa: E402,F401

__all__ = [
    "__version__",
    "VERSION",
    "run",
    "build_record",
    "MySQLAdapter",
    "BaseAdapter",
    "TableSelector",
    "Verifier",
    "VerifyResult",
    "classify",
    "classify_independent",
    "count_files_in_cell",
    "count_files_independent",
]

