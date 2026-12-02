# -*- coding: utf-8 -*-
"""
safety —— 只读防护与 SQL 审计（核心红线，禁止绕过）
================================================================
本项目对目标数据库只有一种权限：读。本模块负责把这句话变成可执行、可验证的约束：

1. 只读校验（拦截）
   所有 SQL 在执行前都要过 check()：
     - 首关键字必须是 SELECT / SHOW / DESC / DESCRIBE / EXPLAIN / WITH
     - 语句中不得出现 INSERT / UPDATE / DELETE / DROP / ALTER / CREATE /
       TRUNCATE / REPLACE / RENAME / GRANT / LOCK / CALL / SET / COMMIT 等写操作与事务控制关键字
   命中任意一条就抛 ReadOnlyViolation，语句不会下发到数据库。

2. 审计记录（留证据）
   每条真正执行的 SQL 都会记进 SqlAuditor.statements，
   跑完可以打印、写进工作日志、也可以被测试逐条断言。

3. 为什么不用 SET SESSION 或事务里跑
   那本身就是一条会改动会话状态的语句。这里保持“零下发”：不合规的语句在客户端就被拦住，
   数据库连看都看不到。

注意：本文件里的关键字清单是“规则定义”，不是为了执行写操作。
      静态扫描测试会跳过本文件，其他任何文件出现写 SQL 都会被判定为违规。
"""

from __future__ import annotations

import re

# 允许的语句首关键字（全部是只读语句）
READ_ONLY_PREFIXES = ("select", "show", "desc", "describe", "explain", "with")

# 出现即判定为写操作 / 结构变更 / 事务控制
FORBIDDEN_PATTERNS = [
    (r"\binsert\b", "INSERT 写入数据"),
    (r"\bupdate\b(?!\s*$)", "UPDATE 修改数据"),
    (r"\bdelete\b", "DELETE 删除数据"),
    (r"\bdrop\b", "DROP 删除对象"),
    (r"\balter\b", "ALTER 修改结构"),
    (r"\bcreate\b", "CREATE 创建对象"),
    (r"\btruncate\b", "TRUNCATE 清空表"),
    (r"\breplace\b", "REPLACE 覆盖写入"),
    (r"\brename\b", "RENAME 重命名对象"),
    (r"\bgrant\b", "GRANT 授权"),
    (r"\brevoke\b", "REVOKE 回收权限"),
    (r"\block\b", "LOCK 加锁"),
    (r"\bunlock\b", "UNLOCK 解锁"),
    (r"\bcall\b", "CALL 调用存储过程"),
    (r"\bdo\b", "DO 执行表达式"),
    (r"\bset\b(?!\s*\()", "SET 修改会话/变量"),
    (r"\bcommit\b", "COMMIT 提交事务"),
    (r"\brollback\b", "ROLLBACK 回滚事务"),
    (r"\bsavepoint\b", "SAVEPOINT 事务保存点"),
    (r"\bstart\s+transaction\b", "START TRANSACTION 开启事务"),
    (r"\bbegin\b", "BEGIN 开启事务"),
    (r"\binto\s+outfile\b", "INTO OUTFILE 导出文件"),
    (r"\binto\s+dumpfile\b", "INTO DUMPFILE 导出文件"),
    (r"\bfor\s+update\b", "SELECT ... FOR UPDATE 会加行锁"),
    (r"\bflush\b", "FLUSH 刷新"),
    (r"\boptimize\b", "OPTIMIZE 重建表"),
    (r"\banalyze\b", "ANALYZE 更新统计信息"),
    (r"\brepair\b", "REPAIR 修复表"),
    (r"\bhandler\b", "HANDLER 句柄操作"),
    (r"\bkill\b", "KILL 终止会话"),
    (r"\bpurge\b", "PURGE 清理日志"),
    (r"\binstall\b", "INSTALL 安装插件"),
    (r"\buninstall\b", "UNINSTALL 卸载插件"),
    (r"\bcreate\s+temporary\b", "CREATE TEMPORARY 建临时表"),
]

_COMPILED = [(re.compile(p, re.IGNORECASE), reason) for p, reason in FORBIDDEN_PATTERNS]

_COMMENT_BLOCK = re.compile(r"/\*.*?\*/", re.DOTALL)
_COMMENT_LINE = re.compile(r"--[^\n]*")
_COMMENT_HASH = re.compile(r"#[^\n]*")


class ReadOnlyViolation(RuntimeError):
    """检测到非只读 SQL 时抛出。语句不会被下发到数据库。"""

    def __init__(self, sql: str, reason: str):
        self.sql = sql
        self.reason = reason
        super().__init__(f"拒绝执行非只读语句（{reason}）：{sql[:200]}")


def normalize(sql: str) -> str:
    """去掉注释、压缩空白，便于判断首关键字和关键字扫描。"""
    s = _COMMENT_BLOCK.sub(" ", sql)
    s = _COMMENT_LINE.sub(" ", s)
    s = _COMMENT_HASH.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def is_read_only(sql: str) -> tuple[bool, str]:
    """
    判断一条 SQL 是否只读。
    返回 (是否只读, 原因)。不合规时原因可直接展示给用户。
    """
    s = normalize(sql)
    if not s:
        return False, "空语句"

    first = s.split(" ", 1)[0].lower().strip("(;")
    if first not in READ_ONLY_PREFIXES:
        return False, f"首关键字 {first.upper()} 不在允许的只读范围（SELECT/SHOW/DESC/EXPLAIN/WITH）"

    # SHOW CREATE TABLE 是只读语句，允许（否则会被 create 关键字误伤）
    if first == "show" and re.match(r"(?i)^show\s+create\b", s):
        return True, "只读（SHOW CREATE）"

    for pattern, reason in _COMPILED:
        if pattern.search(s):
            return False, reason

    return True, "只读"


class SqlAuditor:
    """记录本次运行执行过的每一条 SQL，用于自我举证与测试断言。"""

    def __init__(self):
        self.statements: list[str] = []
        self.blocked: list[tuple[str, str]] = []

    def check(self, sql: str) -> None:
        """校验；不合规直接抛异常，并留痕到 blocked 列表。"""
        ok, reason = is_read_only(sql)
        if not ok:
            self.blocked.append((sql, reason))
            raise ReadOnlyViolation(sql, reason)

    def record(self, sql: str) -> None:
        self.statements.append(normalize(sql))

    def reset(self) -> None:
        """清空记录（测试里造完假数据后调用，把准备阶段排除在外）。"""
        self.statements.clear()
        self.blocked.clear()

    # ---------- 汇总 ----------
    @property
    def count(self) -> int:
        return len(self.statements)

    def verb_summary(self) -> dict:
        """按首关键字统计，给工作日志用。"""
        summary: dict[str, int] = {}
        for s in self.statements:
            verb = s.split(" ", 1)[0].upper().strip("(;")
            summary[verb] = summary.get(verb, 0) + 1
        return dict(sorted(summary.items(), key=lambda kv: -kv[1]))

    def describe(self) -> dict:
        return {
            "语句总数": self.count,
            "语句类型分布": self.verb_summary(),
            "被拦截语句数": len(self.blocked),
            "是否全部只读": len(self.blocked) == 0,
        }


class GuardedCursor:
    """
    游标包装：execute 前先做只读校验并记账，其余行为原样委托给真实游标。
    这样上层代码不用改，也绕不过检查。
    """

    def __init__(self, cursor, auditor: SqlAuditor):
        self._cursor = cursor
        self._auditor = auditor

    def __enter__(self):
        self._cursor.__enter__()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return self._cursor.__exit__(exc_type, exc_val, exc_tb)

    def execute(self, sql, params=None):
        self._auditor.check(sql)
        self._auditor.record(sql)
        if params is None:
            return self._cursor.execute(sql)
        return self._cursor.execute(sql, params)

    def executemany(self, sql, params_seq):
        self._auditor.check(sql)
        self._auditor.record(sql)
        return self._cursor.executemany(sql, params_seq)

    def __getattr__(self, item):
        return getattr(self._cursor, item)
