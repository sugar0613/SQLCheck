# -*- coding: utf-8 -*-
"""
exporters —— 报表导出（CSV / Excel）
================================================================
只做“把统计结果写成文件”这一件事，方便单独改格式而不动统计逻辑。

CSV：table_stats.csv（每表明细）、summary.csv（汇总）
Excel：{库名}_数据统计结果_{时间戳}.xlsx
        工作表：明细统计 / 汇总结果 / 核验差异
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from .dbcore import ROLE_LABELS
from .paths import OUTPUT_DIR, SUMMARY_CSV, TABLE_CSV


def _layout_label(record: dict, mode: str) -> str:
    """给明细表说明这张附件表是按什么方式数的。"""
    if mode == "row":
        return "按行（旧口径）"
    if record.get("attach_layout") == "row":
        return "按行（标准附件明细表）"
    return "按单元格解析"


def export_csv(final_records, result, role_rows, role_count,
               total_all, attach_total,
               table_csv: Path | str = TABLE_CSV,
               summary_csv: Path | str = SUMMARY_CSV,
               scope: dict | None = None,
               attach_stats: dict | None = None) -> tuple[Path, Path]:
    """导出明细与汇总两张 CSV（明细带核验行数，一眼看出两边是否一致）。"""
    table_csv, summary_csv = Path(table_csv), Path(summary_csv)
    table_csv.parent.mkdir(parents=True, exist_ok=True)
    summary_csv.parent.mkdir(parents=True, exist_ok=True)
    obs = result.observations
    stats = attach_stats or {"files": attach_total, "rows": 0, "multi_rows": 0,
                             "filled": 0, "mode": "row"}

    with open(table_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["序号", "表名", "表类型", "行数", "核验行数", "核验一致",
                         "附件计数方式", "附件文件数", "附件行数", "单行多文件行数",
                         "字段数", "附件字段", "有附件行数"])
        for idx, r in enumerate(final_records, start=1):
            v = (obs.get(r["table"]) or {}).get("rows")
            same = "是" if v == r["rows"] else "否"
            writer.writerow([
                idx, r["table"], ROLE_LABELS[r["role"]], r["rows"],
                v if v is not None else "-", same,
                _layout_label(r, stats.get("mode", "file")) if r["role"] == "attach" else "",
                r.get("attach_files", 0) if r["role"] == "attach" else "",
                r.get("attach_rows", "") if r["role"] == "attach" else "",
                r.get("multi_file_rows", "") if r["role"] == "attach" else "",
                r.get("columns", "-"), r.get("attach_cols", ""), r.get("attach_filled", 0),
            ])

    with open(summary_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["统计项", "数值", "单位"])
        if scope:
            # 范围行放最前面：拿到表先确认这是全库还是子集，避免误当全库口径
            writer.writerow(["统计范围", scope.get("范围说明", "-"), ""])
            writer.writerow(["范围来源", scope.get("来源", "-"), ""])
            writer.writerow(["库内表总数", scope.get("库内表数", "-"), "张"])
            writer.writerow(["参与统计表数", scope.get("参与统计表数", "-"), "张"])
            writer.writerow(["未参与统计表数", scope.get("未参与表数", "-"), "张"])
        writer.writerow(["表总数", len(final_records), "张"])
        writer.writerow(["所有表数据总条数（精确）", total_all, "条"])
        for role in ("biz", "detail", "attach", "log"):
            writer.writerow([f"{ROLE_LABELS[role]}行数", role_rows[role], "条"])
            writer.writerow([f"{ROLE_LABELS[role]}数量", role_count[role], "张"])
        writer.writerow(["附件计数方式",
                         "按单元格文件个数（单行多文件逐个数）" if stats.get("mode") == "file"
                         else "按附件表行数（一行记 1 个）", ""])
        writer.writerow(["按行计数的标准附件明细表数量", stats.get("entity_tables", 0), "张"])
        writer.writerow(["附件总数量（文件个数）", attach_total, "个"])
        writer.writerow(["附件行数合计", stats.get("rows", 0), "行"])
        writer.writerow(["其中单行多文件行数", stats.get("multi_rows", 0), "行"])
        writer.writerow(["有附件行数", stats.get("filled", 0), "行"])
        writer.writerow(["核验结论", result.verdict, ""])
        writer.writerow(["核验轮次", result.rounds, "轮"])
        writer.writerow(["主程序合计", result.main_total, "条"])
        writer.writerow(["核验合计", result.verify_total, "条"])
        writer.writerow(["遗漏表数量", len(result.missing), "张"])
        writer.writerow(["重复表数量", len(result.duplicates), "张"])
        writer.writerow(["不一致表数量", len(result.mismatches), "张"])
        writer.writerow(["附件数不一致表数量", len(result.attach_mismatches), "张"])

    return table_csv, summary_csv


def export_excel(final_records, result, role_rows, role_count,
                 total_all, attach_total, database: str,
                 output_dir: Path | str = OUTPUT_DIR,
                 scope: dict | None = None,
                 attach_stats: dict | None = None) -> Path | None:
    """导出 Excel；未安装 pandas/openpyxl 时返回 None（不影响 CSV）。"""
    try:
        import pandas as pd
    except ImportError:
        print("未安装 pandas/openpyxl，跳过 Excel 导出（CSV 已正常生成）。")
        return None

    stats = attach_stats or {"files": attach_total, "rows": 0, "multi_rows": 0,
                             "filled": 0, "mode": "row"}
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    time_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    xlsx_path = output_dir / f"{database}_数据统计结果_{time_str}.xlsx"

    obs = result.observations
    detail_rows = []
    for idx, r in enumerate(final_records, start=1):
        v = (obs.get(r["table"]) or {}).get("rows")
        is_attach = r["role"] == "attach"
        detail_rows.append({
            "序号": idx,
            "表名": r["table"],
            "表类型": ROLE_LABELS[r["role"]],
            "行数": r["rows"],
            "核验行数": v,
            "核验一致": "是" if v == r["rows"] else "否",
            "附件计数方式": _layout_label(r, stats.get("mode", "file")) if is_attach else "",
            "附件文件数": r.get("attach_files", 0) if is_attach else None,
            "附件行数": r.get("attach_rows") if is_attach else None,
            "单行多文件行数": r.get("multi_file_rows") if is_attach else None,
            "字段数": r.get("columns", "-"),
            "附件字段": r.get("attach_cols", ""),
            "有附件行数": r.get("attach_filled", 0),
        })

    summary_rows = []
    if scope:
        summary_rows += [
            {"统计项": "统计范围", "数值": scope.get("范围说明", "-"), "单位": "-"},
            {"统计项": "范围来源", "数值": scope.get("来源", "-"), "单位": "-"},
            {"统计项": "库内表总数", "数值": scope.get("库内表数", "-"), "单位": "张"},
            {"统计项": "参与统计表数", "数值": scope.get("参与统计表数", "-"), "单位": "张"},
            {"统计项": "未参与统计表数", "数值": scope.get("未参与表数", "-"), "单位": "张"},
        ]
    summary_rows += [
        {"统计项": "表总数", "数值": len(final_records), "单位": "张"},
        {"统计项": "所有表数据总条数（精确）", "数值": total_all, "单位": "条"},
        {"统计项": "附件计数方式",
         "数值": "按单元格文件个数（单行多文件逐个数）" if stats.get("mode") == "file"
                  else "按附件表行数（一行记 1 个）", "单位": ""},
        {"统计项": "附件总数量（文件个数）", "数值": attach_total, "单位": "个"},
        {"统计项": "按行计数的标准附件明细表数量", "数值": stats.get("entity_tables", 0), "单位": "张"},
        {"统计项": "附件行数合计", "数值": stats.get("rows", 0), "单位": "行"},
        {"统计项": "其中单行多文件行数", "数值": stats.get("multi_rows", 0), "单位": "行"},
        {"统计项": "有附件行数", "数值": stats.get("filled", 0), "单位": "行"},
        {"统计项": "核验结论", "数值": result.verdict, "单位": ""},
        {"统计项": "核验轮次", "数值": result.rounds, "单位": "轮"},
        {"统计项": "主程序合计条数", "数值": result.main_total, "单位": "条"},
        {"统计项": "核验合计条数（含遗漏补算）", "数值": result.verify_total, "单位": "条"},
        {"统计项": "遗漏表数量", "数值": len(result.missing), "单位": "张"},
        {"统计项": "重复表数量", "数值": len(result.duplicates), "单位": "张"},
        {"统计项": "条数不一致表数量", "数值": len(result.mismatches), "单位": "张"},
        {"统计项": "附件数不一致表数量", "数值": len(result.attach_mismatches), "单位": "张"},
    ]
    for role in ("biz", "detail", "attach", "log"):
        summary_rows.append({"统计项": f"{ROLE_LABELS[role]}行数", "数值": role_rows[role], "单位": "条"})
        summary_rows.append({"统计项": f"{ROLE_LABELS[role]}数量", "数值": role_count[role], "单位": "张"})

    issue_rows = [
        {"差异类型": i.kind_label, "表名": i.table, "主程序条数": i.main_rows,
         "核验条数": i.verify_rows, "说明": i.detail}
        for i in result.issues
    ] or [{"差异类型": "无", "表名": "-", "主程序条数": "", "核验条数": "",
           "说明": "无差异，两侧完全一致"}]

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
