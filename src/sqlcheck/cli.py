# -*- coding: utf-8 -*-
"""
cli —— 命令行入口
================================================================
用法：
    python run.py               # 等同 stats：连库统计 + 核验 + 导出 + 日志
    python run.py stats -q      # 安静模式（只打印最终结果）
    python run.py list --prefix demo_     # 只看筛选结果，不统计（只读查表清单）
    python run.py selftest      # 跑自测（SQLite 替身，不连真实库）
    python run.py filtertest    # 跑筛选功能测试（SQLite 替身）
    python run.py attachtest    # 跑单行多文件（附件数）测试
    python run.py readonly      # 跑只读红线测试
    python run.py mindmap       # 重新生成思维导图 PNG
    python run.py version
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from .paths import BASE_DIR, TESTS_DIR
from .selector import TableSelector
from .stats import VERSION, run


# ==================== 表范围筛选参数（stats 与 list 共用） ====================

def _add_filter_args(p: argparse.ArgumentParser) -> None:
    """给子命令挂上筛选参数（v3.3）。不写任何一条就是全库统计。"""
    g = p.add_argument_group("表范围筛选（不填 = 全库统计）")
    g.add_argument("--table", action="append", default=[], metavar="表名",
                   help="只统计指定表，可重复写多个，如 --table order --table 客户档案")
    g.add_argument("--tables", action="append", default=[], metavar="表名1,表名2",
                   help="批量指定表名，逗号分隔，如 --tables \"order,客户档案,demo_empty_file\"")
    g.add_argument("--prefix", action="append", default=[], metavar="前缀",
                   help="只统计以该前缀开头的表，可重复，如 --prefix demo_ --prefix sys_")
    g.add_argument("--exclude-table", action="append", default=[], metavar="表名",
                   help="排除指定表，可重复")
    g.add_argument("--exclude-tables", action="append", default=[], metavar="表名1,表名2",
                   help="批量排除指定表，逗号分隔")
    g.add_argument("--exclude-prefix", action="append", default=[], metavar="前缀",
                   help="排除以该前缀开头的表，可重复，如 --exclude-prefix sys_ --exclude-prefix gen_")


def build_selector(args) -> TableSelector:
    """
    筛选规则来源优先级：命令行 > config.ini 的 [filter] 段 > 全库。
    命令行只要给了任意一条筛选参数，就完全按命令行走，不再叠加配置文件，避免两边混着算不清。
    """
    from .config import load_filter_config

    cli_given = any([
        getattr(args, "table", []), getattr(args, "tables", []), getattr(args, "prefix", []),
        getattr(args, "exclude_table", []), getattr(args, "exclude_tables", []),
        getattr(args, "exclude_prefix", []),
    ])
    if cli_given:
        return TableSelector(
            tables=tuple(args.table) + tuple(args.tables),
            prefixes=tuple(args.prefix),
            exclude_tables=tuple(args.exclude_table) + tuple(args.exclude_tables),
            exclude_prefixes=tuple(args.exclude_prefix),
            source="命令行参数",
        )

    cfg = load_filter_config()
    if any(cfg.values()):
        return TableSelector(
            tables=tuple(cfg["include_tables"]),
            prefixes=tuple(cfg["include_prefixes"]),
            exclude_tables=tuple(cfg["exclude_tables"]),
            exclude_prefixes=tuple(cfg["exclude_prefixes"]),
            source="config.ini [filter]",
        )
    return TableSelector(source="全库（未设置筛选）")


# ==================== 子命令 ====================

def _cmd_stats(args) -> int:
    selector = build_selector(args)
    summary = run(
        max_rounds=args.max_rounds,
        verbose=not args.quiet,
        excel=not args.no_excel,
        mode=args.mode,
        selector=selector,
        attach_mode=args.attach_mode,
    )
    if not summary.get("ok"):
        reason = summary.get("reason")
        if reason == "empty_scope":
            print("筛选后没有任何表命中，未产生统计结果；先用 `python run.py list` 看看能命中哪些表。")
        elif reason == "empty_database":
            print("当前库里没有任何表，请核对 config.ini 的 database。")
        return 1
    return 0 if summary.get("passed") else 2


def _cmd_list(args) -> int:
    """预览筛选结果：只查表清单，不跑统计、不写任何文件。"""
    from .dbcore import MySQLAdapter

    selector = build_selector(args)
    adapter = MySQLAdapter().connect()
    try:
        raw = adapter.list_tables()
        kept, dropped = selector.apply(raw)

        print("=" * 72)
        print(f"SQLCheck v{VERSION} 表范围预览（只读，不统计、不写文件）")
        print("=" * 72)
        print(f"库内共 {len(raw)} 张表；命中筛选 {len(kept)} 张，未命中 {len(dropped)} 张")
        print(f"范围说明：{selector.scope_text(len(raw), len(kept))}　（来源：{selector.source}）")
        for line in selector.rule_lines():
            print(f"  · {line}")

        missing = selector.requested_missing(raw)
        if missing:
            print(f"  ！ 指定表名在库中不存在：{'、'.join(missing)}")

        print("-" * 72)
        for t in raw:
            ok, reason = selector.decide(t)
            print(f"  {'[统计]' if ok else '[跳过]'} {t}    （{reason}）")

        audit = adapter.auditor.describe()
        print("-" * 72)
        print(f"只读校验：{'通过' if audit['是否全部只读'] else '异常'}。"
              f"本次只执行了 {audit['语句总数']} 条 SELECT，未做任何修改。")
    finally:
        adapter.close()
    return 0


def _run_test_script(script_name: str, label: str) -> int:
    script = Path(TESTS_DIR) / script_name
    if not script.exists():
        print(f"找不到{label}脚本：{script}")
        return 1
    return subprocess.call([sys.executable, str(script)], cwd=str(BASE_DIR))


def _cmd_selftest(args) -> int:
    return _run_test_script("run_selftest.py", "自测")


def _cmd_filtertest(args) -> int:
    return _run_test_script("test_selector.py", "筛选测试")


def _cmd_attachtest(args) -> int:
    return _run_test_script("test_attach_files.py", "附件多文件测试")


def _cmd_readonly(args) -> int:
    return _run_test_script("test_readonly.py", "只读测试")


def _cmd_mindmap(args) -> int:
    try:
        from .mindmap import main as make_mindmap
    except ImportError:
        print("缺少依赖 Pillow，请先执行：pip install pillow")
        return 1
    make_mindmap()
    return 0


def _cmd_version(args) -> int:
    print(f"SQLCheck v{VERSION}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sqlcheck",
        description="数据库数据量 & 附件数量统计（含核验模块、表范围筛选）",
    )
    parser.add_argument("--version", action="version", version=f"SQLCheck v{VERSION}")
    sub = parser.add_subparsers(dest="cmd")

    p_stats = sub.add_parser("stats", help="统计 + 核验 + 导出 + 写工作日志（默认命令）")
    p_stats.add_argument("-q", "--quiet", action="store_true", help="安静模式，逐表进度不打印")
    p_stats.add_argument("--no-excel", action="store_true", help="跳过 Excel，只出 CSV")
    p_stats.add_argument("--max-rounds", type=int, default=3,
                         help="核验不通过时的重算轮数上限（默认 3）")
    p_stats.add_argument("--mode", default="正式统计", help="写入工作日志的执行模式备注")
    p_stats.add_argument("--attach-mode", choices=["file", "row"], default="file",
                         help="附件计数口径：file=按单元格文件个数（默认，单行多文件也逐个算）；"
                              "row=按附件表行数（v3.3 老口径，一行记 1 个）")
    _add_filter_args(p_stats)
    p_stats.set_defaults(func=_cmd_stats)

    p_list = sub.add_parser("list", help="预览筛选会命中哪些表（只读，不统计不写文件）")
    _add_filter_args(p_list)
    p_list.set_defaults(func=_cmd_list)

    p_self = sub.add_parser("selftest", help="跑核验模块自测（模拟数据，不连真实库）")
    p_self.set_defaults(func=_cmd_selftest)

    p_filter = sub.add_parser("filtertest", help="跑表范围筛选测试（模拟数据，不连真实库）")
    p_filter.set_defaults(func=_cmd_filtertest)

    p_attach = sub.add_parser("attachtest", help="跑单行多文件（附件数）测试（模拟数据，不连真实库）")
    p_attach.set_defaults(func=_cmd_attachtest)

    p_ro = sub.add_parser("readonly", help="跑只读红线测试（证明不改库、不留痕）")
    p_ro.set_defaults(func=_cmd_readonly)

    p_map = sub.add_parser("mindmap", help="重新生成工作流程思维导图")
    p_map.set_defaults(func=_cmd_mindmap)

    p_ver = sub.add_parser("version", help="查看版本")
    p_ver.set_defaults(func=_cmd_version)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "cmd", None):
        # 不带子命令时默认执行统计
        args = parser.parse_args(["stats"] + list(argv or []))
    return args.func(args)
