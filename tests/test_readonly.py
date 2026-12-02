# -*- coding: utf-8 -*-
"""
tests/test_readonly.py —— 只读红线测试
================================================================
要证明的事：这个工具对目标数据库**只有读**，不改数据、不改结构、不改会话状态。

七项检查：
    R1 SQL 审计      跑完整流程，逐条检查执行过的 SQL 是否全是只读语句
    R2 数据库指纹    对同一个库文件跑前/跑后做指纹比对（表、行、内容、结构、文件哈希、修改时间）
    R3 写操作拦截    故意下发 UPDATE，必须被拦住且数据不变
    R4 源码静态扫描  扫描 src 下所有代码，确认没有写 SQL 的写法
    R5 会话语句      审计记录里不得出现 SET / BEGIN / COMMIT 等会话或事务语句
    R6 连接层防线    用假游标验证 GuardedCursor：SELECT 放行、UPDATE 拦截且不下发
    R7 失败路径      统计过程中出错（漏表/重试）时，仍然只读

跑法：python run.py readonly
所有检查都在临时 SQLite 库上完成，**不会连接任何真实业务数据库**。
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sqlcheck.safety import GuardedCursor, ReadOnlyViolation, SqlAuditor, is_read_only  # noqa: E402
from sqlcheck.stats import VERSION, run  # noqa: E402

from fake_db import FlakyAdapter, build_complex_schema  # noqa: E402

REPORT = os.path.join(BASE_DIR, "tests", "只读安全测试报告.md")
LOG_DIR = os.path.join(BASE_DIR, "工作日志", "自测记录")

RESULTS: list[dict] = []


# 源码静态扫描：先按 AST 取出所有字符串字面量，只检查"长得像 SQL"的那些
SQL_LIKE = re.compile(
    r"(?is)^\s*(select|insert|update|delete|drop|alter|create|truncate|replace|"
    r"rename|grant|revoke|show|desc|describe|explain|with|set|call|begin|commit|rollback)\b"
)


def _collect_strings(path: str) -> list[tuple[int, str]]:
    """取出文件里所有字符串字面量（含 f-string 的固定片段），返回 (行号, 文本)。"""
    import ast

    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())

    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.append((node.lineno, node.value))
        elif isinstance(node, ast.JoinedStr):
            parts = [v.value for v in node.values
                     if isinstance(v, ast.Constant) and isinstance(v.value, str)]
            if parts:
                found.append((node.lineno, "".join(parts)))
    return found


def check(scenario: str, desc: str, cond: bool, actual, expect) -> None:
    RESULTS.append({"scenario": scenario, "desc": desc, "actual": str(actual),
                    "expect": str(expect), "pass": bool(cond)})
    print(f"  [{'PASS' if cond else 'FAIL'}] {scenario} {desc}  期望={expect}  实际={actual}")


def fingerprint(db) -> dict:
    """给库拍指纹：表清单、每表行数、内容哈希、建表语句，文件库再加文件哈希与修改时间。"""
    tables = db.list_tables()
    counts, hashes, schema = {}, {}, {}
    for t in tables:
        rows = db.conn.execute(f'SELECT * FROM "{t}"').fetchall()
        counts[t] = len(rows)
        hashes[t] = hashlib.sha256(
            repr(sorted(repr(r) for r in rows)).encode("utf-8")
        ).hexdigest()
        row = db.conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)
        ).fetchone()
        schema[t] = row[0] if row else None

    fp = {
        "tables": tables,
        "counts": counts,
        "hashes": hashes,
        "schema": schema,
        "total_rows": sum(counts.values()),
    }
    if db.path and os.path.exists(db.path):
        with open(db.path, "rb") as f:
            fp["file_sha256"] = hashlib.sha256(f.read()).hexdigest()
        fp["file_size"] = os.path.getsize(db.path)
        fp["file_mtime_ns"] = os.stat(db.path).st_mtime_ns
    return fp


# ---------------------------------------------------------------- R1
def r1_sql_audit() -> list:
    print("\nR1 SQL 审计（完整跑一遍统计流程，逐条检查执行过的 SQL）")
    db = build_complex_schema("只读审计库")
    db.auditor.reset()  # 造数据属于测试准备，不计入审计
    summary = run(adapter=db, log_dir=LOG_DIR, verbose=False,
                  mode="只读测试-R1", excel=False)

    stmts = db.auditor.statements
    bad = [(s, is_read_only(s)[1]) for s in stmts if not is_read_only(s)[0]]
    verbs = sorted({s.split(" ", 1)[0].upper() for s in stmts}) if stmts else []

    check("R1", "确实执行了 SQL（不是空跑）", len(stmts) > 0, len(stmts), ">0")
    check("R1", "全部语句只读", not bad, f"违规 {len(bad)} 条", 0)
    check("R1", "语句类型仅 SELECT", verbs == ["SELECT"], verbs, "['SELECT']")
    check("R1", "无写关键字命中", not bad,
          "无" if not bad else bad[0][1], "无")
    check("R1", "有拦截记录则为0", summary["audit"]["被拦截语句数"] == 0,
          summary["audit"]["被拦截语句数"], 0)
    db.close()
    return stmts


# ---------------------------------------------------------------- R2
def r2_fingerprint(tmpdir: str) -> dict:
    print("\nR2 数据库指纹（文件库跑前/跑后逐项比对）")
    db_path = os.path.join(tmpdir, "readonly_test.db")
    db = build_complex_schema("只读指纹库", path=db_path)
    before = fingerprint(db)
    db.auditor.reset()

    summary = run(adapter=db, log_dir=LOG_DIR, verbose=False,
                  mode="只读测试-R2", excel=False)
    after = fingerprint(db)

    check("R2", "表清单不变", before["tables"] == after["tables"],
          len(after["tables"]), len(before["tables"]))
    check("R2", "每表行数不变", before["counts"] == after["counts"],
          sum(after["counts"].values()), before["total_rows"])
    check("R2", "每表内容哈希不变", before["hashes"] == after["hashes"],
          "全部一致" if before["hashes"] == after["hashes"] else "有差异", "全部一致")
    check("R2", "表结构（建表语句）不变", before["schema"] == after["schema"],
          "一致" if before["schema"] == after["schema"] else "有差异", "一致")
    check("R2", "库文件哈希不变", before.get("file_sha256") == after.get("file_sha256"),
          str(after.get("file_sha256"))[:12] + "…", str(before.get("file_sha256"))[:12] + "…")
    check("R2", "库文件修改时间不变", before.get("file_mtime_ns") == after.get("file_mtime_ns"),
          after.get("file_mtime_ns"), before.get("file_mtime_ns"))
    check("R2", "统计结果正常产出", summary["passed"] and summary["total_all"] > 0,
          f"{summary['total_all']} 条/{summary['verify'].verdict}", ">0 且通过")
    db.close()
    return {"before": before, "after": after, "summary": summary}


# ---------------------------------------------------------------- R3
def r3_block_write() -> None:
    print("\nR3 写操作拦截（故意下发一条 UPDATE，必须被拦住）")
    db = build_complex_schema("只读拦截库")
    db.auditor.reset()
    before = db.count_strict("客户档案")

    raised, reason = False, ""
    try:
        db.execute_raw("UPDATE 客户档案 SET name = '被篡改'")
    except ReadOnlyViolation as exc:
        raised, reason = True, exc.reason

    after = db.count_strict("客户档案")
    name_intact = db.conn.execute(
        'SELECT name FROM "客户档案" LIMIT 1'
    ).fetchone()[0]

    check("R3", "UPDATE 被拦截", raised, "已拦截" if raised else "放行了", "已拦截")
    check("R3", "拦截原因可读", "UPDATE" in reason.upper() or "修改" in reason,
          reason or "-", "含 UPDATE/修改")
    check("R3", "拦截后行数不变", before == after, after, before)
    check("R3", "拦截后数据未被改动", name_intact != "被篡改", name_intact, "非「被篡改」")
    check("R3", "拦截已记入黑名单", len(db.auditor.blocked) == 1,
          len(db.auditor.blocked), 1)

    # 顺带把几种典型写语句都试一遍
    samples = [
        "DELETE FROM 客户档案",
        "DROP TABLE 客户档案",
        "ALTER TABLE 客户档案 ADD COLUMN x INT",
        "TRUNCATE TABLE 客户档案",
        "SET NAMES utf8mb4",
        "COMMIT",
    ]
    blocked = 0
    for sql in samples:
        try:
            db.execute_raw(sql)
        except ReadOnlyViolation:
            blocked += 1
    check("R3", "六类典型写/会话语句全部拦截", blocked == len(samples), blocked, len(samples))
    db.close()


# ---------------------------------------------------------------- R4
def r4_static_scan() -> None:
    print("\nR4 源码静态扫描（src 下所有 SQL 字面量都必须是只读语句）")
    src = os.path.join(BASE_DIR, "src", "sqlcheck")
    hits, sql_literals, scanned = [], [], 0

    for name in sorted(os.listdir(src)):
        if not name.endswith(".py") or name == "safety.py":
            continue  # safety.py 存放规则定义本身（关键字清单），按规则豁免
        scanned += 1
        for lineno, text in _collect_strings(os.path.join(src, name)):
            normalized = text.strip()
            if not SQL_LIKE.match(normalized):
                continue  # 普通说明文字、模板片段，不算 SQL
            sql_literals.append(f"{name}:{lineno}")
            ok, reason = is_read_only(normalized)
            if not ok:
                hits.append(f"{name}:{lineno} -> {reason}")

    check("R4", "扫描文件数", scanned >= 8, scanned, ">=8")
    check("R4", "找到 SQL 字面量（不是空扫）", len(sql_literals) > 0, len(sql_literals), ">0")
    check("R4", "所有 SQL 字面量均为只读", not hits, hits if hits else "全部只读", "全部只读")


# ---------------------------------------------------------------- R5
def r5_session_statements(stmts: list) -> None:
    print("\nR5 会话/事务语句检查（不得出现 SET / BEGIN / COMMIT）")
    forbidden = []
    for s in stmts:
        first = s.split(" ", 1)[0].upper().strip("(;")
        if first in {"SET", "BEGIN", "COMMIT", "ROLLBACK", "START", "LOCK", "UNLOCK"}:
            forbidden.append(s)
    check("R5", "无会话/事务语句", not forbidden, forbidden or "无", "无")


# ---------------------------------------------------------------- R6
def r6_guarded_cursor() -> None:
    print("\nR6 连接层防线（假游标验证 GuardedCursor 的拦截与记账）")

    class FakeCursor:
        def __init__(self):
            self.executed = []

        def execute(self, sql, params=None):
            self.executed.append(sql)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    auditor = SqlAuditor()
    fake = FakeCursor()
    cur = GuardedCursor(fake, auditor)

    cur.execute("SELECT COUNT(*) FROM t")
    ok_recorded = auditor.count == 1
    blocked = False
    try:
        cur.execute("UPDATE t SET a = 1")
    except ReadOnlyViolation:
        blocked = True

    check("R6", "SELECT 正常放行", fake.executed == ["SELECT COUNT(*) FROM t"],
          fake.executed, "仅 SELECT")
    check("R6", "SELECT 已记账", ok_recorded, auditor.count, 1)
    check("R6", "UPDATE 被拦截", blocked, "已拦截" if blocked else "放行", "已拦截")
    check("R6", "被拦截语句未下发到游标", len(fake.executed) == 1, len(fake.executed), 1)


# ---------------------------------------------------------------- R7
def r7_failure_path() -> None:
    print("\nR7 失败路径（统计中途报错、触发重算时仍然只读）")
    inner = build_complex_schema("只读异常库")
    db = FlakyAdapter(inner, strict_faults={"客户档案": ["error"],
                                           "order": ["minus1"]})
    db.auditor.reset()
    summary = run(adapter=db, log_dir=LOG_DIR, verbose=False,
                  mode="只读测试-R7", excel=False)

    stmts = db.auditor.statements
    bad = [s for s in stmts if not is_read_only(s)[0]]
    check("R7", "异常路径仍全部只读", not bad, f"违规 {len(bad)} 条", 0)
    check("R7", "异常路径触发了核验重算", summary["verify"].rounds >= 2,
          summary["verify"].rounds, ">=2")
    check("R7", "异常路径拦截数为0", len(db.auditor.blocked) == 0,
          len(db.auditor.blocked), 0)
    inner.close()


# ---------------------------------------------------------------- 报告
def write_report(statements: list, fp: dict) -> None:
    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r["pass"])
    verbs: dict = {}
    for s in statements:
        v = s.split(" ", 1)[0].upper()
        verbs[v] = verbs.get(v, 0) + 1

    lines = [
        "# 只读安全测试报告",
        "",
        f"- 测试时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 被测版本：v{VERSION}",
        "- 测试对象：临时 SQLite 库（13 张表 / 455 条数据 / 18 个附件），**未连接任何真实业务数据库**",
        f"- 检查项：{total} 项　通过：{passed} 项　失败：{total - passed} 项",
        "",
        "## 一、结论",
        "",
    ]
    if passed == total:
        lines += [
            "**测试通过。该工具对目标数据库仅有读操作，不修改数据、不修改结构、不改变会话状态、不在库内留痕。**",
            "",
            f"- 本次共执行 {len(statements)} 条 SQL，全部为 `SELECT`，无一条写语句；",
            f"- 库文件 SHA-256 与修改时间在统计前后完全一致；",
            f"- 13 张表的建表语句、行数、内容哈希全部一致；",
            "- 故意下发的 UPDATE / DELETE / DROP / ALTER / TRUNCATE / SET / COMMIT 全部被客户端拦截，未下发数据库。",
        ]
    else:
        lines.append(f"**存在 {total - passed} 项未通过，禁止上线，需先修复。**")

    lines += [
        "",
        "## 二、检查明细",
        "",
        "| 编号 | 检查项 | 期望 | 实际 | 结论 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in RESULTS:
        lines.append(
            f"| {r['scenario']} | {r['desc']} | {r['expect']} | {r['actual']} | "
            f"{'通过' if r['pass'] else '**失败**'} |"
        )

    lines += [
        "",
        "## 三、执行过的 SQL 类型分布",
        "",
        "| 语句类型 | 条数 |",
        "| --- | --- |",
    ]
    for k, v in sorted(verbs.items(), key=lambda kv: -kv[1]):
        lines.append(f"| {k} | {v} |")
    lines.append(f"| **合计** | **{len(statements)}** |")

    if fp:
        b, a = fp["before"], fp["after"]
        lines += [
            "",
            "## 四、数据库指纹比对（跑前 / 跑后）",
            "",
            "| 指纹项 | 跑前 | 跑后 | 是否一致 |",
            "| --- | --- | --- | --- |",
            f"| 表数量 | {len(b['tables'])} | {len(a['tables'])} | "
            f"{'一致' if b['tables'] == a['tables'] else '不一致'} |",
            f"| 总行数 | {b['total_rows']} | {a['total_rows']} | "
            f"{'一致' if b['counts'] == a['counts'] else '不一致'} |",
            f"| 内容哈希 | 已采集 | 已采集 | "
            f"{'一致' if b['hashes'] == a['hashes'] else '不一致'} |",
            f"| 库文件大小 | {b.get('file_size')} B | {a.get('file_size')} B | "
            f"{'一致' if b.get('file_size') == a.get('file_size') else '不一致'} |",
            f"| 库文件 SHA-256 | `{str(b.get('file_sha256'))[:16]}…` | "
            f"`{str(a.get('file_sha256'))[:16]}…` | "
            f"{'一致' if b.get('file_sha256') == a.get('file_sha256') else '不一致'} |",
            f"| 文件修改时间(ns) | {b.get('file_mtime_ns')} | {a.get('file_mtime_ns')} | "
            f"{'一致' if b.get('file_mtime_ns') == a.get('file_mtime_ns') else '不一致'} |",
        ]

    lines += [
        "",
        "## 五、复现方式",
        "",
        "```bash",
        "python run.py readonly",
        "```",
        "",
        "## 六、说明与边界",
        "",
        "1. 本测试用 SQLite 库替身完成，验证的是**工具自身的 SQL 行为**（语句类型、拦截机制、失败路径）。",
        "2. 连真实 MySQL 时，`MySQLAdapter` 的所有游标都由 `GuardedCursor` 包装，同一套规则生效；"
        "建议再用只读账号跑一次做双保险（见 `docs/只读红线.md`）。",
        "3. 数据库自身若开启 general log / performance_schema / audit 插件，会记录**任何**连接与查询，"
        "这属于数据库的审计能力，不是本工具写入的痕迹；工具不向任何表写数据。",
        "",
    ]

    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main() -> int:
    print("=" * 72)
    print(f"SQLCheck v{VERSION} 只读红线测试（模拟库，不连真实数据库）")
    print("=" * 72)

    stmts = r1_sql_audit()

    tmpdir = tempfile.mkdtemp(prefix="sqlcheck_readonly_")
    fp = {}
    try:
        fp = r2_fingerprint(tmpdir)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    r3_block_write()
    r4_static_scan()
    r5_session_statements(stmts)
    r6_guarded_cursor()
    r7_failure_path()

    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r["pass"])
    write_report(stmts, fp)

    print("\n" + "=" * 72)
    print(f"只读测试结果：{passed}/{total} 项通过")
    print(f"测试报告：{REPORT}")
    print("=" * 72)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
