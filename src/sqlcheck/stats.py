# -*- coding: utf-8 -*-
"""
stats —— 统计主流程（编排层）
================================================================
把四件事按顺序串起来：

    ① 逐表统计（主程序口径 COUNT(*)）
    ② 核验（核验模块逐表复算 + 比对 + 必要时重算）
    ③ 导出（CSV / Excel）
    ④ 工作日志（每次必生成）

本文件只做编排，具体能力分散在：
    dbcore.py     连库与计数口径
    verifier.py   核验逻辑
    exporters.py  报表导出
    worklog.py    工作日志
改口径去 dbcore，改核验规则去 verifier，改报表格式去 exporters。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .dbcore import ROLE_LABELS, MySQLAdapter, classify, pick_attach_columns
from .exporters import export_csv, export_excel
from .paths import OUTPUT_DIR, SUMMARY_CSV, TABLE_CSV, WORKLOG_DIR, ensure_dirs
from .selector import TableSelector
from .verifier import Verifier
from .worklog import write_worklog

VERSION = "3.3.0"


def build_record(adapter, table: str) -> dict:
    """按主程序口径完整统计一张表（核验模块回补/重算时也复用这里）。"""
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


def run(adapter=None, log_dir: str | Path | None = None, max_rounds: int = 3,
        verbose: bool = True, mode: str = "正式统计", excel: bool = True,
        output_dir: str | Path | None = None, selector: TableSelector | None = None) -> dict:
    """
    执行一次完整统计 + 核验 + 导出 + 日志。

    adapter：可注入适配层（测试用 SQLite 替身），默认按 config.ini 连 MySQL
    excel：False 时跳过 Excel（自测用，跑得快）
    selector：表范围筛选（v3.3）。None 表示全库；给了就只统计命中的表，
              核验模块同步采用同一范围，不会把被排除的表误判为漏表。
    """
    started_at = datetime.now()
    ensure_dirs()
    out_dir = Path(output_dir) if output_dir else OUTPUT_DIR
    selector = selector or TableSelector()

    own_adapter = adapter is None
    if own_adapter:
        adapter = MySQLAdapter().connect()

    def say(msg: str = "") -> None:
        if verbose:
            print(msg)

    env = adapter.describe()
    say("=" * 72)
    say(f"SQLCheck v{VERSION} 数据库数据量 & 附件统计（含核验模块）")
    say(f"目标：{env.get('主机', '-')}:{env.get('端口', '-')} / {env.get('库名', '-')}")
    say("=" * 72)

    # ---------- 先定范围：库内全部表 → 本次参与统计的表 ----------
    raw_tables = list(adapter.list_tables())
    tables, excluded = selector.apply(raw_tables)
    scope = selector.to_dict(len(raw_tables), len(tables), excluded)

    say(f"统计范围：{scope['范围说明']}　（来源：{selector.source}）")
    for line in selector.rule_lines():
        say(f"  · {line}")

    missing_requested = selector.requested_missing(raw_tables)
    if missing_requested:
        say(f"  ！ 以下指定表名在库中不存在，未能统计：{'、'.join(missing_requested)}")
    if excluded and len(excluded) <= 10:
        for item in excluded:
            say(f"  - 不统计 {item['table']}（{item['reason']}）")
    elif excluded:
        head = "、".join(x["table"] for x in excluded[:8])
        say(f"  - 另有 {len(excluded)} 张表不参与统计：{head} …")

    if not raw_tables:
        say("当前数据库没有找到任何表。")
        if own_adapter:
            adapter.close()
        return {"ok": False, "reason": "empty_database", "scope": scope}

    if not tables:
        say("\n筛选后没有任何表命中，本次不产生统计结果。")
        say("请检查表名/前缀是否写错；可先用 `python run.py list` 预览筛选结果。")
        if own_adapter:
            adapter.close()
        return {"ok": False, "reason": "empty_scope", "scope": scope,
                "missing_requested": missing_requested}

    # 核验模块自己再独立读一次目录，并按同一范围收窄
    verifier = Verifier(adapter, max_rounds=max_rounds, selector=selector)
    verifier.snapshot_catalog()

    say(f"\n共 {len(tables)} 张表，开始逐表统计（每张表统计完立即由核验模块复算）…\n")

    records, errors = [], []
    for idx, table in enumerate(tables, start=1):
        try:
            rec = build_record(adapter, table)
            records.append(rec)
            # ---- 主程序统计完一张表，核验模块同时计数并分类 ----
            v_rows = verifier.observe(table, rec["rows"], rec["role"])
            flag = "OK" if v_rows == rec["rows"] else f"差异 {rec['rows']} vs {v_rows}"
            say(f"[{idx}/{len(tables)}] {table}  ->  {rec['rows']} 条  | 核验 {flag}")
        except Exception as exc:
            errors.append((table, str(exc)))
            verifier.observe_failure(table, str(exc))
            say(f"[{idx}/{len(tables)}] {table}  ->  统计失败：{exc}")

    # ---- 汇总核验、比对总数、必要时重算 ----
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
    say(f"统计范围：{scope['范围说明']}")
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

    # ---------------- 导出 CSV / Excel ----------------
    csv_paths = export_csv(
        final_records, result, role_rows, role_count, total_all, attach_total,
        table_csv=out_dir / TABLE_CSV.name, summary_csv=out_dir / SUMMARY_CSV.name,
        scope=scope,
    )
    xlsx_path = None
    if excel:
        xlsx_path = export_excel(
            final_records, result, role_rows, role_count,
            total_all, attach_total, env.get("库名", "database"), output_dir=out_dir,
            scope=scope,
        )

    # ---------------- 只读校验结论（核心红线） ----------------
    audit = adapter.auditor.describe()
    say("\n" + "-" * 72)
    if audit["是否全部只读"]:
        verbs = "、".join(f"{k} {v}" for k, v in audit["语句类型分布"].items()) or "无"
        say(f"只读校验：通过。本次执行 {audit['语句总数']} 条 SQL（{verbs}），"
            f"未对数据库做任何修改。")
    else:
        say(f"只读校验：异常！有 {audit['被拦截语句数']} 条非只读语句被拦截，"
            f"未下发到数据库，请检查代码。")

    # ---------------- 工作日志（每次必生成） ----------------
    artifacts = [str(p) for p in csv_paths] + ([str(xlsx_path)] if xlsx_path else [])
    log_path = write_worklog(
        {
            "tool_version": VERSION,
            "started_at": started_at,
            "finished_at": datetime.now(),
            "env": env,
            "table_count": len(final_records),
            "role_rows": role_rows,
            "role_count": role_count,
            "total_all": total_all,
            "attach_total": attach_total,
            "verify": result,
            "errors": errors,
            "artifacts": artifacts,
            "mode": mode,
            "log_dir": str(log_dir or WORKLOG_DIR),
            "audit": audit,
            "scope": scope,
            "missing_requested": missing_requested,
        }
    )

    say("-" * 72)
    say(f"明细 CSV：{csv_paths[0]}")
    say(f"汇总 CSV：{csv_paths[1]}")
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
        "audit": audit,
        "scope": scope,
        "missing_requested": missing_requested,
    }
