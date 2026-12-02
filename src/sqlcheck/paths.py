# -*- coding: utf-8 -*-
"""路径常量：所有读写位置集中在这里，换机器/换目录只需要改这一个文件。"""

from pathlib import Path

# 项目根目录（src/sqlcheck/paths.py -> src/sqlcheck -> src -> 项目根）
BASE_DIR = Path(__file__).resolve().parents[2]

SRC_DIR = BASE_DIR / "src"
DOCS_DIR = BASE_DIR / "docs"
SQL_DIR = BASE_DIR / "sql"
TESTS_DIR = BASE_DIR / "tests"

# 运行产物
OUTPUT_DIR = BASE_DIR / "output"
WORKLOG_DIR = BASE_DIR / "工作日志"

# 配置
CONFIG_INI = BASE_DIR / "config.ini"
CONFIG_EXAMPLE = BASE_DIR / "config.example.ini"

# 报表
TABLE_CSV = OUTPUT_DIR / "table_stats.csv"
SUMMARY_CSV = OUTPUT_DIR / "summary.csv"

# 文档配图
MINDMAP_PNG = DOCS_DIR / "工作流程思维导图.png"


def ensure_dirs() -> None:
    """确保输出目录存在（首次运行会自动创建）。"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    WORKLOG_DIR.mkdir(parents=True, exist_ok=True)
