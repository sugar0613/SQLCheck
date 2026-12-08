# -*- coding: utf-8 -*-
"""
selector —— 表范围选择（v3.3 新增）
================================================================
解决什么问题：
    一个库里常常混着业务表、导入中间表（demo_）、系统表（sys_）、
    代码生成表（gen_）。只想统计其中一部分时，不能「统计完再手工删行」——
    那样核验模块会把没统计的表当成「漏表」，直接判不通过。

做法：
    统计前先把「库内全部表」筛成「本次参与统计的表」，主程序与核验模块
    共用同一份筛选结果。核验的口径随之收窄到所选范围，既能继续抓
    「少算 / 漏表 / 重复」，又不会把用户主动排除的表误报成遗漏。

三种包含方式（可叠加，取并集）：
    tables    指定表名，可单个可批量：order、客户档案、demo_empty_file
    prefixes  表名前缀：demo_、sys_、gen_

两种排除方式（优先级高于包含）：
    exclude_tables    指定排除的表名，支持批量
    exclude_prefixes  排除的表名前缀：sys_、gen_

规则优先级：排除 > 包含；一条包含规则都没给 = 全库统计。
表名匹配不区分大小写（库里是 DEMO_Xxx、你写 demo_ 也能命中）。
"""

from __future__ import annotations

from dataclasses import dataclass

# 批量输入时允许的分隔符（中英文逗号、分号、竖线、空白）
SEPARATORS = (",", "，", ";", "；", "|", "\n", "\r", "\t")


def parse_names(values) -> tuple:
    """把 ['a,b', 'c d'] 拆成 ('a','b','c','d')：去空、去重、保留输入顺序。"""
    out = []
    for raw in values or ():
        if raw is None:
            continue
        text = str(raw)
        for sep in SEPARATORS:
            text = text.replace(sep, " ")
        for piece in text.split():
            piece = piece.strip()
            if piece and piece not in out:
                out.append(piece)
    return tuple(out)


@dataclass
class TableSelector:
    """一次统计的表范围。空对象 = 全库。"""

    tables: tuple = ()
    prefixes: tuple = ()
    exclude_tables: tuple = ()
    exclude_prefixes: tuple = ()
    source: str = "全库（未设置筛选）"

    def __post_init__(self):
        self.tables = parse_names(self.tables)
        self.prefixes = parse_names(self.prefixes)
        self.exclude_tables = parse_names(self.exclude_tables)
        self.exclude_prefixes = parse_names(self.exclude_prefixes)

    # ---------------- 状态 ----------------
    @property
    def has_include(self) -> bool:
        return bool(self.tables or self.prefixes)

    @property
    def has_exclude(self) -> bool:
        return bool(self.exclude_tables or self.exclude_prefixes)

    def is_all(self) -> bool:
        """没有任何规则 = 全库统计。"""
        return not self.has_include and not self.has_exclude

    # ---------------- 判定 ----------------
    @staticmethod
    def _hit_prefix(name: str, prefixes: tuple):
        """返回命中的前缀（用户输入的原始写法），没命中返回 None。"""
        for p in prefixes:
            if name.startswith(p.lower()):
                return p
        return None

    def decide(self, table: str) -> tuple:
        """返回 (是否统计, 原因)。"""
        name = str(table).strip().lower()

        for t in self.exclude_tables:
            if name == t.lower():
                return False, "命中排除表名"
        hit = self._hit_prefix(name, self.exclude_prefixes)
        if hit:
            return False, f"命中排除前缀 {hit}"

        if not self.has_include:
            return True, "全库统计"
        for t in self.tables:
            if name == t.lower():
                return True, "指定表名"
        hit = self._hit_prefix(name, self.prefixes)
        if hit:
            return True, f"命中前缀 {hit}"
        return False, "未命中包含条件"

    def apply(self, tables) -> tuple:
        """
        输入库内全部表清单，返回 (参与统计的表, 未参与的表)。
        未参与的表带原因，用于日志留痕：谁被排除、为什么排除，一目了然。
        """
        kept, dropped = [], []
        for t in tables:
            ok, reason = self.decide(t)
            if ok:
                kept.append(t)
            else:
                dropped.append({"table": t, "reason": reason})
        return kept, dropped

    # ---------------- 提示与留痕 ----------------
    def rule_lines(self) -> list:
        """人读的规则说明，控制台与日志共用。"""
        lines = []
        if self.tables:
            lines.append(f"包含·指定表名：{'、'.join(self.tables)}")
        if self.prefixes:
            lines.append(f"包含·表名前缀：{'、'.join(self.prefixes)}")
        if self.exclude_tables:
            lines.append(f"排除·指定表名：{'、'.join(self.exclude_tables)}")
        if self.exclude_prefixes:
            lines.append(f"排除·表名前缀：{'、'.join(self.exclude_prefixes)}")
        if not lines:
            lines.append("全库统计（未设置任何筛选）")
        return lines

    def scope_text(self, catalog_size: int, kept_size: int) -> str:
        """一行话概括范围，报表和日志的「统计范围」栏用它。"""
        if self.is_all():
            return f"全库 {catalog_size} 张表"
        if self.has_include:
            head = f"筛选 {kept_size} 张表（库内共 {catalog_size} 张）"
        else:
            head = f"排除 {catalog_size - kept_size} 张后 {kept_size} 张表（库内共 {catalog_size} 张）"
        return head

    def requested_missing(self, catalog) -> list:
        """用户点名要统计、但库里不存在的表名（防手滑打错字静默少统计）。"""
        existing = {str(t).strip().lower() for t in catalog}
        return [t for t in self.tables if t.lower() not in existing]

    def to_dict(self, catalog_size: int, kept_size: int, dropped=None) -> dict:
        return {
            "来源": self.source,
            "是否全库": self.is_all(),
            "范围说明": self.scope_text(catalog_size, kept_size),
            "库内表数": catalog_size,
            "参与统计表数": kept_size,
            "未参与表数": len(dropped or []),
            "包含·指定表名": list(self.tables),
            "包含·前缀": list(self.prefixes),
            "排除·指定表名": list(self.exclude_tables),
            "排除·前缀": list(self.exclude_prefixes),
            "未参与表": list(dropped or []),
        }
