# -*- coding: utf-8 -*-
"""
dbcore.py —— 数据库访问与统计口径公共层（v3.0）
================================================================
把「连库、取表、取列、计数」收敛到一个适配层，好处：

1. 主程序与核验模块可以走【两条不同的 SQL 路径】做独立复算：
     - count_strict()：COUNT(*)                    ← 主程序口径
     - count_deep()  ：COUNT(1) 包一层子查询        ← 核验模块口径
   两条路径的执行计划不同，能互相校验，避免单条 SQL 出错时无人发现。

2. 适配层可替换，测试时换成 SQLite 内存库 / 故障注入包装器，
   不需要碰真实数据库也能把核验逻辑跑通。
"""

from __future__ import annotations

import configparser
import os

# ==================== 统计口径常量 ====================
# 附件表后缀：表名以此结尾即判定为附件表
ATTACH_SUFFIXES = ("_file",)
# 日志表 / 明细表关键字
LOG_KEYWORDS = ("log",)
DETAIL_KEYWORDS = ("_detail",)
# 附件字段名关键字：列名含任一关键字即认为该列存附件地址/文件名
ATTACH_COL_KEYWORDS = ("url", "path", "file", "attach", "photo", "image", "img", "pic")

ROLE_LABELS = {
    "biz": "业务表",
    "detail": "明细表",
    "attach": "附件表",
    "log": "日志表",
}

DEFAULT_CONFIG = {
    "host": "localhost",
    "port": 3306,
    "user": "root",
    "password": "",
    "database": "lcgsbackup",
    "charset": "utf8mb4",
}

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_INI = os.path.join(BASE_DIR, "config.ini")


# ==================== 口径函数（主程序与核验模块各持一份独立副本） ====================

def classify(table_name: str) -> str:
    """按表名判断表角色：附件表 / 日志表 / 明细表 / 业务表。"""
    t = table_name.lower()
    if t.endswith(ATTACH_SUFFIXES):
        return "attach"
    if any(k in t for k in LOG_KEYWORDS):
        return "log"
    if any(k in t for k in DETAIL_KEYWORDS):
        return "detail"
    return "biz"


def classify_independent(table_name: str) -> str:
    """
    核验模块专用的独立分类实现。

    刻意不复用 classify()，改为逐条 if 判断、闭区间匹配，
    这样两边同时写错同一处的概率更低；两边结果不一致会被核验模块记为「分类口径不一致」。
    """
    t = table_name.lower()
    if len(t) >= len("_file") and t[-len("_file"):] == "_file":
        return "attach"
    if "log" in t:
        return "log"
    if "_detail" in t:
        return "detail"
    return "biz"


def pick_attach_columns(columns) -> list:
    """从列名里挑出疑似存放附件的列。"""
    return [c for c in columns if any(k in c.lower() for k in ATTACH_COL_KEYWORDS)]


def load_config() -> dict:
    """读取默认配置，若同目录存在 config.ini 则用其覆盖。"""
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_INI):
        parser = configparser.ConfigParser()
        parser.read(CONFIG_INI, encoding="utf-8")
        if parser.has_section("mysql"):
            for key in cfg:
                if parser.has_option("mysql", key):
                    cfg[key] = parser.get("mysql", key)
        cfg["port"] = int(cfg["port"])
    return cfg


# ==================== 适配层基类 ====================

class BaseAdapter:
    """数据库适配层接口。主程序与核验模块只依赖这组方法。"""

    label = "base"

    def describe(self) -> dict:
        """返回用于工作日志的环境描述。"""
        return {"类型": self.label}

    def list_tables(self) -> list:
        """列出当前库所有基础表（不含视图）。"""
        raise NotImplementedError

    def list_columns(self, table: str) -> list:
        """列出某张表的全部列名。"""
        raise NotImplementedError

    def count_strict(self, table: str) -> int:
        """主程序口径：COUNT(*)。"""
        raise NotImplementedError

    def count_deep(self, table: str) -> int:
        """核验模块口径：COUNT(1) 包一层子查询，与 count_strict 走不同执行路径。"""
        raise NotImplementedError

    def count_nonempty(self, table: str, column: str) -> int:
        """统计某列非空（非 NULL、非空串）的行数，用于附件字段参考。"""
        raise NotImplementedError

    def close(self) -> None:
        pass


# ==================== MySQL 适配层 ====================

class MySQLAdapter(BaseAdapter):
    """真实 MySQL 数据库适配层。"""

    label = "MySQL"

    def __init__(self, cfg: dict | None = None):
        self.cfg = dict(cfg or load_config())
        self._conn = None
        self._dbname = self.cfg.get("database", "")

    # ---------- 连接 ----------
    def connect(self):
        try:
            import pymysql
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("缺少依赖 pymysql，请先执行：pip install pymysql") from exc

        self._conn = pymysql.connect(
            host=self.cfg["host"],
            port=int(self.cfg["port"]),
            user=self.cfg["user"],
            password=self.cfg["password"],
            database=self.cfg["database"],
            charset=self.cfg.get("charset", "utf8mb4"),
        )
        return self

    def _ensure(self):
        if self._conn is None:
            self.connect()
        return self._conn

    def describe(self) -> dict:
        return {
            "类型": "MySQL",
            "主机": self.cfg.get("host"),
            "端口": self.cfg.get("port"),
            "库名": self.cfg.get("database"),
            "账号": self.cfg.get("user"),
        }

    # ---------- 元数据 ----------
    def list_tables(self) -> list:
        conn = self._ensure()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT TABLE_NAME
                FROM information_schema.TABLES
                WHERE TABLE_SCHEMA = %s AND TABLE_TYPE = 'BASE TABLE'
                ORDER BY TABLE_NAME
                """,
                (self._dbname,),
            )
            return [row[0] for row in cur.fetchall()]

    def list_columns(self, table: str) -> list:
        conn = self._ensure()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COLUMN_NAME
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
                ORDER BY ORDINAL_POSITION
                """,
                (self._dbname, table),
            )
            return [row[0] for row in cur.fetchall()]

    # ---------- 计数 ----------
    def count_strict(self, table: str) -> int:
        conn = self._ensure()
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM `{table}`")
            return int(cur.fetchone()[0])

    def count_deep(self, table: str) -> int:
        conn = self._ensure()
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(1) FROM (SELECT 1 AS _deep_probe FROM `{table}`) AS _deep")
            return int(cur.fetchone()[0])

    def count_nonempty(self, table: str, column: str) -> int:
        conn = self._ensure()
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT COUNT(*) FROM `{table}` "
                f"WHERE `{column}` IS NOT NULL AND `{column}` <> ''"
            )
            return int(cur.fetchone()[0])

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None
