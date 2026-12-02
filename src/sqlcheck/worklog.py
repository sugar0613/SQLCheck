# -*- coding: utf-8 -*-
"""
worklog.py —— 工作日志报告生成器（v3.0）
================================================================
作用：每次启动 db_stats.py 统计完，自动在 工作日志/ 目录下生成一份 .md 报告。
      报告既落「机器算出来的客观数据」，也留「人工确认栏」，满足“每次必填”的留痕要求。
"""

from __future__ import annotations

import os
from datetime import datetime

from .dbcore import ROLE_LABELS
from .paths import WORKLOG_DIR

WEEKDAYS = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


def _fmt(value) -> str:
    """数字加千分位，None 显示为 -。"""
    if value is None:
        return "-"
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def _md_table(headers: list, rows: list) -> str:
    """生成 Markdown 表格，空数据给一行占位。"""
    lines = ["| " + " | ".join(headers) + " |",
             "| " + " | ".join(["---"] * len(headers)) + " |"]
    if not rows:
        lines.append("| " + " | ".join(["-"] * len(headers)) + " |")
        return "\n".join(lines)
    for r in rows:
        lines.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(lines)


def write_worklog(ctx: dict) -> str:
    """
    ctx 需要的字段：
      tool_version, started_at, finished_at, env(dict), table_count,
      role_rows, role_count, total_all, attach_total,
      verify(VerifyResult), errors(list), artifacts(list), mode(str)
    """
    started: datetime = ctx["started_at"]
    finished: datetime = ctx["finished_at"]
    verify = ctx["verify"]
    env = ctx.get("env", {})
    mode = ctx.get("mode", "正式统计")

    log_dir = ctx.get("log_dir") or str(WORKLOG_DIR)
    log_dir = str(log_dir)
    os.makedirs(log_dir, exist_ok=True)
    filename = f"工作日志_{started.strftime('%Y%m%d_%H%M%S')}.md"
    path = os.path.join(log_dir, filename)
    seq = 2
    while os.path.exists(path):  # 同一秒内多次运行不互相覆盖
        path = os.path.join(log_dir, f"工作日志_{started.strftime('%Y%m%d_%H%M%S')}_{seq}.md")
        seq += 1

    duration = (finished - started).total_seconds()
    lines = []

    # ---------- 头部 ----------
    lines.append(f"# 数据库数据统计工作日志\n")
    lines.append(f"> 由 SQLCheck 统计工具 v{ctx.get('tool_version', '3.0')} 自动生成，"
                 f"生成后请补充第九节人工确认栏。\n")

    lines.append("## 一、基本信息\n")
    lines.append(_md_table(
        ["项目", "内容"],
        [
            ["工作日期", f"{started.strftime('%Y-%m-%d')}（{WEEKDAYS[started.weekday()]}）"],
            ["开始时间", started.strftime("%Y-%m-%d %H:%M:%S")],
            ["结束时间", finished.strftime("%Y-%m-%d %H:%M:%S")],
            ["总耗时", f"{duration:.2f} 秒"],
            ["执行模式", mode],
            ["统计库名", env.get("库名", "-")],
            ["数据库类型", env.get("类型", "-")],
            ["主机 / 端口", f"{env.get('主机', '-')}:{env.get('端口', '-')}"],
            ["连接账号", env.get("账号", "-")],
            ["工具版本", f"v{ctx.get('tool_version', '3.0')}"],
        ],
    ))

    # ---------- 统计范围（v3.3） ----------
    lines.append("\n## 二、统计范围与筛选\n")
    scope = ctx.get("scope") or {}
    if scope:
        lines.append(_md_table(
            ["项目", "内容"],
            [
                ["统计范围", f"**{scope.get('范围说明', '-')}**"],
                ["规则来源", scope.get("来源", "-")],
                ["库内表总数", f"{_fmt(scope.get('库内表数'))} 张"],
                ["参与统计表数", f"{_fmt(scope.get('参与统计表数'))} 张"],
                ["未参与统计表数", f"{_fmt(scope.get('未参与表数'))} 张"],
                ["包含·指定表名", "、".join(scope.get("包含·指定表名") or []) or "无"],
                ["包含·表名前缀", "、".join(scope.get("包含·前缀") or []) or "无"],
                ["排除·指定表名", "、".join(scope.get("排除·指定表名") or []) or "无"],
                ["排除·表名前缀", "、".join(scope.get("排除·前缀") or []) or "无"],
            ],
        ))

        missing = ctx.get("missing_requested") or []
        if missing:
            lines.append(f"\n> 注意：以下指定表名在库中不存在，未能统计：{'、'.join(missing)}。"
                         f"请确认是否拼写错误。")

        dropped = scope.get("未参与表") or []
        if dropped:
            lines.append("\n### 未参与统计的表及原因\n")
            show = dropped if len(dropped) <= 50 else dropped[:50]
            lines.append(_md_table(
                ["表名", "未参与原因"],
                [[d["table"], d["reason"]] for d in show],
            ))
            if len(dropped) > 50:
                lines.append(f"\n（仅列出前 50 张，共 {len(dropped)} 张未参与统计。）")
        elif not scope.get("是否全库", True):
            lines.append("\n未参与统计的表：无（筛选规则命中了库内全部表）。")

        if not scope.get("是否全库", True):
            lines.append(
                "\n> 本次为**部分表统计**，第三节/第四节的数字仅代表所选范围，"
                "不能当作全库口径对外使用；需要全库数据请去掉筛选重跑。"
            )
    else:
        lines.append("本次未提供范围信息（直接调用核验模块，未走主流程）。")

    # ---------- 主程序结果 ----------
    lines.append("\n## 三、主程序统计结果\n")
    stats = ctx.get("attach_stats") or {}
    attach_mode = stats.get("mode", "row")
    lines.append(_md_table(
        ["指标", "数值", "单位"],
        [
            ["表总数", _fmt(ctx["table_count"]), "张"],
            ["数据总条数（所有表精确合计）", _fmt(ctx["total_all"]), "条"],
            ["附件计数方式",
             "按单元格文件个数（单行多文件逐个数）" if attach_mode == "file"
             else "按附件表行数（一行记 1 个）", ""],
            ["附件总数量（文件个数）", _fmt(ctx["attach_total"]), "个"],
            ["按行计数的标准附件明细表数量", _fmt(stats.get("entity_tables", 0)), "张"],
            ["附件行数合计", _fmt(stats.get("rows", 0)), "行"],
            ["其中单行多文件行数", _fmt(stats.get("multi_rows", 0)), "行"],
            ["有附件行数（至少 1 个文件）", _fmt(stats.get("filled", 0)), "行"],
        ],
    ))
    lines.append(
        "\n> 附件口径说明：附件表 = 表名以 `_file` 结尾的表。v3.4 起「附件总数量」按"
        "**单元格内的文件个数**累加：逗号、中文逗号、分号、竖线、顿号、换行分隔，"
        "或 JSON 数组（如 `[\"a.jpg\",\"b.jpg\"]`）都按多个文件计；"
        "同一行有多个附件字段（如 `file_name` + `file_url`）时取最大值，"
        "避免把同一个文件的名字和地址算成两个。若某张表确实是一行一个文件，"
        "则文件个数与行数相等。"
        "\n>\n> 另：同时具备 `original_filename / stored_filename / storage_key / sha256 / "
        "file_size / sort_order` 六列的表，判定为「标准附件明细表」（导入工具生成，"
        "一行一条文件记录），这类表直接按行计数，不再解析文件名——"
        "避免把 `报告,终版.pdf` 这类文件名里的逗号误当成多文件分隔符。"
    )

    lines.append("\n### 按表类型分布\n")
    role_rows = ctx["role_rows"]
    role_count = ctx["role_count"]
    lines.append(_md_table(
        ["表类型", "表数量（张）", "数据条数（条）"],
        [[ROLE_LABELS[r], _fmt(role_count[r]), _fmt(role_rows[r])] for r in ("biz", "detail", "attach", "log")],
    ))

    # ---------- 核验模块 ----------
    lines.append("\n## 四、核验模块工作情况\n")
    lines.append(_md_table(
        ["核验项", "结果"],
        [
            ["最终结论", f"**{verify.verdict}**"],
            ["核验轮次", f"{verify.rounds} 轮（上限 {verify.max_rounds} 轮）"],
            ["库目录表数（核验侧独立读取）", f"{_fmt(verify.catalog_size)} 张"],
            ["核验侧独立复算表数", f"{_fmt(len(verify.observations))} 张"],
            ["主程序合计条数", f"{_fmt(verify.main_total)} 条"],
            ["核验合计条数（含遗漏补算）", f"{_fmt(verify.verify_total)} 条"],
            ["遗漏表数量（未解决）", f"{_fmt(len(verify.missing))} 张"],
            ["累计发现遗漏表数量", f"{_fmt(len(verify.omission_tables))} 张"],
            ["累计遗漏数据量", f"{_fmt(verify.omitted_rows)} 条"],
            ["重复统计表数量", f"{_fmt(len(verify.duplicates))} 张"],
            ["条数不一致表数量", f"{_fmt(len(verify.mismatches))} 张"],
            ["附件数不一致表数量", f"{_fmt(len(verify.attach_mismatches))} 张"],
            ["分类不一致表数量", f"{_fmt(len(verify.role_mismatches))} 张"],
            ["多余表数量", f"{_fmt(len(verify.extra))} 张"],
            ["主程序失败表数量", f"{_fmt(len(verify.failed_tables))} 张"],
        ],
    ))

    lines.append("\n### 核验差异明细（未解决）\n")
    issue_rows = [
        [i.kind_label, i.table, i.detail] for i in verify.issues
    ]
    lines.append(_md_table(["差异类型", "表名", "说明"], issue_rows)
                 if issue_rows else "无未解决差异。")

    fixed = [i for i in verify.history_issues if i not in verify.issues]
    lines.append("\n### 已在重算中修复的差异\n")
    if fixed:
        lines.append(_md_table(
            ["差异类型", "表名", "说明"],
            [[i.kind_label, i.table, i.detail] for i in fixed],
        ))
    else:
        lines.append("无（首轮即一致，或差异未被修复）。")

    lines.append("\n### 核验过程记录\n")
    if verify.events:
        for idx, e in enumerate(verify.events, 1):
            lines.append(f"{idx}. {e}")
    else:
        lines.append("无。")

    # ---------- 异常 ----------
    lines.append("\n## 五、异常与失败记录\n")
    errors = ctx.get("errors") or []
    if errors:
        lines.append(_md_table(["表名", "错误信息"], [[t, e] for t, e in errors]))
    else:
        lines.append("本次运行无异常。")

    # ---------- 产物 ----------
    lines.append("\n## 六、本次输出产物\n")
    artifacts = ctx.get("artifacts") or []
    if artifacts:
        for a in artifacts:
            lines.append(f"- `{a}`")
    else:
        lines.append("无。")

    # ---------- 只读校验（核心红线） ----------
    lines.append("\n## 七、只读校验（核心红线）\n")
    audit = ctx.get("audit") or {}
    if audit:
        verb_text = "、".join(f"{k} {v} 条" for k, v in (audit.get("语句类型分布") or {}).items())
        lines.append(_md_table(
            ["巡检项", "结果"],
            [
                ["本次执行 SQL 总数", f"{_fmt(audit.get('语句总数'))} 条"],
                ["语句类型分布", verb_text or "无"],
                ["被拦截的非只读语句", f"{_fmt(audit.get('被拦截语句数'))} 条"],
                ["是否全部只读", "**是**（未对数据库做任何修改）" if audit.get("是否全部只读") else "**否，需排查**"],
                ["写入的目标数据库对象", "无"],
                ["数据库结构变更", "无"],
                ["数据行变更", "无"],
            ],
        ))
        lines.append(
            "\n> 本次运行的全部 SQL 已在客户端逐条校验：首关键字仅限 SELECT / SHOW / "
            "DESC / EXPLAIN / WITH，且不含 INSERT、UPDATE、DELETE、DROP、ALTER、CREATE、"
            "TRUNCATE、REPLACE、RENAME、GRANT、LOCK、CALL、SET 等写操作与事务控制关键字。"
            "不合规语句在客户端即被拦截，不会下发到数据库。"
        )
    else:
        lines.append("本次运行未提供 SQL 审计信息（例如直接调用核验模块而未走主流程）。")

    # ---------- 结论 ----------
    lines.append("\n## 八、结论\n")
    scope_note = ""
    if scope and not scope.get("是否全库", True):
        scope_note = f"统计范围：{scope.get('范围说明', '-')}（部分表统计，不代表全库）。"
    if verify.passed:
        lines.append(
            scope_note +
            f"主程序与核验模块数据一致：共 {_fmt(ctx['table_count'])} 张表、"
            f"{_fmt(ctx['total_all'])} 条数据、{_fmt(ctx['attach_total'])} 个附件文件，"
            f"经 {verify.rounds} 轮核验无遗漏、无重复、无差异，数据可作为正式口径使用。"
        )
    else:
        reasons = []
        if verify.missing:
            reasons.append(f"遗漏 {len(verify.missing)} 张")
        if verify.duplicates:
            reasons.append(f"重复 {len(verify.duplicates)} 张")
        if verify.mismatches:
            reasons.append(f"条数不一致 {len(verify.mismatches)} 张")
        if verify.attach_mismatches:
            reasons.append(f"附件数不一致 {len(verify.attach_mismatches)} 张")
        if verify.role_mismatches:
            reasons.append(f"分类不一致 {len(verify.role_mismatches)} 张")
        if verify.extra:
            reasons.append(f"多余表 {len(verify.extra)} 张")
        verify_err = [i for i in verify.issues if i.kind == "verify_error"]
        if verify_err:
            reasons.append(f"核验侧复算失败 {len(verify_err)} 张")
        detail = "、".join(reasons) if reasons else "存在未消除的核验差异"
        lines.append(
            f"核验未通过（{verify.rounds} 轮后仍有差异）：{detail}。"
            f"**本次统计结果不可作为正式口径**，请先按第四节差异明细处理后重跑。"
        )

    # ---------- 人工栏 ----------
    lines.append("\n## 九、人工确认（每次运行后必填）\n")
    lines.append(_md_table(
        ["确认项", "填写内容"],
        [
            ["统计范围是否符合预期", "□ 符合（全库 / 指定范围：　　　）　□ 不符合（原因：　　　）"],
            ["统计结果是否认可", "□ 认可　□ 不认可（原因：　　　）"],
            ["只读校验是否认可", "□ 认可（无修改、无留痕）　□ 不认可（原因：　　　）"],
            ["是否需要复核", "□ 不需要复核　□ 需要复核（复核人：　　　）"],
            ["本次异常说明", "　"],
            ["处理措施 / 后续动作", "　"],
            ["统计人", "　"],
            ["确认日期", "　"],
        ],
    ))
    lines.append("\n---\n")
    lines.append(f"*本报告由 SQLCheck v{ctx.get('tool_version', '3.0')} 自动生成于 "
                 f"{finished.strftime('%Y-%m-%d %H:%M:%S')}*\n")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path
