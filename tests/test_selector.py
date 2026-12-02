# -*- coding: utf-8 -*-
"""
tests/test_selector.py —— 表范围筛选功能测试（v3.3）
================================================================
跑法（项目根目录）：
    python run.py filtertest
    python tests/test_selector.py      # 等价

测什么（F1–F8 组）：
    F1 全库基线        不设筛选，结果必须与 v3.2 完全一致（13 表 / 455 条 / 18 附件）
    F2 前缀包含        只统计 imp_ 开头：8 表 / 401 条 / 18 附件
    F3 包含 + 排除     前缀 imp_ 再排除 workflow_log：7 表 / 201 条
    F4 单表            只统计 order：1 表 / 7 条
    F5 批量表名        3 张表名混写：3 表 / 42 条
    F6 前缀排除        排除 imp_ / sys_ / gen_：5 表 / 54 条
    F7 表名排除        排除 order、客户档案：11 表 / 413 条
    F8 空范围          点名一张不存在的表：必须明确报「没有表命中」，不能输出 0 条当结果

另有两组横向检查：
    F9  筛选是否会影响核验（不能把主动排除的表误判成漏表）
    F10 筛选流程是否仍然只读（全部 SQL 均为 SELECT）

全部使用 SQLite 内存库替身，**不连接任何真实数据库**。
"""

from __future__ import annotations

import csv
import os
import sys
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sqlcheck.selector import TableSelector, parse_names  # noqa: E402
from sqlcheck.stats import VERSION, run  # noqa: E402

from fake_db import EXPECTED_TOTALS, build_complex_schema  # noqa: E402

LOG_DIR = os.path.join(BASE_DIR, "工作日志", "筛选测试记录")
REPORT = os.path.join(BASE_DIR, "tests", "筛选测试报告.md")
SUMMARY_CSV = os.path.join(BASE_DIR, "output", "summary.csv")

RESULTS = []


def check(group: str, desc: str, cond: bool, actual, expect) -> None:
    RESULTS.append({"group": group, "desc": desc, "expect": str(expect),
                    "actual": str(actual), "pass": bool(cond)})
    print(f"  [{'PASS' if cond else 'FAIL'}] {group} {desc}  期望={expect}  实际={actual}")


def _run(name: str, selector: TableSelector, **kwargs):
    db = build_complex_schema(name)
    try:
        return run(adapter=db, log_dir=LOG_DIR, verbose=False, excel=False,
                   mode=f"自测-{name}", selector=selector, **kwargs)
    finally:
        db.close()


# ---------------------------------------------------------------- F1
def f1_all() -> None:
    print("\nF1 全库基线（不设筛选）")
    s = _run("筛选_全库", TableSelector())
    check("F1", "核验结论", s["passed"], s["verify"].verdict, "通过")
    check("F1", "表数量", s["table_count"] == EXPECTED_TOTALS["table_count"],
          s["table_count"], EXPECTED_TOTALS["table_count"])
    check("F1", "数据总条数", s["total_all"] == EXPECTED_TOTALS["total_rows"],
          s["total_all"], EXPECTED_TOTALS["total_rows"])
    check("F1", "附件总数量", s["attach_total"] == EXPECTED_TOTALS["attach_rows"],
          s["attach_total"], EXPECTED_TOTALS["attach_rows"])
    check("F1", "范围标记为全库", s["scope"]["是否全库"] is True,
          s["scope"]["是否全库"], True)


# ---------------------------------------------------------------- F2
def f2_prefix() -> None:
    print("\nF2 前缀包含（只统计 imp_ 开头的表）")
    sel = TableSelector(prefixes=("imp_",), source="命令行参数")
    s = _run("筛选_前缀", sel)
    check("F2", "表数量", s["table_count"] == 8, s["table_count"], 8)
    check("F2", "数据总条数", s["total_all"] == 401, s["total_all"], 401)
    check("F2", "附件总数量", s["attach_total"] == 18, s["attach_total"], 18)
    check("F2", "核验通过", s["passed"], s["verify"].verdict, "通过")
    check("F2", "核验侧目录同步收窄", s["verify"].catalog_size == 8,
          s["verify"].catalog_size, 8)
    check("F2", "未把被排除的表判成漏表", len(s["verify"].missing) == 0,
          s["verify"].missing, [])
    check("F2", "未参与表数", s["scope"]["未参与表数"] == 5,
          s["scope"]["未参与表数"], 5)


# ---------------------------------------------------------------- F3
def f3_prefix_and_exclude() -> None:
    print("\nF3 包含 + 排除（imp_ 前缀，再去掉 workflow_log）")
    sel = TableSelector(prefixes=("imp_",),
                        exclude_tables=("imp_anquan_jiancha_workflow_log",),
                        source="命令行参数")
    s = _run("筛选_含排", sel)
    check("F3", "表数量", s["table_count"] == 7, s["table_count"], 7)
    check("F3", "数据总条数", s["total_all"] == 201, s["total_all"], 201)
    check("F3", "核验通过", s["passed"], s["verify"].verdict, "通过")
    check("F3", "排除项有原因留痕",
          any(d["table"] == "imp_anquan_jiancha_workflow_log" for d in s["scope"]["未参与表"]),
          "有", "有")


# ---------------------------------------------------------------- F4
def f4_single_table() -> None:
    print("\nF4 单表（只统计 order）")
    s = _run("筛选_单表", TableSelector(tables=("order",), source="命令行参数"))
    check("F4", "表数量", s["table_count"] == 1, s["table_count"], 1)
    check("F4", "数据总条数", s["total_all"] == 7, s["total_all"], 7)
    check("F4", "核验通过", s["passed"], s["verify"].verdict, "通过")


# ---------------------------------------------------------------- F5
def f5_batch_tables() -> None:
    print("\nF5 批量表名（order、客户档案、imp_kongbiao_file 混写）")
    sel = TableSelector(tables=("order,客户档案", "imp_kongbiao_file"), source="命令行参数")
    s = _run("筛选_批量", sel)
    check("F5", "表数量", s["table_count"] == 3, s["table_count"], 3)
    check("F5", "数据总条数", s["total_all"] == 42, s["total_all"], 42)
    check("F5", "附件总数量（空附件表计入 0）", s["attach_total"] == 0,
          s["attach_total"], 0)
    check("F5", "核验通过", s["passed"], s["verify"].verdict, "通过")


# ---------------------------------------------------------------- F6/F7
def f6_exclude_prefix() -> None:
    print("\nF6 前缀排除（排除 imp_、sys_、gen_）")
    sel = TableSelector(exclude_prefixes=("imp_", "sys_", "gen_"), source="命令行参数")
    s = _run("筛选_排前缀", sel)
    check("F6", "表数量", s["table_count"] == 5, s["table_count"], 5)
    check("F6", "数据总条数", s["total_all"] == 54, s["total_all"], 54)
    check("F6", "附件总数量", s["attach_total"] == 0, s["attach_total"], 0)
    check("F6", "核验通过", s["passed"], s["verify"].verdict, "通过")


def f7_exclude_table() -> None:
    print("\nF7 表名排除（排除 order、客户档案）")
    sel = TableSelector(exclude_tables=("order,客户档案",), source="命令行参数")
    s = _run("筛选_排表", sel)
    check("F7", "表数量", s["table_count"] == 11, s["table_count"], 11)
    check("F7", "数据总条数", s["total_all"] == 413, s["total_all"], 413)
    check("F7", "核验通过", s["passed"], s["verify"].verdict, "通过")


# ---------------------------------------------------------------- F8
def f8_empty_scope() -> None:
    print("\nF8 空范围（点名一张不存在的表）")
    s = _run("筛选_空", TableSelector(tables=("这张表不存在",), source="命令行参数"))
    check("F8", "明确判失败", s["ok"] is False, s["ok"], False)
    check("F8", "原因是空范围", s.get("reason") == "empty_scope",
          s.get("reason"), "empty_scope")
    check("F8", "提示不存在的表名", s.get("missing_requested") == ["这张表不存在"],
          s.get("missing_requested"), ["这张表不存在"])


# ---------------------------------------------------------------- F9 解析
def f9_parse_and_case() -> None:
    print("\nF9 批量写法解析 + 大小写不敏感")
    check("F9", "中英文逗号/空格都能拆",
          parse_names(["a,b，c d;e"]) == ("a", "b", "c", "d", "e"),
          parse_names(["a,b，c d;e"]), ("a", "b", "c", "d", "e"))
    sel = TableSelector(prefixes=("IMP_",), source="命令行参数")
    s = _run("筛选_大写", sel)
    check("F9", "大写前缀同样命中 8 张", s["table_count"] == 8, s["table_count"], 8)
    check("F9", "大写前缀条数一致", s["total_all"] == 401, s["total_all"], 401)


# ---------------------------------------------------------------- F10 只读 + 留痕
def f10_readonly_and_trace() -> None:
    print("\nF10 筛选流程仍然只读 + 报表/日志留痕")
    sel = TableSelector(prefixes=("imp_",), source="命令行参数")
    s = _run("筛选_留痕", sel)
    audit = s["audit"]
    check("F10", "全部 SQL 均为 SELECT", audit["是否全部只读"] is True,
          audit["是否全部只读"], True)
    check("F10", "被拦截语句为 0", audit["被拦截语句数"] == 0,
          audit["被拦截语句数"], 0)

    with open(s["worklog"], "r", encoding="utf-8") as f:
        log = f.read()
    check("F10", "日志含统计范围章节", "## 二、统计范围与筛选" in log, "有", "有")
    check("F10", "日志写明部分表统计", "部分表统计" in log, "有", "有")
    check("F10", "日志列出未参与的表", "未参与统计的表及原因" in log, "有", "有")

    with open(SUMMARY_CSV, "r", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    check("F10", "汇总 CSV 第一行是统计范围",
          rows[1][0] == "统计范围", rows[1][0], "统计范围")


# ---------------------------------------------------------------- 报告
def write_report(total: int, passed: int) -> None:
    lines = [
        "# 表范围筛选功能测试报告（v3.3）\n",
        f"- 测试时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 工具版本：v{VERSION}",
        f"- 测试方式：SQLite 内存库替身（13 张表 / 455 条 / 18 个附件），"
        f"**未连接任何真实数据库**",
        f"- 用例总数：{total}　通过：{passed}　失败：{total - passed}\n",
        "## 用例明细\n",
        "| 组 | 检查项 | 期望 | 实际 | 结论 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in RESULTS:
        lines.append(
            f"| {r['group']} | {r['desc']} | {r['expect']} | {r['actual']} | "
            f"{'通过' if r['pass'] else '**失败**'} |"
        )

    lines.append("\n## 覆盖的筛选能力\n")
    for item in [
        "指定单表：`--table order`",
        "批量表名：`--tables \"order,客户档案\"`",
        "前缀包含：`--prefix imp_`",
        "前缀排除：`--exclude-prefix sys_,gen_`",
        "表名排除：`--exclude-tables \"order,客户档案\"`",
        "组合使用：包含 + 排除同时生效，排除优先",
        "空范围保护：一张表都没命中时明确报错，不输出 0 条当结果",
        "核验范围同步：被主动排除的表不会被误判为「漏表」",
    ]:
        lines.append(f"- {item}")

    lines.append("\n## 结论\n")
    if passed == total:
        lines.append(
            f"全部 {total} 项通过：三种包含方式（单表 / 批量 / 前缀）与两种排除方式"
            "（表名 / 前缀）均可正确收窄统计范围；收窄后核验模块仍在同一范围内完成复算，"
            "既不误报漏表，也保持全程只读。"
        )
    else:
        lines.append(f"有 {total - passed} 项未通过，需修复后再发布。")

    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main() -> int:
    print("=" * 72)
    print(f"SQLCheck v{VERSION} 表范围筛选测试（模拟数据，不连真实库）")
    print("=" * 72)

    f1_all()
    f2_prefix()
    f3_prefix_and_exclude()
    f4_single_table()
    f5_batch_tables()
    f6_exclude_prefix()
    f7_exclude_table()
    f8_empty_scope()
    f9_parse_and_case()
    f10_readonly_and_trace()

    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r["pass"])
    write_report(total, passed)

    print("\n" + "=" * 72)
    print(f"筛选测试结果：{passed}/{total} 项通过")
    print(f"测试报告：{REPORT}")
    print("=" * 72)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
