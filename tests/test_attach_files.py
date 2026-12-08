# -*- coding: utf-8 -*-
"""
tests/test_attach_files.py —— 单行多文件（附件数口径）测试（v3.4）
================================================================
跑法（项目根目录）：
    python run.py attachtest
    python tests/test_attach_files.py      # 等价

为什么测这个：
    v3.3 及以前，「附件总数量」= `_file` 表的行数合计，一行记 1 个。
    如果业务表把多个文件塞进一行的同一个字段（逗号分隔、JSON 数组…），
    或者一个文件在两列里分别存名字和地址，这个数就会系统性偏小/偏大。

测什么（G1–G9 组）：
    G1 单列多文件      逗号 3 个 / 单值 1 个 / 空值 0 个 / JSON 2 个 / 分号 2 个 /
                       分号+竖线混用 3 个 / 空串 0 个 / 中文文件名 1 个 → 共 12 个
    G2 双列同一文件    file_name 与 file_url 各 2 个 → 只算 2 个，不翻倍
    G3 合计            两张表 + 一张空表 → 15 个文件 / 11 行 / 5 行单行多文件
    G4 老口径对照      attach_mode="row" → 11 个（证明差异确实存在，不是巧合）
    G5 核验通过        附件数两边一致，attach_mismatches 为空
    G6 核验能抓错      人为把某表附件数改大 → 必须报「附件数不一致」且不通过
    G7 重算能修好      同一场景给 2 轮 → 第 2 轮修复并通过，差异进历史记录
    G8 只读            全程 SQL 均为 SELECT，无写操作
    G9 解析边界        分隔符 / JSON / 空白 / 占位值等逐条对照，且主程序与核验
                       两份独立实现结果一致

全部使用 SQLite 内存库替身，**不连接任何真实数据库**。
"""

from __future__ import annotations

import csv
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sqlcheck.dbcore import count_files_in_cell, count_files_independent  # noqa: E402
from sqlcheck.stats import VERSION, build_record, run  # noqa: E402
from sqlcheck.verifier import Verifier  # noqa: E402

from fake_db import (  # noqa: E402
    MULTI_FILE_EXPECTED,
    build_file_entity_schema,
    build_multi_file_schema,
)

LOG_DIR = os.path.join(BASE_DIR, "工作日志", "附件测试记录")
REPORT = os.path.join(BASE_DIR, "tests", "附件多文件测试报告.md")
SUMMARY_CSV = os.path.join(BASE_DIR, "output", "summary.csv")
TABLE_CSV = os.path.join(BASE_DIR, "output", "table_stats.csv")

RESULTS = []


def check(group: str, desc: str, cond: bool, actual, expect) -> None:
    RESULTS.append({"group": group, "desc": desc, "expect": str(expect),
                    "actual": str(actual), "pass": bool(cond)})
    print(f"  [{'PASS' if cond else 'FAIL'}] {group} {desc}  期望={expect}  实际={actual}")


def _run(name: str, **kwargs):
    db = build_multi_file_schema(name)
    try:
        return run(adapter=db, log_dir=LOG_DIR, verbose=False, excel=False,
                   mode=f"自测-{name}", **kwargs)
    finally:
        db.close()


def _records(db) -> list:
    return [build_record(db, t) for t in db.list_tables()]


# ---------------------------------------------------------------- G1
def g1_single_column() -> None:
    print("\nG1 单列多文件（逗号 / JSON / 分号 / 竖线 / 空值）")
    db = build_multi_file_schema("附件_单列")
    try:
        rec = build_record(db, "demo_multi_file")
        exp = MULTI_FILE_EXPECTED["demo_multi_file"]
        check("G1", "文件个数", rec["attach_files"] == exp["files"],
              rec["attach_files"], exp["files"])
        check("G1", "附件行数", rec["attach_rows"] == exp["rows"],
              rec["attach_rows"], exp["rows"])
        check("G1", "有附件行数", rec["attach_filled"] == exp["filled"],
              rec["attach_filled"], exp["filled"])
        check("G1", "单行多文件行数", rec["multi_file_rows"] == exp["multi"],
              rec["multi_file_rows"], exp["multi"])
    finally:
        db.close()


# ---------------------------------------------------------------- G2
def g2_two_columns_same_file() -> None:
    print("\nG2 双列同一文件（file_name + file_url 各存一份）")
    db = build_multi_file_schema("附件_双列")
    try:
        rec = build_record(db, "demo_pair_file")
        exp = MULTI_FILE_EXPECTED["demo_pair_file"]
        check("G2", "文件个数（不因两列翻倍）", rec["attach_files"] == exp["files"],
              rec["attach_files"], exp["files"])
        check("G2", "有附件行数", rec["attach_filled"] == exp["filled"],
              rec["attach_filled"], exp["filled"])
        check("G2", "单行多文件行数", rec["multi_file_rows"] == exp["multi"],
              rec["multi_file_rows"], exp["multi"])
    finally:
        db.close()


# ---------------------------------------------------------------- G3/G4/G5/G8
def g3_totals_and_verify() -> None:
    print("\nG3 合计口径 + G5 核验 + G8 只读")
    s = _run("附件_全库")
    check("G3", "表数量", s["table_count"] == 3, s["table_count"], 3)
    check("G3", "数据总条数", s["total_all"] == 11, s["total_all"], 11)
    check("G3", "附件总数量（文件个数）", s["attach_total"] == 15, s["attach_total"], 15)
    check("G3", "附件行数合计", s["attach_rows"] == 11, s["attach_rows"], 11)
    check("G3", "单行多文件行数合计", s["multi_file_rows"] == 5,
          s["multi_file_rows"], 5)
    check("G3", "空附件表计 0",
          next(r["attach_files"] for r in s["verify"].records
               if r["table"] == "demo_empty_file") == 0, 0, 0)
    check("G5", "核验结论", s["passed"], s["verify"].verdict, "通过")
    check("G5", "附件数不一致表数量", len(s["verify"].attach_mismatches) == 0,
          len(s["verify"].attach_mismatches), 0)
    check("G5", "每张附件表都做了附件核验",
          all(t in s["verify"].attach_observations for t in
              ("demo_multi_file", "demo_pair_file", "demo_empty_file")),
          sorted(s["verify"].attach_observations), "3 张")
    check("G8", "全部只读", s["audit"]["是否全部只读"],
          s["audit"]["语句类型分布"], "仅 SELECT")


def g4_row_mode() -> None:
    print("\nG4 老口径对照（attach_mode=row，一行记 1 个）")
    s = _run("附件_老口径", attach_mode="row")
    check("G4", "老口径附件数=行数", s["attach_total"] == 11, s["attach_total"], 11)
    check("G4", "新口径应为 15（差异 4 个）", 15 - s["attach_total"] == 4,
          15 - s["attach_total"], 4)


# ---------------------------------------------------------------- G6/G7
def _prepare(db):
    """按主流程逐表统计并喂给核验模块，返回（记录, 核验器）。"""
    v = Verifier(db, max_rounds=1, attach_mode="file")
    v.snapshot_catalog()
    recs = []
    for t in db.list_tables():
        rec = build_record(db, t)
        cols = [c for c in rec["attach_cols"].split(",") if c]
        v.observe(t, rec["rows"], rec["role"])
        if rec["role"] == "attach":
            v.observe_attach(t, rec["attach_files"], cols)
        recs.append(rec)
    return recs, v


def g6_detect() -> None:
    print("\nG6 核验能抓到附件数被算错")
    db = build_multi_file_schema("附件_抓错")
    try:
        recs, v = _prepare(db)
        bad = [dict(r) for r in recs]
        for r in bad:
            if r["table"] == "demo_multi_file":
                r["attach_files"] += 1          # 人为多算 1 个
        res = v.finalize(bad, rebuild_record=lambda t: build_record(db, t))
        check("G6", "判为不通过", res.passed is False, res.passed, False)
        check("G6", "报出附件数不一致", len(res.attach_mismatches) == 1,
              len(res.attach_mismatches), 1)
        detail = res.attach_mismatches[0] if res.attach_mismatches else {}
        check("G6", "差异表名正确", detail.get("table") == "demo_multi_file",
              detail.get("table"), "demo_multi_file")
        check("G6", "差异方向正确（主程序多 1）", detail.get("diff") == -1,
              detail.get("diff"), -1)
    finally:
        db.close()


def g7_repair() -> None:
    print("\nG7 重算能修好（给 2 轮）")
    db = build_multi_file_schema("附件_修复")
    try:
        recs, v = _prepare(db)
        v.max_rounds = 2
        bad = [dict(r) for r in recs]
        for r in bad:
            if r["table"] == "demo_multi_file":
                r["attach_files"] += 1
        res = v.finalize(bad, rebuild_record=lambda t: build_record(db, t))
        check("G7", "第 2 轮通过", res.passed, res.verdict, "通过")
        check("G7", "轮次为 2", res.rounds == 2, res.rounds, 2)
        fixed = [i for i in res.history_issues if i.kind == "attach_mismatch"]
        check("G7", "差异留在历史记录里", len(fixed) == 1, len(fixed), 1)
        rec = next(r for r in res.records if r["table"] == "demo_multi_file")
        check("G7", "修复后文件数为 12", rec["attach_files"] == 12,
              rec["attach_files"], 12)
    finally:
        db.close()


# ---------------------------------------------------------------- G9
def g9_parser_edges() -> None:
    print("\nG9 解析边界（主程序与核验两份实现逐条对照）")
    cases = [
        ("a.jpg,b.jpg,c.jpg", 3),
        ("a.jpg", 1),
        ("", 0),
        (None, 0),
        ("   ", 0),
        ("-", 0),
        ("null", 0),
        ("[]", 0),
        ('["p.jpg","q.jpg"]', 2),
        ('["p.jpg", null, ""]', 1),
        ("m.pdf;n.pdf", 2),
        ("a.pdf|b.pdf", 2),
        ("甲.jpg、乙.jpg", 2),
        ("第一行.jpg\n第二行.png", 2),
        ("a.jpg;b.jpg|c.jpg", 3),
        ("a.jpg,,b.jpg", 2),          # 重复分隔符不产生空文件
        ("my file.pdf,a b.jpg", 2),   # 文件名里带空格
        ("1.jpg, 2.jpg ,3.jpg", 3),   # 分隔符两侧带空格
    ]
    bad = [(v, i, j) for v, i, j in
           ((v, count_files_in_cell(v), count_files_independent(v)) for v, _ in cases)
           if i != j]
    check("G9", "两份实现结果完全一致", not bad, bad or "一致", "一致")
    wrong = [(v, count_files_in_cell(v), exp) for v, exp in cases
             if count_files_in_cell(v) != exp]
    check("G9", "18 组边界值全部符合预期", not wrong, wrong or "全部正确", "全部正确")


# ---------------------------------------------------------------- 报表列
def g10_report_columns() -> None:
    print("\nG10 报表留痕（CSV 里有文件数 / 行数 / 多文件行数）")
    _run("附件_报表")
    with open(TABLE_CSV, encoding="utf-8-sig") as f:
        header = next(csv.reader(f))
    for col in ("附件文件数", "附件行数", "单行多文件行数"):
        check("G10", f"明细 CSV 含「{col}」", col in header, header, col)
    with open(SUMMARY_CSV, encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    labels = [r[0] for r in rows]
    check("G10", "汇总 CSV 含「附件总数量（文件个数）」",
          "附件总数量（文件个数）" in labels, labels[:6], "有")
    total = next((r[1] for r in rows if r[0] == "附件总数量（文件个数）"), None)
    check("G10", "汇总行数值为 15", total == "15", total, "15")


def g11_file_entity_table() -> None:
    print("\nG11 标准附件明细表（导入工具生成的结构，一行一个文件）")
    db = build_file_entity_schema("附件_标准结构")
    try:
        rec = build_record(db, "demo_test_file")
        check("G11", "识别为按行计数", rec["attach_layout"] == "row",
              rec["attach_layout"], "row")
        check("G11", "文件数=行数=3（文件名里的逗号不生效）", rec["attach_files"] == 3,
              rec["attach_files"], 3)
        check("G11", "单行多文件行数=0", rec["multi_file_rows"] == 0,
              rec["multi_file_rows"], 0)
        s = run(adapter=db, log_dir=LOG_DIR, verbose=False, excel=False,
                mode="自测-附件_标准结构")
        check("G11", "合计附件数=3", s["attach_total"] == 3, s["attach_total"], 3)
        check("G11", "统计到 1 张标准附件明细表", s["attach_stats"]["entity_tables"] == 1,
              s["attach_stats"]["entity_tables"], 1)
        check("G11", "核验通过且无附件数差异",
              s["passed"] and not s["verify"].attach_mismatches,
              (s["verify"].verdict, len(s["verify"].attach_mismatches)), ("通过", 0))
    finally:
        db.close()


def write_report() -> None:
    passed = sum(1 for r in RESULTS if r["pass"])
    total = len(RESULTS)
    lines = [
        "# 单行多文件（附件数口径）测试报告",
        "",
        f"- 工具版本：v{VERSION}",
        f"- 测试数据：SQLite 内存库替身（未连接任何真实数据库）",
        f"- 结果：**{passed}/{total} 通过**",
        "",
        "| 组 | 检查项 | 期望 | 实际 | 结论 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in RESULTS:
        lines.append(f"| {r['group']} | {r['desc']} | {r['expect']} | {r['actual']} | "
                     f"{'PASS' if r['pass'] else 'FAIL'} |")
    lines += [
        "",
        "## 口径说明",
        "",
        "附件表（表名以 `_file` 结尾）的「文件个数」= 逐行解析附件字段后的文件数之和；"
        "同一行有多个附件字段时取最大值（同一文件的名字和地址不重复计）。"
        "分隔符支持英文/中文逗号、分号、竖线、顿号、换行，以及 JSON 数组。",
        "",
        "老口径（一行记 1 个）可用 `--attach-mode row` 复现，用于与历史数字对照。",
    ]
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main() -> int:
    print("=" * 72)
    print(f"SQLCheck v{VERSION} 单行多文件（附件数）测试（SQLite 替身，不连真实库）")
    print("=" * 72)

    g1_single_column()
    g2_two_columns_same_file()
    g3_totals_and_verify()
    g4_row_mode()
    g6_detect()
    g7_repair()
    g9_parser_edges()
    g10_report_columns()
    g11_file_entity_table()

    write_report()
    passed = sum(1 for r in RESULTS if r["pass"])
    total = len(RESULTS)
    print("\n" + "=" * 72)
    print(f"结果：{passed}/{total} 通过" + ("" if passed == total else "　<<< 有失败项"))
    print(f"报告：{REPORT}")
    print("=" * 72)
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
