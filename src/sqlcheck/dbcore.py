# -*- coding: utf-8 -*-
"""
dbcore —— 数据库访问与统计口径公共层
================================================================
把「连库、取表、取列、计数」收敛到一个适配层，好处：

1. 主程序与核验模块可以走【两条不同的 SQL 路径】做独立复算：
     - count_strict()：COUNT(*)
     - count_deep()  ：COUNT(1) 包一层子查询
   两条路径执行计划不同，能互相校验，避免单条 SQL 出错时无人发现。

2. 适配层可替换，测试时换成 SQLite 内存库 / 故障注入包装器，
   不碰真实数据库也能把核验逻辑跑通。
"""

from __future__ import annotations

import json
import re

from .config import load_config, missing_config_keys
from .safety import GuardedCursor, SqlAuditor

# ==================== 统计口径常量 ====================
# 附件表后缀：表名以此结尾即判定为附件表
ATTACH_SUFFIXES = ("_file",)
# 日志表 / 明细表关键字
LOG_KEYWORDS = ("log",)
DETAIL_KEYWORDS = ("_detail",)
# 附件字段名关键字：列名含任一关键字即认为该列存附件地址/文件名
ATTACH_COL_KEYWORDS = ("url", "path", "file", "attach", "photo", "image", "img", "pic")
# 单元格内多个文件的分隔符（英文/中文标点、竖线、顿号、换行）
FILE_SEPARATORS = (",", "，", ";", "；", "|", "、", "\n", "\r")
# 视为「空」的占位值：这类值不计数
EMPTY_TOKENS = {"", "-", "null", "none", "n/a", "na", "[]"}

# 附件计数模式：
#   file —— 按单元格内的文件个数累加（默认，单行多文件也不会漏）
#   row  —— 按行累加，一行记 1 个（v3.3 及以前的老口径，保留用于对照）
ATTACH_COUNT_MODES = ("file", "row")

# 「标准附件明细表」的结构特征：一行就是一条文件记录
# 导入工具（ht-system 的 importtool）生成的 *_file 表固定带这些列：
#   original_filename / stored_filename / storage_key / sha256 / file_size / sort_order
# 这类表在写入时就是「一个文件一条 INSERT」，文件名里的逗号不是分隔符，
# 因此必须按行计数，不能按单元格切分（否则 "报告,终版.pdf" 会被算成 2 个）。
FILE_ENTITY_COLUMNS = ("original_filename", "stored_filename", "storage_key",
                       "sha256", "file_size", "sort_order")

ROLE_LABELS = {
    "biz": "业务表",
    "detail": "明细表",
    "attach": "附件表",
    "log": "日志表",
}


# ==================== 口径函数（主程序与核验模块各持一份独立副本） ====================

def classify(table_name: str) -> str:
    """按表名判断表角色：附件表 / 日志表 / 明细表 / 业务表。"""
    t = table_name.lower()
    if t.endswith(ATTACH_SUFFIXES):
        return "attach"
    if any(k in t for k in LOG_KEYWORDS):
        return "log"
    if any(k in t for k in DETAIL_KEYWORDS):
        return "detail"
    return "biz"


def classify_independent(table_name: str) -> str:
    """
    核验模块专用的独立分类实现。

    刻意不复用 classify()，改为逐条 if 判断、切片比较，
    这样两边同时写错同一处的概率更低；两边结果不一致会被核验模块记为「分类口径不一致」。
    """
    t = table_name.lower()
    if len(t) >= len("_file") and t[-len("_file"):] == "_file":
        return "attach"
    if "log" in t:
        return "log"
    if "_detail" in t:
        return "detail"
    return "biz"


def pick_attach_columns(columns) -> list:
    """从列名里挑出疑似存放附件的列。"""
    return [c for c in columns if any(k in c.lower() for k in ATTACH_COL_KEYWORDS)]


def is_file_entity_table(columns) -> bool:
    """
    判断一张附件表是不是「一行一条文件记录」的标准附件明细表。

    判据：同时具备 FILE_ENTITY_COLUMNS 里的 6 个列名（大小写不敏感）。
    这类表由导入工具生成，每行有独立的 id / sha256 / file_size / sort_order，
    一行必然对应一个文件，直接按行计数即可，不需要再解析单元格内容。
    """
    cols = {c.lower() for c in (columns or [])}
    return all(name in cols for name in FILE_ENTITY_COLUMNS)


def _clean_tokens(tokens) -> int:
    """统计非空片段个数；"-" / "null" / "[]" 这类占位值不算文件。"""
    n = 0
    for token in tokens:
        s = str(token).strip()
        if s and s.lower() not in EMPTY_TOKENS:
            n += 1
    return n


def count_files_in_cell(value) -> int:
    """
    一个单元格里到底有几个文件（主程序口径）。

    判定顺序：
      1. 值以 [ 开头且是合法 JSON 数组 → 元素个数（元素为空/null 不计）
      2. 合法 JSON 对象 → 记 1 个（对象内部结构不当成多个文件）
      3. 其余按 FILE_SEPARATORS 切分 → 非空片段个数
      4. 空值 / "-" / "null" 等占位值 → 0

    说明：文件名本身带逗号这类极端命名无法与分隔符区分，会按多个文件计；
    这是「文本拼接存多文件」这种存法固有的歧义，报表里同时给出「附件行数」便于人工核对。
    """
    if value is None:
        return 0
    text = str(value).strip()
    if not text:
        return 0

    if text[0] in "[{":
        try:
            data = json.loads(text)
        except Exception:
            data = None
        if isinstance(data, list):
            return _clean_tokens(data)
        if isinstance(data, dict):
            return 1

    normalized = text
    for sep in FILE_SEPARATORS:
        normalized = normalized.replace(sep, "\x00")
    return _clean_tokens(normalized.split("\x00"))


def count_files_independent(value) -> int:
    """
    核验模块专用的独立实现：用正则切分 + 独立的空值判断，不复用主程序那份代码。

    语义与 count_files_in_cell() 一致，但实现路径不同（正则 vs 逐个 replace），
    任一边写错都会在核验阶段暴露成「附件数不一致」。
    """
    if value is None:
        return 0
    s = value if isinstance(value, str) else str(value)
    s = s.strip()
    if s.lower() in EMPTY_TOKENS:
        return 0

    if s.startswith("[") and s.endswith("]"):
        try:
            arr = json.loads(s)
        except Exception:
            arr = None
        if isinstance(arr, list):
            return len([x for x in arr if x is not None and str(x).strip().lower() not in EMPTY_TOKENS])
    if s.startswith("{") and s.endswith("}"):
        try:
            if isinstance(json.loads(s), dict):
                return 1
        except Exception:
            pass

    parts = re.split(r"[,，;；|、\r\n]+", s)
    return len([p for p in (x.strip() for x in parts) if p and p.lower() not in EMPTY_TOKENS])


# ==================== 适配层基类 ====================

class BaseAdapter:
    """数据库适配层接口。主程序与核验模块只依赖这组方法。

    所有子类的 SQL 都必须经过 auditor：执行前做只读校验，执行后记账。
    """

    label = "base"

    @property
    def auditor(self) -> SqlAuditor:
        """延迟创建，子类不用写 super().__init__()。"""
        if getattr(self, "_auditor", None) is None:
            self._auditor = SqlAuditor()
        return self._auditor

    def describe(self) -> dict:
        """返回用于工作日志的环境描述。"""
        return {"类型": self.label}

    def list_tables(self) -> list:
        raise NotImplementedError

    def list_columns(self, table: str) -> list:
        raise NotImplementedError

    def count_strict(self, table: str) -> int:
        """主程序口径：COUNT(*)。"""
        raise NotImplementedError

    def count_deep(self, table: str) -> int:
        """核验模块口径：COUNT(1) 包一层子查询。"""
        raise NotImplementedError

    def count_nonempty(self, table: str, column: str) -> int:
        raise NotImplementedError

    def iter_rows(self, table: str, columns) -> list:
        """按行取回指定列的原始值，用于解析「一行里有几个文件」。"""
        raise NotImplementedError

    def close(self) -> None:
        pass


# ==================== MySQL 适配层 ====================

class MySQLAdapter(BaseAdapter):
    """真实 MySQL 数据库适配层。"""

    label = "MySQL"

    def __init__(self, cfg: dict | None = None):
        self.cfg = dict(cfg or load_config())
        self._conn = None
        self._dbname = self.cfg.get("database", "")

    # ---------- 连接 ----------
    def connect(self):
        try:
            import pymysql
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("缺少依赖 pymysql，请先执行：pip install pymysql") from exc

        # 模板是空白的，先检查该填的有没有填，给出能照着做的中文提示
        missing = missing_config_keys(self.cfg)
        if missing:
            raise RuntimeError(
                "数据库配置不完整，还缺：" + "、".join(missing)
                + "。请把 config.example.ini 复制成 config.ini，填上自己的 host / port / user / database（密码按实际情况填）。"
            )

        charset = (str(self.cfg.get("charset") or "").strip() or "utf8mb4")
        self._conn = pymysql.connect(
            host=self.cfg["host"],
            port=int(self.cfg["port"]),
            user=self.cfg["user"],
            password=self.cfg["password"],
            database=self.cfg["database"],
            charset=charset,
        )
        return self

    def _ensure(self):
        if self._conn is None:
            self.connect()
        return self._conn

    def _cursor(self) -> GuardedCursor:
        """统一的游标出口：只读校验 + 审计都在这里，绕不过去。"""
        return GuardedCursor(self._ensure().cursor(), self.auditor)

    def describe(self) -> dict:
        return {
            "类型": "MySQL",
            "主机": self.cfg.get("host"),
            "端口": self.cfg.get("port"),
            "库名": self.cfg.get("database"),
            "账号": self.cfg.get("user"),
        }

    # ---------- 元数据 ----------
    def list_tables(self) -> list:
        with self._cursor() as cur:
            cur.execute(
                """
                SELECT TABLE_NAME
                FROM information_schema.TABLES
                WHERE TABLE_SCHEMA = %s AND TABLE_TYPE = 'BASE TABLE'
                ORDER BY TABLE_NAME
                """,
                (self._dbname,),
            )
            return [row[0] for row in cur.fetchall()]

    def list_columns(self, table: str) -> list:
        with self._cursor() as cur:
            cur.execute(
                """
                SELECT COLUMN_NAME
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
                ORDER BY ORDINAL_POSITION
                """,
                (self._dbname, table),
            )
            return [row[0] for row in cur.fetchall()]

    # ---------- 计数 ----------
    def count_strict(self, table: str) -> int:
        with self._cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM `{table}`")
            return int(cur.fetchone()[0])

    def count_deep(self, table: str) -> int:
        with self._cursor() as cur:
            cur.execute(f"SELECT COUNT(1) FROM (SELECT 1 AS _deep_probe FROM `{table}`) AS _deep")
            return int(cur.fetchone()[0])

    def count_nonempty(self, table: str, column: str) -> int:
        with self._cursor() as cur:
            cur.execute(
                f"SELECT COUNT(*) FROM `{table}` "
                f"WHERE `{column}` IS NOT NULL AND `{column}` <> ''"
            )
            return int(cur.fetchone()[0])

    def iter_rows(self, table: str, columns) -> list:
        """
        取回附件字段的原始值（只 SELECT 指定列，不做任何写操作）。

        只对判定为附件表的表调用，列数一般不超过几个，数据量在文件表规模内。
        """
        cols = [c for c in columns if c]
        if not cols:
            return []
        col_sql = ", ".join(f"`{c}`" for c in cols)
        with self._cursor() as cur:
            cur.execute(f"SELECT {col_sql} FROM `{table}`")
            return list(cur.fetchall())

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None
