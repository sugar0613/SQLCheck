# -*- coding: utf-8 -*-
"""
数据库数据量 & 附件统计工具（v3.0，带数据核验模块）
================================================================
功能：
  1. 统计当前库【所有表】的精确行数总和（逐表 COUNT(*)）
  2. 统计【附件表】（表名以 _file 结尾）里文件/图片等附件的总数量
  3. 按 业务表 / 明细表 / 附件表 / 日志表 分类汇总
  4. 【v3 新增】核验模块随主程序逐表独立复算 + 分类，最后比对总数；
     发现遗漏/重复/不一致会自动重算，仍不一致则判「未通过」，不把错数当结论
  5. 输出 CSV + Excel 报表
  6. 【v3 新增】每次运行自动生成 Markdown 工作日志（工作日志/ 目录）

运行方式：
  1. 在 config.ini 填好数据库账号密码
  2. 执行：python db_stats.py
"""

from __future__ import annotations

import csv
import os
import sys
from datetime import datetime

from dbcore import (
    BASE_DIR,
    ROLE_LABELS,
    MySQLAdapter,
    classify,
    load_config,
    pick_attach_columns,
)
from verifier import Verifier
from worklog import write_worklog

VERSION = "3.0"

TABLE_CSV = os.path.join(BASE_DIR, "table_stats.csv")
SUMMARY_CSV = os.path.join(BASE_DIR, "summary.csv")
WORKLOG_DIR = os.path.join(BASE_DIR, "工作日志")


def build_record(adapter, table: str) -> dict:
    """按主程序口径完整统计一张表，返回一条记录（核验模块回补/重算时也复用这里）。"""
    rows = int(adapter.count_strict(table))
    role = classify(table)
    columns = list(adapter.list_columns(table))
    attach_cols = pick_attach_columns(columns) if role == "attach" else []
    filled = sum(int(adapter.count_nonempty(table, c)) for c in attach_cols) if attach_cols else 0
    return {
        "table": table,
        "role": role,
        "rows": rows,
        "columns": len(columns),
        "attach_cols": ",".join(attach_cols),
        "attach_filled": filled,
    }


def run(adapter=None, log_dir: str | None = None, max_rounds: int = 3,
        verbose: bool = True, mode: str = "正式统计", excel: bool = True) -> dict:
    """
    执行一次完整统计 + 核验 + 导出 + 日志。
    adapter 可注入（测试时传 SQLite 适配器），默认连 config.ini 里的 MySQL。
    """
    started_at = datetime.now()
    own_adapter = adapter is None
    if own_adapter:
        adapter = MySQLAdapter(load_config()).connect()

    def say(msg: str = "") -> None:
        if verbose:
            print(msg)

    say("=" * 72)
    say(f"SQLCheck v{VERSION} 数据库数据量 & 附件统计（含核验模块）")
    say(f"目标：{adapter.describe().get('主机', '-')}:{adapter.describe().get('端口', '-')} / "
        f"{adapter.describe().get('库名', '-')}")
    say("=" * 72)

    # 核验模块先独立拿一份表目录，再让主程序按自己的目录跑
    verifier = Verifier(adapter, max_rounds=max_rounds)
    verifier.snapshot_catalog()
    tables = list(adapter.list_tables())

    if not tables:
        say("当前数据库没有找到任何表。")
        if own_adapter:
            adapter.close()
        return {"ok": False, "reason": "empty_database"}

    say(f"共 {len(tables)} 张表，开始逐表统计（每张表统计完立即由核验模块复算）…\n")

    records, errors = [], []
    for idx, table in enumerate(tables, start=1):
        try:
            rec = build_record(adapter, table)
            records.append(rec)
            # ---- 要求2：主程序统计完一张表，核验模块同时计数并分类 ----
            v_rows = verifier.observe(table, rec["rows"], rec["role"])
            flag = "OK" if v_rows == rec["rows"] else f"差异 {rec['rows']} vs {v_rows}"
            say(f"[{idx}/{len(tables)}] {table}  ->  {rec['rows']} 条  | 核验 {flag}")
        except Exception as exc:
            errors.append((table, str(exc)))
            verifier.observe_failure(table, str(exc))
            say(f"[{idx}/{len(tables)}] {table}  ->  统计失败：{exc}")

    # ---- 要求1/3：汇总核验、比对总数、必要时重算 ----
    result = verifier.finalize(records, rebuild_record=lambda t: build_record(adapter, t))

    # 通过则用核验后的记录导出，保证导出数字与核验一致
    final_records = result.records if result.passed else records
    final_records = sorted(final_records, key=lambda r: r["table"])

    role_rows = {k: 0 for k in ROLE_LABELS}
    role_count = {k: 0 for k in ROLE_LABELS}
    attach_total = 0
    for r in final_records:
        role_rows[r["role"]] = role_rows.get(r["role"], 0) + int(r["rows"])
        role_count[r["role"]] = role_count.get(r["role"], 0) + 1
        if r["role"] == "attach":
            attach_total += int(r["rows"])
    total_all = sum(role_rows.values())

    # ---------------- 控制台汇总 ----------------
    say("\n" + "=" * 72)
    say(f"统计完成：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    say("=" * 72)
    say(f"表总数：{len(final_records)} 张")
    say(f"【1】数据库数据总条数：{total_all:,}")
    for role in ("biz", "detail", "attach", "log"):
        say(f"      - {ROLE_LABELS[role]}：{role_rows[role]:,} 条（{role_count[role]} 张表）")
    say(f"【2】文件/图片等附件总数量：{attach_total:,}")

    say("\n" + "-" * 72)
    say(f"核验结论：{result.verdict}（{result.rounds} 轮）")
    say(f"  主程序合计 {result.main_total:,} 条 / 核验合计 {result.verify_total:,} 条")
    say(f"  目录表数 {result.catalog_size} 张 / 已核验 {len(result.observations)} 张")
    if result.missing:
        say(f"  [遗漏] {len(result.missing)} 张：{', '.join(result.missing[:6])}"
            + (" ..." if len(result.missing) > 6 else ""))
    if result.duplicates:
        say(f"  [重复] {len(result.duplicates)} 张：{', '.join(result.duplicates[:6])}")
    if result.mismatches:
        for m in result.mismatches[:6]:
            say(f"  [不一致] {m['table']}：主程序 {m['main']} / 核验 {m['verify']}")
    if result.role_mismatches:
        say(f"  [分类不一致] {len(result.role_mismatches)} 张")
    if result.extra:
        say(f"  [多余表] {', '.join(result.extra[:6])}")
    if errors:
        say(f"  [失败] {len(errors)} 张：" + ", ".join(t for t, _ in errors[:6]))
    if not result.passed:
        say("  ！ 核验未通过：上述差异未能在重算轮内消除，本次数字不可作为正式口径。")

    # ---------------- 导出 CSV ----------------
    export_csv(final_records, result, total_all, attach_total, len(final_records), role_rows, role_count)

    # ---------------- 导出 Excel ----------------
    xlsx_path = None
    if excel:
        xlsx_path = export_excel(final_records, result, total_all, attach_total,
                                 len(final_records), role_rows, role_count,
                                 adapter.describe().get("库名", "database"))

    # ---------------- 工作日志（每次必生成） ----------------
    artifacts = [TABLE_CSV, SUMMARY_CSV] + ([xlsx_path] if xlsx_path else [])
    log_path = write_worklog(
        {
            "tool_version": VERSION,
            "started_at": started_at,
            "finished_at": datetime.now(),
            "env": adapter.describe(),
            "table_count": len(final_records),
            "role_rows": role_rows,
            "role_count": role_count,
            "total_all": total_all,
            "attach_total": attach_total,
            "verify": result,
            "errors": errors,
            "artifacts": artifacts,
            "mode": mode,
            "log_dir": log_dir or WORKLOG_DIR,
        }
    )

    say("-" * 72)
    say(f"明细 CSV：{TABLE_CSV}")
    say(f"汇总 CSV：{SUMMARY_CSV}")
    if xlsx_path:
        say(f"Excel 报表：{xlsx_path}")
    say(f"工作日志：{log_path}")

    if own_adapter:
        adapter.close()

    return {
        "ok": True,
        "passed": result.passed,
        "total_all": total_all,
        "attach_total": attach_total,
        "table_count": len(final_records),
        "role_rows": role_rows,
        "role_count": role_count,
        "verify": result,
        "errors": errors,
        "artifacts": artifacts,
        "worklog": log_path,
        "xlsx": xlsx_path,
    }


def export_csv(final_records, result, total_all, attach_total, table_count, role_rows, role_count) -> None:
    """导出明细与汇总 CSV（明细里带上核验行数，方便一眼看出两边是否一致）。"""
    obs = result.observations

    with open(TABLE_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["序号", "表名", "表类型", "行数", "核验行数", "核验一致",
                         "字段数", "附件字段", "附件字段非空行数"])
        for idx, r in enumerate(final_records, start=1):
            v = (obs.get(r["table"]) or {}).get("rows")
            same = "是" if v == r["rows"] else "否"
            writer.writerow([idx, r["table"], ROLE_LABELS[r["role"]], r["rows"], v if v is not None else "-",
                             same, r.get("columns", "-"), r.get("attach_cols", ""),
                             r.get("attach_filled", 0)])

    with open(SUMMARY_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["统计项", "数值", "单位"])
        writer.writerow(["表总数", table_count, "张"])
        writer.writerow(["所有表数据总条数（精确）", total_all, "条"])
        for role in ("biz", "detail", "attach", "log"):
            writer.writerow([f"{ROLE_LABELS[role]}行数", role_rows[role], "条"])
            writer.writerow([f"{ROLE_LABELS[role]}数量", role_count[role], "张"])
        writer.writerow(["附件总数量（_file 表行数合计）", attach_total, "个"])
        writer.writerow(["核验结论", result.verdict, ""])
        writer.writerow(["核验轮次", result.rounds, "轮"])
        writer.writerow(["主程序合计", result.main_total, "条"])
        writer.writerow(["核验合计", result.verify_total, "条"])
        writer.writerow(["遗漏表数量", len(result.missing), "张"])
        writer.writerow(["重复表数量", len(result.duplicates), "张"])
        writer.writerow(["不一致表数量", len(result.mismatches), "张"])


def export_excel(final_records, result, total_all, attach_total, table_count,
                 role_rows, role_count, database: str):
    """导出 Excel：明细统计 / 汇总结果 / 核验差异 三个工作表。"""
    try:
        import pandas as pd
    except ImportError:
        print("未安装 pandas/openpyxl，跳过 Excel 导出（CSV 已正常生成）。")
        return None

    obs = result.observations
    time_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    xlsx_path = os.path.join(BASE_DIR, f"{database}_数据统计结果_{time_str}.xlsx")

    detail_rows = []
    for idx, r in enumerate(final_records, start=1):
        v = (obs.get(r["table"]) or {}).get("rows")
        detail_rows.append({
            "序号": idx,
            "表名": r["table"],
            "表类型": ROLE_LABELS[r["role"]],
            "行数": r["rows"],
            "核验行数": v,
            "核验一致": "是" if v == r["rows"] else "否",
            "字段数": r.get("columns", "-"),
            "附件字段": r.get("attach_cols", ""),
            "附件字段非空行数": r.get("attach_filled", 0),
        })

    summary_rows = [
        {"统计项": "表总数", "数值": table_count, "单位": "张"},
        {"统计项": "所有表数据总条数（精确）", "数值": total_all, "单位": "条"},
        {"统计项": "附件总数量（_file 表行数合计）", "数值": attach_total, "单位": "个"},
        {"统计项": "核验结论", "数值": result.verdict, "单位": ""},
        {"统计项": "核验轮次", "数值": result.rounds, "单位": "轮"},
        {"统计项": "主程序合计条数", "数值": result.main_total, "单位": "条"},
        {"统计项": "核验合计条数（含遗漏补算）", "数值": result.verify_total, "单位": "条"},
        {"统计项": "遗漏表数量", "数值": len(result.missing), "单位": "张"},
        {"统计项": "重复表数量", "数值": len(result.duplicates), "单位": "张"},
        {"统计项": "条数不一致表数量", "数值": len(result.mismatches), "单位": "张"},
    ]
    for role in ("biz", "detail", "attach", "log"):
        summary_rows.append({"统计项": f"{ROLE_LABELS[role]}行数", "数值": role_rows[role], "单位": "条"})
        summary_rows.append({"统计项": f"{ROLE_LABELS[role]}数量", "数值": role_count[role], "单位": "张"})

    issue_rows = [
        {"差异类型": i.kind_label, "表名": i.table, "主程序条数": i.main_rows,
         "核验条数": i.verify_rows, "说明": i.detail}
        for i in result.issues
    ] or [{"差异类型": "无", "表名": "-", "主程序条数": "", "核验条数": "", "说明": "无差异，两侧完全一致"}]

    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        frames = {
            "明细统计": pd.DataFrame(detail_rows),
            "汇总结果": pd.DataFrame(summary_rows),
            "核验差异": pd.DataFrame(issue_rows),
        }
        for name, df in frames.items():
            df.to_excel(writer, sheet_name=name, index=False)
            ws = writer.sheets[name]
            for col in ws.columns:
                max_len = max((len(str(c.value)) if c.value is not None else 0) for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 60)

    return xlsx_path


def main() -> None:
    try:
        summary = run()
    except Exception as exc:
        print(f"[运行失败] {exc}")
        sys.exit(1)
    if not summary.get("ok"):
        sys.exit(1)
    if not summary.get("passed"):
        sys.exit(2)  # 核验未通过：非零退出码，方便自动化流水线拦截


if __name__ == "__main__":
    main()
