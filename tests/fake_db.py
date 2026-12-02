# -*- coding: utf-8 -*-
"""
tests/fake_db.py —— 自测用的模拟数据库（绝不连接真实业务库）
================================================================
为什么要它：
    核验模块的价值在于「能抓出错」，所以必须造一个会出错的库来验。
    这里用 SQLite 内存库当替身：

      * 走的是真实 SQL 引擎，COUNT / 引号 / 保留字 / 中文表名都是真跑一遍，
        不是拿字典假装出来的数字；
      * 外层再包一层 FlakyAdapter，可以定点注入「统计报错」「少算一条」，
        用来验证核验模块能否发现遗漏和差异。

使用前请记住：这是测试替身，真实统计仍然走 dbcore.MySQLAdapter。
"""

from __future__ import annotations

import os
import sqlite3
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "src"))

from sqlcheck.dbcore import BaseAdapter  # noqa: E402


class SQLiteAdapter(BaseAdapter):
    """把 SQLite 内存库包装成和 MySQLAdapter 同样的接口。"""

    label = "SQLite(自测替身)"

    def __init__(self, db_name: str = "自测库", path: str | None = None):
        self.conn = sqlite3.connect(path) if path else sqlite3.connect(":memory:")
        self.db_name = db_name
        self.path = path

    # ---------- 环境描述 ----------
    def describe(self) -> dict:
        return {
            "类型": "SQLite 内存库（自测替身，未连接真实数据库）",
            "主机": "memory",
            "端口": "-",
            "库名": self.db_name,
            "账号": "-",
        }

    def _query(self, sql: str, params=()):
        # 与 MySQL 适配层同样的只读约束：先校验、再记账、后执行
        self.auditor.check(sql)
        self.auditor.record(sql)
        cur = self.conn.cursor()
        cur.execute(sql, params)
        return cur

    def execute_raw(self, sql: str):
        """给只读测试用：让一条任意 SQL 走一遍防护层（应被拦截）。"""
        return self._query(sql).fetchall()

    # ---------- 元数据 ----------
    def list_tables(self) -> list:
        cur = self._query(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        return [r[0] for r in cur.fetchall()]

    def list_columns(self, table: str) -> list:
        # 用表值函数代替 PRAGMA，保证这条元数据查询也是纯 SELECT（与 MySQL 适配层口径一致）
        cur = self._query("SELECT name FROM pragma_table_info(?)", (table,))
        return [r[0] for r in cur.fetchall()]

    # ---------- 计数 ----------
    def count_strict(self, table: str) -> int:
        return int(self._query(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])

    def count_deep(self, table: str) -> int:
        return int(
            self._query(
                f'SELECT COUNT(1) FROM (SELECT 1 AS _deep_probe FROM "{table}") AS _deep'
            ).fetchone()[0]
        )

    def count_nonempty(self, table: str, column: str) -> int:
        return int(
            self._query(
                f'SELECT COUNT(*) FROM "{table}" '
                f'WHERE "{column}" IS NOT NULL AND "{column}" <> \'\''
            ).fetchone()[0]
        )

    # ---------- 造表 ----------
    def create_table(self, name: str, columns: list, row_count: int,
                     payload: dict | None = None) -> None:
        """
        columns: [(列名, 类型), ...]
        payload: {列名: 固定值}，用于给附件列填真实感的地址/文件名
        """
        cols_sql = ", ".join(f'"{c}" {t}' for c, t in columns)
        self.conn.execute(f'CREATE TABLE "{name}" ({cols_sql})')
        if row_count <= 0:
            return
        col_names = [c for c, _ in columns]
        holders = ", ".join(["?"] * len(col_names))
        rows = []
        for i in range(1, row_count + 1):
            row = []
            for c in col_names:
                if payload and c in payload:
                    row.append(payload[c].format(i=i))
                elif c in ("id", "ID"):
                    row.append(i)
                elif c.endswith("_id"):
                    row.append(i)
                else:
                    row.append(f"{c}-{i}")
            rows.append(tuple(row))
        self.conn.executemany(
            f'INSERT INTO "{name}" ({", ".join(chr(34) + c + chr(34) for c in col_names)}) '
            f"VALUES ({holders})",
            rows,
        )
        self.conn.commit()

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass


class FlakyAdapter(BaseAdapter):
    """
    故障注入包装器：包在任意适配层外面，定点制造「主程序出错/少算」。

    strict_faults: {表名: ["error", "minus1", "ok", ...]}，按顺序消费，消费完恢复正常
    deep_faults:   同上，作用在核验侧（用来测「核验自己挂了」的场景）
    """

    def __init__(self, inner: BaseAdapter, strict_faults=None, deep_faults=None):
        self.inner = inner
        self.strict_faults = {k: list(v) for k, v in (strict_faults or {}).items()}
        self.deep_faults = {k: list(v) for k, v in (deep_faults or {}).items()}
        self.calls = {"strict": 0, "deep": 0}

    def describe(self) -> dict:
        return self.inner.describe()

    @property
    def auditor(self):
        """审计记录统一记在内层真实适配器上。"""
        return self.inner.auditor

    def list_tables(self) -> list:
        return self.inner.list_tables()

    def list_columns(self, table: str) -> list:
        return self.inner.list_columns(table)

    def count_nonempty(self, table: str, column: str) -> int:
        return self.inner.count_nonempty(table, column)

    def count_strict(self, table: str) -> int:
        self.calls["strict"] += 1
        queue = self.strict_faults.get(table)
        if queue:
            action = queue.pop(0)
            if action == "error":
                raise RuntimeError("模拟故障：统计该表时连接中断")
            if action == "minus1":
                return max(self.inner.count_strict(table) - 1, 0)
        return self.inner.count_strict(table)

    def count_deep(self, table: str) -> int:
        self.calls["deep"] += 1
        queue = self.deep_faults.get(table)
        if queue:
            action = queue.pop(0)
            if action == "error":
                raise RuntimeError("模拟故障：核验侧复算失败")
            if action == "plus1":
                return self.inner.count_deep(table) + 1
        return self.inner.count_deep(table)

    def close(self) -> None:
        self.inner.close()


def build_complex_schema(db_name: str = "自测库", path: str | None = None) -> SQLiteAdapter:
    """
    造一批「结构复杂」的表，专门覆盖容易统计出错的坑：
      保留字表名 / 中文表名 / 带空格表名 / 0 行表 / 超长表名 /
      80 列宽表 / 三类附件表 / 明细表 / 日志表 / 文件名相似易混淆的表
    """
    db = SQLiteAdapter(db_name, path=path)

    base_cols = [("id", "INTEGER"), ("biz_id", "INTEGER"), ("name", "TEXT"),
                 ("create_time", "TEXT"), ("status", "INTEGER")]

    # 业务表
    db.create_table("imp_anquan_jiancha", base_cols, 120)
    db.create_table("order", base_cols, 7)            # 保留字表名
    db.create_table("group_info", base_cols, 0)       # 空表
    db.create_table("客户档案", base_cols, 35)        # 中文表名
    db.create_table("旧 数据 备份", base_cols, 9)      # 带空格表名
    db.create_table(
        "imp_fangan_shenpi_luowen_2024_niandu_zhongqi_jiancha_jieguo",  # 超长表名
        base_cols, 5,
    )

    # 宽表：80 列
    wide_cols = [("id", "INTEGER")] + [(f"field_{i:02d}", "TEXT") for i in range(1, 80)]
    db.create_table("imp_kuozhan_ziduan_biao", wide_cols, 18)

    # 附件表（_file 结尾）：图片/文件地址列
    file_cols = [("id", "INTEGER"), ("biz_id", "INTEGER"),
                 ("file_name", "TEXT"), ("file_url", "TEXT"), ("create_time", "TEXT")]
    db.create_table("imp_anquan_jiancha_file", file_cols, 12,
                    payload={"file_name": "照片_{i}.jpg", "file_url": "/upload/{i}.jpg"})
    db.create_table("imp_hengguanli_file", file_cols, 6,
                    payload={"file_name": "整改前_{i}.png", "file_url": "/upload/ag_{i}.png"})
    db.create_table("imp_kongbiao_file", file_cols, 0)

    # 明细表 / 日志表
    db.create_table("imp_anquan_jiancha_detail_1", base_cols, 40)
    db.create_table("imp_anquan_jiancha_workflow_log", base_cols, 200)
    # 名字里同时有 file 和 log，按口径应判为日志表
    db.create_table("mixed_file_log", base_cols, 3)

    return db


# 期望值（造数时固定，供自测断言）
EXPECTED_TOTALS = {
    "table_count": 13,
    "total_rows": 120 + 7 + 0 + 35 + 9 + 5 + 18 + 12 + 6 + 0 + 40 + 200 + 3,  # 455
    "attach_rows": 12 + 6 + 0,  # 18
}
