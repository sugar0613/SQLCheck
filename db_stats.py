# -*- coding: utf-8 -*-
"""
数据库数据量 & 附件统计工具
==========================================
功能：
  1. 统计当前库【所有表】的精确行数总和（逐表 COUNT(*)，不是估算值）
  2. 统计【附件表】（表名以 _file 结尾）里文件/图片等附件的总数量
  3. 按 业务表 / 明细表 / 附件表 / 日志表 分类汇总
  4. 结果打印到控制台，并导出两张 CSV：table_stats.csv（明细）、summary.csv（汇总）

运行方式：
  1. 先在同目录 config.ini 里填好数据库账号密码
  2. 执行：python db_stats.py
"""

import configparser
import csv
import os
import sys
from datetime import datetime

try:
    import pymysql
except ImportError:
    print("缺少依赖 pymysql，请先执行：pip install pymysql")
    sys.exit(1)

# ==================== 默认配置（可被同目录 config.ini 覆盖） ====================
DEFAULT_CONFIG = {
    "host": "localhost",
    "port": 3306,
    "user": "root",
    "password": "",
    "database": "lcgsbackup",
    "charset": "utf8mb4",
}

# 附件表后缀：表名以下列任意一项结尾，即判定为附件表
ATTACH_SUFFIXES = ["_file"]
# 附件字段名关键字：列名包含任一关键字，即认为该列存放附件地址/名称
ATTACH_COL_KEYWORDS = ["url", "path", "file", "attach", "photo", "image", "img", "pic"]
# 日志表关键字 / 明细表关键字
LOG_KEYWORDS = ["log"]
DETAIL_KEYWORDS = ["_detail"]

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_INI = os.path.join(BASE_DIR, "config.ini")
TABLE_CSV = os.path.join(BASE_DIR, "table_stats.csv")
SUMMARY_CSV = os.path.join(BASE_DIR, "summary.csv")

ROLE_LABELS = {
    "biz": "业务表",
    "detail": "明细表",
    "attach": "附件表",
    "log": "日志表",
}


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


def classify(table_name: str) -> str:
    """按表名判断表的角色：附件表 / 日志表 / 明细表 / 业务表。"""
    t = table_name.lower()
    if any(t.endswith(suf) for suf in ATTACH_SUFFIXES):
        return "attach"
    if any(k in t for k in LOG_KEYWORDS):
        return "log"
    if any(k in t for k in DETAIL_KEYWORDS):
        return "detail"
    return "biz"


def pick_attach_columns(columns: list) -> list:
    """从列名列表里挑出疑似存放附件的列。"""
    return [c for c in columns if any(k in c.lower() for k in ATTACH_COL_KEYWORDS)]


def fetch_tables(conn) -> list:
    """获取当前库所有基础表名。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT TABLE_NAME
            FROM information_schema.TABLES
            WHERE TABLE_SCHEMA = %s AND TABLE_TYPE = 'BASE TABLE'
            ORDER BY TABLE_NAME
            """,
            (conn.db.decode() if isinstance(conn.db, bytes) else conn.db,),
        )
        return [row[0] for row in cur.fetchall()]


def fetch_columns(conn, table: str) -> list:
    """获取某张表的全部列名。"""
    with conn.cursor() as cur:
        cur.execute(f"SHOW COLUMNS FROM `{table}`")
        return [row[0] for row in cur.fetchall()]


def count_rows(conn, table: str) -> int:
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM `{table}`")
        return cur.fetchone()[0]


def count_nonempty(conn, table: str, column: str) -> int:
    """统计某列非空（非 NULL、非空字符串）的行数。"""
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT COUNT(*) FROM `{table}` WHERE `{column}` IS NOT NULL AND `{column}` <> ''"
        )
        return cur.fetchone()[0]


def main() -> None:
    cfg = load_config()
    print("=" * 60)
    print(f"开始统计数据库：{cfg['host']}:{cfg['port']} / {cfg['database']}")
    print("=" * 60)

    try:
        conn = pymysql.connect(
            host=cfg["host"],
            port=cfg["port"],
            user=cfg["user"],
            password=cfg["password"],
            database=cfg["database"],
            charset=cfg["charset"],
        )
    except Exception as exc:
        print(f"[连接失败] {exc}")
        print("请检查 config.ini 里的 host / port / user / password / database 是否正确。")
        sys.exit(1)

    tables = fetch_tables(conn)
    if not tables:
        print("当前数据库没有找到任何表。")
        conn.close()
        return

    rows = []
    errors = []
    role_rows = {"biz": 0, "detail": 0, "attach": 0, "log": 0}
    role_count = {"biz": 0, "detail": 0, "attach": 0, "log": 0}
    attach_total = 0  # 附件总数量（按附件表行数）

    for idx, table in enumerate(tables, start=1):
        role = classify(table)
        try:
            total = count_rows(conn, table)
            columns = fetch_columns(conn, table)
            attach_cols = pick_attach_columns(columns)

            filled = 0
            attach_col_desc = ""
            if role == "attach" and attach_cols:
                filled = sum(count_nonempty(conn, table, c) for c in attach_cols)
                attach_col_desc = ",".join(attach_cols)

            rows.append(
                {
                    "table": table,
                    "role": role,
                    "rows": total,
                    "attach_cols": attach_col_desc,
                    "attach_filled": filled,
                }
            )
            role_rows[role] += total
            role_count[role] += 1
            if role == "attach":
                attach_total += total
            print(f"[{idx}/{len(tables)}] {table}  ->  {total} 行")
        except Exception as exc:
            errors.append((table, str(exc)))
            print(f"[{idx}/{len(tables)}] {table}  -> 统计失败：{exc}")

    conn.close()

    total_all = sum(role_rows.values())

    # ---------------- 控制台汇总 ----------------
    print("\n" + "=" * 60)
    print(f"统计完成，时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)
    print(f"表总数：{len(tables)} 张")
    print("-" * 60)
    print(f"【1】数据库数据总条数（所有表精确合计）：{total_all}")
    for role in ("biz", "detail", "attach", "log"):
        print(f"      - {ROLE_LABELS[role]}：{role_rows[role]} 行（{role_count[role]} 张表）")
    print("-" * 60)
    print(f"【2】文件/图片等附件总数量：{attach_total}")
    print("      （口径：附件表 _file 每一行记为 1 个附件记录）")
    if errors:
        print("-" * 60)
        print(f"⚠ 有 {len(errors)} 张表统计失败：")
        for table, err in errors:
            print(f"   - {table}: {err}")

    # ---------------- 导出 CSV ----------------
    with open(TABLE_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["表名", "表类型", "行数", "附件字段", "附件字段非空行数"])
        for r in rows:
            writer.writerow(
                [r["table"], ROLE_LABELS[r["role"]], r["rows"], r["attach_cols"], r["attach_filled"]]
            )

    with open(SUMMARY_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["指标", "数值"])
        writer.writerow(["表总数", len(tables)])
        writer.writerow(["所有表数据总条数（精确）", total_all])
        for role in ("biz", "detail", "attach", "log"):
            writer.writerow([f"{ROLE_LABELS[role]}行数", role_rows[role]])
            writer.writerow([f"{ROLE_LABELS[role]}数量（张）", role_count[role]])
        writer.writerow(["附件总数量（_file 表行数合计）", attach_total])

    print("-" * 60)
    print(f"明细已导出：{TABLE_CSV}")
    print(f"汇总已导出：{SUMMARY_CSV}")


if __name__ == "__main__":
    main()
