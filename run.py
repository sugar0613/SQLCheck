#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
SQLCheck 启动入口
================================================================
    python run.py              # 统计 + 核验 + 导出 + 工作日志
    python run.py selftest     # 自测（模拟数据，不连真实库）
    python run.py mindmap      # 重新生成思维导图
    python run.py --help       # 看全部参数

这里只做一件事：把 src 加进模块搜索路径，然后交给 sqlcheck.cli。
业务代码都在 src/sqlcheck/ 里，本文件不需要改。
"""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from sqlcheck.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
