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

from .dbcore import (
    ATTACH_COUNT_MODES,
    ROLE_LABELS,
    MySQLAdapter,
    classify,
    count_files_in_cell,
    is_file_entity_table,
    pick_attach_columns,
)
from .exporters import export_csv, export_excel
from .paths import OUTPUT_DIR, SUMMARY_CSV, TABLE_CSV, WORKLOG_DIR, ensure_dirs
from .selector import TableSelector
from .verifier import Verifier
from .worklog import write_worklog

VERSION = "3.4.1"

ATTACH_MODE_LABELS = {
    "file": "按单元格文件个数（单行多文件逐个数）",
    "row": "按附件表行数（一行记 1 个，v3.3 老口径）",
}


def build_record(adapter, table: str, attach_mode: str = "file") -> dict:
    """
    按主程序口径完整统计一张表（核验模块回补/重算时也复用这里）。

    附件表额外统计三个数（v3.4）：
        attach_files   文件个数：逐行把附件字段解析成多个文件后累加
                       同一行有多个附件字段（如 file_name + file_url）时取最大值，
                       避免把"同一个文件的名字和地址"误算成两个文件
        attach_rows    附件行数：该表总行数，作为对照口径
        multi_file_rows 单行多文件的行数：用来判断这张表到底有没有"一行多文件"
    """
    rows = int(adapter.count_strict(table))
    role = classify(table)
    columns = list(adapter.list_columns(table))
    attach_cols = pick_attach_columns(columns) if role == "attach" else []

    attach_files, filled, multi_rows = 0, 0, 0
    layout = "-"
    if attach_cols:
        if is_file_entity_table(columns):
            # 标准附件明细表：一行一条文件记录，直接按行计，不解析文件名
            layout = "row"
            attach_files = rows
            key = next((c for c in ("original_filename", "stored_filename") if c in attach_cols),
                       attach_cols[0])
            filled = int(adapter.count_nonempty(table, key))
        else:
            layout = "cell"
            for row in adapter.iter_rows(table, attach_cols):
                counts = [count_files_in_cell(v) for v in row]
                n = max(counts) if counts else 0
                if n > 0:
                    filled += 1
                if n > 1:
                    multi_rows += 1
                attach_files += n
    if attach_mode == "row":
        attach_files = rows          # 老口径：一行记 1 个，保留用于对照
        layout = "row"

    return {
        "table": table,
        "role": role,
        "rows": rows,
        "columns": len(columns),
        "attach_cols": ",".join(attach_cols),
        "attach_files": attach_files,
        "attach_rows": rows,
        "attach_filled": filled,
        "multi_file_rows": multi_rows,
        "attach_layout": layout,
    }


def run(adapter=None, log_dir: str | Path | None = None, max_rounds: int = 3,
        verbose: bool = True, mode: str = "正式统计", excel: bool = True,
        output_dir: str | Path | None = None, selector: TableSelector | None = None,
        attach_mode: str = "file") -> dict:
    """
    执行一次完整统计 + 核验 + 导出 + 日志。

    adapter：可注入适配层（测试用 SQLite 替身），默认按 config.ini 连 MySQL
    excel：False 时跳过 Excel（自测用，跑得快）
    selector：表范围筛选（v3.3）。None 表示全库；给了就只统计命中的表，
              核验模块同步采用同一范围，不会把被排除的表误判为漏表。
    attach_mode：附件计数口径（v3.4）。
              file（默认）—— 按单元格里的文件个数累加，单行多文件也逐个算；
              row         —— 按附件表行数累加，一行记 1 个（v3.3 老口径）。
    """
    if attach_mode not in ATTACH_COUNT_MODES:
        raise ValueError(f"attach_mode 只能是 {ATTACH_COUNT_MODES}，收到 {attach_mode!r}")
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
    say(f"附件口径：{ATTACH_MODE_LABELS[attach_mode]}")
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
    verifier = Verifier(adapter, max_rounds=max_rounds, selector=selector,
                        attach_mode=attach_mode)
    verifier.snapshot_catalog()

    say(f"\n共 {len(tables)} 张表，开始逐表统计（每张表统计完立即由核验模块复算）…\n")

    records, errors = [], []
    for idx, table in enumerate(tables, start=1):
        try:
            rec = build_record(adapter, table, attach_mode=attach_mode)
            records.append(rec)
            # ---- 主程序统计完一张表，核验模块同时计数并分类 ----
            v_rows = verifier.observe(table, rec["rows"], rec["role"])
            flag = "OK" if v_rows == rec["rows"] else f"差异 {rec['rows']} vs {v_rows}"
            extra_note = ""
            if rec["role"] == "attach":
                cols = [c for c in rec["attach_cols"].split(",") if c]
                v_files = verifier.observe_attach(table, rec["attach_files"], cols)
                files_ok = "OK" if v_files == rec["attach_files"] else f"差异 {rec['attach_files']} vs {v_files}"
                extra_note = f"  | 文件 {rec['attach_files']} 个 / {rec['rows']} 行"
                if rec["multi_file_rows"]:
                    extra_note += f"（{rec['multi_file_rows']} 行单行多文件）"
                extra_note += f" | 附件核验 {files_ok}"
            say(f"[{idx}/{len(tables)}] {table}  ->  {rec['rows']} 条  | 核验 {flag}{extra_note}")
        except Exception as exc:
            errors.append((table, str(exc)))
            verifier.observe_failure(table, str(exc))
            say(f"[{idx}/{len(tables)}] {table}  ->  统计失败：{exc}")

    # ---- 汇总核验、比对总数、必要时重算 ----
    result = verifier.finalize(records, rebuild_record=lambda t: build_record(adapter, t, attach_mode=attach_mode))

    # 通过则用核验后的记录导出，保证导出数字与核验一致
    final_records = result.records if result.passed else records
    final_records = sorted(final_records, key=lambda r: r["table"])

    role_rows = {k: 0 for k in ROLE_LABELS}
    role_count = {k: 0 for k in ROLE_LABELS}
    attach_files_total, attach_rows_total, multi_rows_total, filled_total = 0, 0, 0, 0
    entity_tables = 0
    for r in final_records:
        role_rows[r["role"]] = role_rows.get(r["role"], 0) + int(r["rows"])
        role_count[r["role"]] = role_count.get(r["role"], 0) + 1
        if r["role"] == "attach":
            attach_files_total += int(r.get("attach_files", 0))
            attach_rows_total += int(r.get("attach_rows", r["rows"]))
            multi_rows_total += int(r.get("multi_file_rows", 0))
            filled_total += int(r.get("attach_filled", 0))
            if attach_mode == "file" and r.get("attach_layout") == "row":
                entity_tables += 1
    attach_total = attach_files_total          # 对外仍叫「附件总数量」，v3.4 起是文件个数
    total_all = sum(role_rows.values())
    attach_stats = {
        "files": attach_files_total,
        "rows": attach_rows_total,
        "multi_rows": multi_rows_total,
        "filled": filled_total,
        "mode": attach_mode,
        "entity_tables": entity_tables,
    }

    # ---------------- 控制台汇总 ----------------
    say("\n" + "=" * 72)
    say(f"统计完成：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    say("=" * 72)
    say(f"统计范围：{scope['范围说明']}")
    say(f"表总数：{len(final_records)} 张")
    say(f"【1】数据库数据总条数：{total_all:,}")
    for role in ("biz", "detail", "attach", "log"):
        say(f"      - {ROLE_LABELS[role]}：{role_rows[role]:,} 条（{role_count[role]} 张表）")
    say(f"【2】文件/图片等附件总数量：{attach_total:,} 个")
    say(f"      口径：{ATTACH_MODE_LABELS[attach_mode]}")
    if entity_tables:
        say(f"      其中 {entity_tables} 张是标准附件明细表（一行一个文件，直接按行计）")
    say(f"      附件表共 {attach_rows_total:,} 行，其中 {multi_rows_total:,} 行是「单行多文件」"
        + ("（这部分在 v3.3 老口径下会被少算）" if multi_rows_total and attach_mode == "file" else ""))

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
    if result.attach_mismatches:
        for m in result.attach_mismatches[:6]:
            say(f"  [附件数不一致] {m['table']}：主程序 {m['main']} / 核验 {m['verify']}")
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
        scope=scope, attach_stats=attach_stats,
    )
    xlsx_path = None
    if excel:
        xlsx_path = export_excel(
            final_records, result, role_rows, role_count,
            total_all, attach_total, env.get("库名", "database"), output_dir=out_dir,
            scope=scope, attach_stats=attach_stats,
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
            "attach_stats": attach_stats,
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
        "attach_files": attach_files_total,
        "attach_rows": attach_rows_total,
        "multi_file_rows": multi_rows_total,
        "attach_stats": attach_stats,
        "attach_mode": attach_mode,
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

