# -*- coding: utf-8 -*-
"""
数据库数据量 & 附件统计工具（v2.0，支持 Excel 导出）
==========================================
功能：
  1. 统计当前库【所有表】的精确行数总和（逐表 COUNT(*)，不是估算值）
  2. 统计【附件表】（表名以 _file 结尾）里文件/图片等附件的总数量
  3. 按 业务表 / 明细表 / 附件表 / 日志表 分类汇总
  4. 结果打印到控制台，并导出：
     - CSV：table_stats.csv（明细）、summary.csv（汇总）
     - Excel：{库名}_数据统计结果_时间戳.xlsx（「明细统计」「汇总结果」两个工作表）

运行方式：
  1. 先在同目录 config.ini 里填好数据库账号密码
  2. 执行：python db_stats.py
依赖：pymysql；Excel 导出另需 pandas、openpyxl（未安装时仍可正常导出 CSV）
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

# Excel 导出为可选能力：未安装 pandas/openpyxl 时不影响 CSV 导出
try:
    import pandas as pd
    _HAS_PANDAS = True
except ImportError:
    pd = None
    _HAS_PANDAS = False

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


def build_records(rows: list, role_rows: dict, role_count: dict,
                  total_all: int, attach_total: int, table_count: int) -> tuple:
    """组装明细与汇总两套记录，供 CSV / Excel 共用。"""
    detail_records = [
        {
            "序号": idx,
            "表名": r["table"],
            "表类型": ROLE_LABELS[r["role"]],
            "行数": r["rows"],
            "附件字段": r["attach_cols"],
            "附件字段非空行数": r["attach_filled"],
        }
        for idx, r in enumerate(rows, start=1)
    ]

    summary_records = [
        {"统计项": "表总数", "数值": table_count, "单位": "张"},
        {"统计项": "所有表数据总条数（精确）", "数值": total_all, "单位": "条"},
        {"统计项": "业务表行数", "数值": role_rows["biz"], "单位": "条"},
        {"统计项": "业务表数量", "数值": role_count["biz"], "单位": "张"},
        {"统计项": "明细表行数", "数值": role_rows["detail"], "单位": "条"},
        {"统计项": "明细表数量", "数值": role_count["detail"], "单位": "张"},
        {"统计项": "附件表行数", "数值": role_rows["attach"], "单位": "条"},
        {"统计项": "附件表数量", "数值": role_count["attach"], "单位": "张"},
        {"统计项": "日志表行数", "数值": role_rows["log"], "单位": "条"},
        {"统计项": "日志表数量", "数值": role_count["log"], "单位": "张"},
        {"统计项": "附件总数量（_file 表行数合计）", "数值": attach_total, "单位": "个"},
    ]
    return detail_records, summary_records


def export_csv(detail_records: list, summary_records: list) -> None:
    """导出明细与汇总两张 CSV。"""
    with open(TABLE_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["序号", "表名", "表类型", "行数", "附件字段", "附件字段非空行数"])
        for r in detail_records:
            writer.writerow(
                [r["序号"], r["表名"], r["表类型"], r["行数"], r["附件字段"], r["附件字段非空行数"]]
            )

    with open(SUMMARY_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["统计项", "数值", "单位"])
        for r in summary_records:
            writer.writerow([r["统计项"], r["数值"], r["单位"]])


def export_excel(detail_records: list, summary_records: list, database: str) -> str | None:
    """导出 Excel（明细统计 / 汇总结果两个工作表），返回文件路径；未装依赖时返回 None。"""
    if not _HAS_PANDAS:
        print("未安装 pandas/openpyxl，跳过 Excel 导出（CSV 已正常生成）。")
        print("如需导出 Excel：pip install pandas openpyxl")
        return None

    time_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    xlsx_path = os.path.join(BASE_DIR, f"{database}_数据统计结果_{time_str}.xlsx")

    detail_df = pd.DataFrame(detail_records)
    summary_df = pd.DataFrame(summary_records)

    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        detail_df.to_excel(writer, sheet_name="明细统计", index=False)
        summary_df.to_excel(writer, sheet_name="汇总结果", index=False)

        # 按内容粗略调整列宽
        for sheet_name, df in [("明细统计", detail_df), ("汇总结果", summary_df)]:
            ws = writer.sheets[sheet_name]
            for col in ws.columns:
                max_len = max(
                    (len(str(cell.value)) if cell.value is not None else 0) for cell in col
                )
                ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 60)

    return xlsx_path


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
    detail_records, summary_records = build_records(
        rows, role_rows, role_count, total_all, attach_total, len(tables)
    )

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

    # ---------------- 导出产物 ----------------
    export_csv(detail_records, summary_records)
    xlsx_path = export_excel(detail_records, summary_records, cfg["database"])

    print("-" * 60)
    print(f"明细 CSV：{TABLE_CSV}")
    print(f"汇总 CSV：{SUMMARY_CSV}")
    if xlsx_path:
        print(f"Excel 报表：{xlsx_path}")


if __name__ == "__main__":
    main()
