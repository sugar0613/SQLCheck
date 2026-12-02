# -*- coding: utf-8 -*-
"""
tests/run_selftest.py —— 核验模块自测（构造复杂假数据 + 定点故障注入）
================================================================
跑法（在项目根目录）：
    python tests/run_selftest.py

七个场景，覆盖「能抓错」和「不误报」两类：
    S1 正常库            期望：通过，条数与附件数完全对得上
    S2 少算一条          期望：发现条数不一致 -> 重算 -> 通过
    S3 主程序漏表        期望：发现遗漏 -> 补算 -> 重算 -> 通过
    S4 某表持续报错      期望：多轮重算仍失败 -> 判「未通过」并明确报错
    S5 核验侧持续报错    期望：判「未通过」（不能拿半套数据当通过）
    S6 重复统计          期望：识别重复表 -> 判「未通过」
    S7 分类判错          期望：识别分类不一致 -> 判「未通过」

所有数据都来自 SQLite 内存库替身，全程不连接任何真实业务数据库。
"""

from __future__ import annotations

import os
import sys
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sqlcheck.dbcore import classify  # noqa: E402
from sqlcheck.stats import VERSION, run  # noqa: E402
from sqlcheck.verifier import Verifier  # noqa: E402

from fake_db import EXPECTED_TOTALS, FlakyAdapter, build_complex_schema  # noqa: E402

LOG_DIR = os.path.join(BASE_DIR, "工作日志", "自测记录")
REPORT = os.path.join(BASE_DIR, "tests", "自测报告.md")

RESULTS = []


def check(scenario: str, desc: str, cond: bool, actual: str, expect: str) -> None:
    RESULTS.append(
        {"scenario": scenario, "desc": desc, "expect": expect,
         "actual": actual, "pass": bool(cond)}
    )
    mark = "PASS" if cond else "FAIL"
    print(f"  [{mark}] {scenario} {desc}  期望={expect}  实际={actual}")


# ---------------------------------------------------------------- 场景 S1
def s1_normal() -> None:
    print("\nS1 正常复杂库（13 张表：保留字/中文名/带空格/0行/80列宽表/3张附件表）")
    db = build_complex_schema("自测库_正常")
    summary = run(adapter=db, log_dir=LOG_DIR, verbose=False,
                           mode="自测-S1 正常库", excel=False)
    check("S1", "核验结论", summary["passed"], summary["verify"].verdict, "通过")
    check("S1", "表数量", summary["table_count"] == EXPECTED_TOTALS["table_count"],
          summary["table_count"], EXPECTED_TOTALS["table_count"])
    check("S1", "数据总条数", summary["total_all"] == EXPECTED_TOTALS["total_rows"],
          summary["total_all"], EXPECTED_TOTALS["total_rows"])
    check("S1", "附件总数量", summary["attach_total"] == EXPECTED_TOTALS["attach_rows"],
          summary["attach_total"], EXPECTED_TOTALS["attach_rows"])
    check("S1", "核验轮次（首轮即一致）", summary["verify"].rounds == 1,
          summary["verify"].rounds, 1)
    check("S1", "差异条目", len(summary["verify"].issues) == 0,
          len(summary["verify"].issues), 0)
    db.close()


# ---------------------------------------------------------------- 场景 S2
def s2_wrong_count() -> None:
    print("\nS2 少算一条（order 表首次 COUNT 少 1，模拟统计抖动）")
    inner = build_complex_schema("自测库_少算")
    db = FlakyAdapter(inner, strict_faults={"order": ["minus1"]})
    summary = run(adapter=db, log_dir=LOG_DIR, verbose=False,
                           mode="自测-S2 少算一条", excel=False)
    v = summary["verify"]
    check("S2", "核验发现不一致", any(m["table"] == "order" for m in v.mismatches)
          or any(i.kind == "count_mismatch" for i in v.history_issues), True, True)
    check("S2", "重算后通过", summary["passed"], v.verdict, "通过")
    check("S2", "重算轮次", v.rounds >= 2, v.rounds, ">=2")
    check("S2", "修正后总条数", summary["total_all"] == EXPECTED_TOTALS["total_rows"],
          summary["total_all"], EXPECTED_TOTALS["total_rows"])
    inner.close()


# ---------------------------------------------------------------- 场景 S3
def s3_missing_table() -> None:
    print("\nS3 主程序漏表（客户档案 统计时报错，主程序直接跳过该表）")
    inner = build_complex_schema("自测库_漏表")
    db = FlakyAdapter(inner, strict_faults={"客户档案": ["error"]})
    summary = run(adapter=db, log_dir=LOG_DIR, verbose=False,
                           mode="自测-S3 漏表", excel=False)
    v = summary["verify"]
    check("S3", "识别遗漏表", "客户档案" in v.omission_tables, v.omission_tables, "含 客户档案")
    check("S3", "遗漏数据量被计入", v.omitted_rows == 35, v.omitted_rows, 35)
    check("S3", "补算后通过", summary["passed"], v.verdict, "通过")
    check("S3", "补算后总条数", summary["total_all"] == EXPECTED_TOTALS["total_rows"],
          summary["total_all"], EXPECTED_TOTALS["total_rows"])
    check("S3", "补算后表数量", summary["table_count"] == EXPECTED_TOTALS["table_count"],
          summary["table_count"], EXPECTED_TOTALS["table_count"])
    inner.close()


# ---------------------------------------------------------------- 场景 S4
def s4_persistent_failure() -> None:
    print("\nS4 某表持续报错（order 每次都统计失败，重算也救不回来）")
    inner = build_complex_schema("自测库_持续失败")
    db = FlakyAdapter(inner, strict_faults={"order": ["error"] * 8})
    summary = run(adapter=db, log_dir=LOG_DIR, max_rounds=3, verbose=False,
                           mode="自测-S4 持续失败", excel=False)
    v = summary["verify"]
    check("S4", "判定未通过", not summary["passed"], v.verdict, "未通过")
    check("S4", "轮次用尽", v.rounds == 3, v.rounds, 3)
    check("S4", "遗漏表清单", "order" in v.missing, v.missing, "含 order")
    check("S4", "未把错数当结论", summary["total_all"] != EXPECTED_TOTALS["total_rows"],
          summary["total_all"], f"!= {EXPECTED_TOTALS['total_rows']}")
    inner.close()


# ---------------------------------------------------------------- 场景 S5
def s5_verify_side_failure() -> None:
    print("\nS5 核验侧持续报错（group_info 复算一直失败）")
    inner = build_complex_schema("自测库_核验失败")
    db = FlakyAdapter(inner, deep_faults={"group_info": ["error"] * 8})
    summary = run(adapter=db, log_dir=LOG_DIR, max_rounds=2, verbose=False,
                           mode="自测-S5 核验侧失败", excel=False)
    v = summary["verify"]
    check("S5", "半套数据不算通过", not summary["passed"], v.verdict, "未通过")
    inner.close()


# ---------------------------------------------------------------- 场景 S6/S7
def _prepared(inner):
    """手工跑一遍主流程，拿到干净的 verifier + records，用来做定向测试。"""
    v = Verifier(inner, max_rounds=2)
    v.snapshot_catalog()
    records = []
    for t in inner.list_tables():
        role = classify(t)
        rows = inner.count_strict(t)
        records.append({"table": t, "role": role, "rows": rows})
        v.observe(t, rows, role)
    return v, records


def s6_duplicate() -> None:
    print("\nS6 重复统计（同一张表被算了两次）")
    inner = build_complex_schema("自测库_重复")
    v, records = _prepared(inner)
    dup = list(records) + [dict(records[0])]
    res = v.finalize(dup)
    check("S6", "识别重复表", len(res.duplicates) >= 1, len(res.duplicates), ">=1")
    check("S6", "判定未通过", not res.passed, res.verdict, "未通过")
    inner.close()


def s7_role_mismatch() -> None:
    print("\nS7 分类判错（附件表被记成业务表）")
    inner = build_complex_schema("自测库_分类错")
    v, records = _prepared(inner)
    for r in records:
        if r["table"] == "imp_hengguanli_file":
            r["role"] = "biz"
    res = v.finalize(records)
    check("S7", "识别分类不一致", len(res.role_mismatches) >= 1,
          len(res.role_mismatches), ">=1")
    check("S7", "判定未通过", not res.passed, res.verdict, "未通过")
    inner.close()


# ---------------------------------------------------------------- 报告
def write_report(total: int, passed: int) -> None:
    lines = [
        "# 核验模块自测报告\n",
        f"- 测试时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 测试方式：SQLite 内存库替身 + 定点故障注入（**未连接任何真实业务数据库**）",
        f"- 用例总数：{total}　通过：{passed}　失败：{total - passed}\n",
        "## 用例明细\n",
        "| 场景 | 检查项 | 期望 | 实际 | 结论 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in RESULTS:
        lines.append(
            f"| {r['scenario']} | {r['desc']} | {r['expect']} | {r['actual']} | "
            f"{'通过' if r['pass'] else '**失败**'} |"
        )

    lines.append("\n## 数据构造说明\n")
    lines.append(
        "自测库共 13 张表、455 条数据、18 个附件记录，刻意包含这些容易踩坑的结构：\n"
    )
    for item in [
        "保留字表名 `order`、`group_info`",
        "中文表名 `客户档案`、带空格表名 `旧 数据 备份`",
        "超长表名 `imp_fangan_shenpi_luowen_2024_niandu_zhongqi_jiancha_jieguo`",
        "0 行空表 `group_info`、`imp_kongbiao_file`",
        "80 列宽表 `imp_kuozhan_ziduan_biao`",
        "3 张附件表（`_file`）、1 张明细表（`_detail`）、2 张日志表（`_workflow_log`）",
        "名字同时含 file 与 log 的 `mixed_file_log`（按口径应判为日志表）",
    ]:
        lines.append(f"- {item}")

    lines.append("\n## 结论\n")
    if passed == total:
        lines.append(
            f"全部 {total} 项检查通过：核验模块能发现少算、漏表、重复、分类错四类问题，"
            "并能在重算轮内自动修正；修不回来的场景会明确判「未通过」而不是输出错数。"
        )
    else:
        lines.append(f"有 {total - passed} 项未通过，需先修复再上线。")

    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main() -> int:
    print("=" * 72)
    print("SQLCheck v%s 核验模块自测（模拟数据，不连真实库）" % VERSION)
    print("=" * 72)

    s1_normal()
    s2_wrong_count()
    s3_missing_table()
    s4_persistent_failure()
    s5_verify_side_failure()
    s6_duplicate()
    s7_role_mismatch()

    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r["pass"])
    write_report(total, passed)

    print("\n" + "=" * 72)
    print(f"自测结果：{passed}/{total} 项通过")
    print(f"自测报告：{REPORT}")
    print(f"过程日志：{LOG_DIR}")
    print("=" * 72)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
