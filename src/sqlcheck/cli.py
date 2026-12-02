# -*- coding: utf-8 -*-
"""
cli —— 命令行入口
================================================================
用法：
    python run.py               # 等同 stats：连库统计 + 核验 + 导出 + 日志
    python run.py stats -q      # 安静模式（只打印最终结果）
    python run.py stats --no-excel --max-rounds 5
    python run.py selftest      # 跑自测（SQLite 替身，不连真实库）
    python run.py mindmap       # 重新生成思维导图 PNG
    python run.py version
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from .paths import BASE_DIR, TESTS_DIR
from .stats import VERSION, run


def _cmd_stats(args) -> int:
    summary = run(
        max_rounds=args.max_rounds,
        verbose=not args.quiet,
        excel=not args.no_excel,
        mode=args.mode,
    )
    if not summary.get("ok"):
        return 1
    return 0 if summary.get("passed") else 2


def _cmd_selftest(args) -> int:
    script = Path(TESTS_DIR) / "run_selftest.py"
    if not script.exists():
        print(f"找不到自测脚本：{script}")
        return 1
    return subprocess.call([sys.executable, str(script)], cwd=str(BASE_DIR))


def _cmd_readonly(args) -> int:
    script = Path(TESTS_DIR) / "test_readonly.py"
    if not script.exists():
        print(f"找不到只读测试脚本：{script}")
        return 1
    return subprocess.call([sys.executable, str(script)], cwd=str(BASE_DIR))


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
        description="数据库数据量 & 附件数量统计（含核验模块）",
    )
    parser.add_argument("--version", action="version", version=f"SQLCheck v{VERSION}")
    sub = parser.add_subparsers(dest="cmd")

    p_stats = sub.add_parser("stats", help="统计 + 核验 + 导出 + 写工作日志（默认命令）")
    p_stats.add_argument("-q", "--quiet", action="store_true", help="安静模式，逐表进度不打印")
    p_stats.add_argument("--no-excel", action="store_true", help="跳过 Excel，只出 CSV")
    p_stats.add_argument("--max-rounds", type=int, default=3,
                         help="核验不通过时的重算轮数上限（默认 3）")
    p_stats.add_argument("--mode", default="正式统计", help="写入工作日志的执行模式备注")
    p_stats.set_defaults(func=_cmd_stats)

    p_self = sub.add_parser("selftest", help="跑核验模块自测（模拟数据，不连真实库）")
    p_self.set_defaults(func=_cmd_selftest)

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
