# -*- coding: utf-8 -*-
"""
verifier.py —— 数据核验模块（v3.0）
================================================================
解决什么问题：
    表结构复杂时（分区表、视图混入、统计中途报错、脚本漏表/重复统计），
    只跑一遍 COUNT 很容易出现「少算」「重算」「分类错」而没人发现。
    本模块对主程序做一次独立的第二遍核验，全部对齐后才允许输出结论。

三条硬要求对应实现：
    要求1  跟随主程序，逐表深层复核，有遗漏则记录并统计遗漏量
           -> observe() 对每张表独立复算；finalize() 用独立目录快照做集合差集求遗漏，
              遗漏表由核验侧自己计数并计入 verify_total（遗漏量优先相加）。
    要求2  主程序每统计完一张表，核验模块同时计数并分类
           -> 主循环每张表结束就调用 observe(table, rows, role)，
              核验侧用 count_deep() 另一条 SQL 路径复算，并用独立实现的分类函数分类。
    要求3  核验总数与主程序总数对比，不相等则重新统计
           -> finalize() 逐表比对 + 总数比对，不一致进入重算轮（默认最多 3 轮）；
              重算后仍不一致则判定「未通过」，明确报错而不是把错数当结论输出。

差异类型（kind）：
    missing         主程序漏掉的表
    duplicate       主程序重复统计的表
    count_mismatch  同一张表两边条数不一致
    role_mismatch   两边分类结果不一致
    extra           主程序统计了、但库目录里不存在的表
    verify_error    核验侧自身计数失败
    main_error      主程序统计该表时失败（导致遗漏）
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .dbcore import ROLE_LABELS, classify, classify_independent, count_files_independent

# 核验侧独立的一份「标准附件明细表」判据（顺序与主程序不同，避免两边共用同一个常量被一起改错）
FILE_ENTITY_COLUMNS_VERIFY = ("sort_order", "file_size", "sha256", "storage_key",
                              "stored_filename", "original_filename")


@dataclass
class Issue:
    kind: str
    table: str
    detail: str
    main_rows: int | None = None
    verify_rows: int | None = None

    @property
    def kind_label(self) -> str:
        return {
            "missing": "遗漏表",
            "duplicate": "重复统计",
            "count_mismatch": "条数不一致",
            "attach_mismatch": "附件数不一致",
            "role_mismatch": "分类不一致",
            "extra": "多余表",
            "verify_error": "核验失败",
            "main_error": "主程序统计失败",
        }.get(self.kind, self.kind)


@dataclass
class VerifyResult:
    passed: bool
    rounds: int
    main_total: int
    verify_total: int
    omitted_rows: int
    max_rounds: int = 3
    history_issues: list = field(default_factory=list)   # 历轮发现过的差异（含已修复）
    omission_tables: list = field(default_factory=list)  # 累计发现过的遗漏表
    issues: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    duplicates: list = field(default_factory=list)
    mismatches: list = field(default_factory=list)
    attach_mismatches: list = field(default_factory=list)
    role_mismatches: list = field(default_factory=list)
    extra: list = field(default_factory=list)
    failed_tables: list = field(default_factory=list)
    records: list = field(default_factory=list)
    observations: dict = field(default_factory=dict)
    attach_observations: dict = field(default_factory=dict)
    events: list = field(default_factory=list)
    catalog_size: int = 0

    @property
    def verdict(self) -> str:
        return "通过" if self.passed else "未通过"


class Verifier:
    """数据核验模块。主程序持有一个实例，逐表喂数据，最后取结论。"""

    def __init__(self, adapter, max_rounds: int = 3, selector=None, attach_mode: str = "file"):
        self.adapter = adapter
        self.max_rounds = max(1, int(max_rounds))
        self.selector = selector            # 表范围（None = 全库），核验必须与主程序同一范围
        self.attach_mode = attach_mode      # 附件口径：file=按文件个数 / row=按行
        self.catalog: list = []          # 独立拿到的表目录快照（已按范围筛选）
        self.raw_catalog: list = []      # 库内全部表（未筛选），用于日志说明
        self.excluded: list = []         # 被用户主动排除的表 + 原因
        self.observations: dict = {}     # 表名 -> {rows, role, main_rows, main_role, at}
        self.attach_observations: dict = {}  # 附件表 -> {files, main_files, error, at}
        self.main_failures: dict = {}    # 主程序统计失败的表 -> 错误信息
        self.events: list = []

    # ---------------- 要求1/2：逐表跟随复算 ----------------
    def snapshot_catalog(self) -> list:
        """
        独立读取一次表目录（与主程序的表清单分开取，防止两边共用同一份错清单）。
        读完后按同一份筛选规则收窄，保证「遗漏表」只在所选范围内判定。
        """
        self.raw_catalog = list(self.adapter.list_tables())
        if self.selector is None:
            self.catalog = list(self.raw_catalog)
            self.excluded = []
            self.events.append(f"核验侧独立读取表目录：{len(self.catalog)} 张表（全库）")
            return self.catalog

        self.catalog, self.excluded = self.selector.apply(self.raw_catalog)
        scope = self.selector.scope_text(len(self.raw_catalog), len(self.catalog))
        self.events.append(
            f"核验侧独立读取表目录：库内 {len(self.raw_catalog)} 张，"
            f"按筛选范围取 {len(self.catalog)} 张（{scope}）；"
            f"主动排除 {len(self.excluded)} 张不参与核验"
        )
        return self.catalog

    def observe(self, table: str, main_rows: int, main_role: str) -> int | None:
        """
        主程序统计完一张表后立即调用：
          - 用 count_deep()（另一条 SQL 路径）独立复算行数
          - 用 classify_independent() 独立分类
        返回核验侧算出的行数，失败返回 None。
        """
        entry = {
            "rows": None,
            "role": classify_independent(table),
            "main_rows": main_rows,
            "main_role": main_role,
            "at": datetime.now().strftime("%H:%M:%S"),
            "error": None,
        }
        try:
            entry["rows"] = int(self.adapter.count_deep(table))
        except Exception as exc:  # 核验侧自身失败也要留痕
            entry["error"] = str(exc)
            self.events.append(f"核验复算失败：{table} -> {exc}")
        self.observations[table] = entry
        return entry["rows"]

    def observe_failure(self, table: str, error: str) -> None:
        """主程序统计某张表失败时登记，后续会体现为「遗漏表」。"""
        self.main_failures[table] = error
        self.events.append(f"主程序统计失败：{table} -> {error}")

    # ---------------- 附件数独立复算（v3.4） ----------------
    def observe_attach(self, table: str, main_files: int, columns) -> int | None:
        """
        主程序算完一张附件表的文件数后立即调用，核验侧用另一份实现复算。

        主程序与核验侧的差别：
          - 解析函数不同：count_files_in_cell()（逐个 replace） vs count_files_independent()（正则）
          - 取数方式不同：主程序随统计流程一次取回，核验侧单独再 SELECT 一遍
        两边都能算错同一处的概率很低，不一致就会被记为「附件数不一致」。
        """
        entry = {
            "files": None,
            "main_files": main_files,
            "at": datetime.now().strftime("%H:%M:%S"),
            "error": None,
        }
        try:
            entry["files"] = self._recount_attach(table, columns)
        except Exception as exc:  # 核验侧自身失败也要留痕
            entry["error"] = str(exc)
            self.events.append(f"附件数复算失败：{table} -> {exc}")
        self.attach_observations[table] = entry
        return entry["files"]

    def _recount_attach(self, table: str, columns) -> int:
        """按附件口径独立算一遍文件数。"""
        if self.attach_mode != "file":
            return int(self.adapter.count_deep(table))
        # 先独立读一遍列结构：标准附件明细表（一行一条文件记录）按行计
        try:
            all_cols = list(self.adapter.list_columns(table))
        except Exception:
            all_cols = []
        if self._is_file_entity_table(all_cols):
            return int(self.adapter.count_deep(table))
        cols = [c for c in (columns or []) if c]
        if not cols:
            return 0
        total = 0
        for row in self.adapter.iter_rows(table, cols):
            total += max((count_files_independent(v) for v in row), default=0)
        return total

    @staticmethod
    def _is_file_entity_table(columns) -> bool:
        """核验侧的结构判据：6 个特征列齐全即认为一行一个文件。"""
        cols = {c.lower() for c in (columns or [])}
        return set(FILE_ENTITY_COLUMNS_VERIFY).issubset(cols)

    # ---------------- 要求3：总数对比 + 不一致重算 ----------------
    def finalize(self, main_records: list, rebuild_record=None) -> VerifyResult:
        """
        main_records：主程序已统计出的记录（dict，至少含 table/role/rows）
        rebuild_record：回补函数，给表名返回一条完整记录（含列信息/附件字段），
                        核验发现遗漏或需要重算时由主程序按原口径重跑一次
        """
        records = [dict(r) for r in main_records]
        issues: list = []
        history_issues: list = []
        omission_seen: dict = {}
        rounds = 0

        while True:
            rounds += 1
            main_map, duplicates = self._index(records)
            missing = [t for t in self.catalog if t not in main_map]
            extra = [t for t in main_map if t not in self.catalog]

            # ---- 遗漏表：核验侧自己统计并计入（遗漏量优先相加） ----
            for t in missing:
                entry = self.observations.get(t)
                if entry is None or entry.get("rows") is None:
                    entry = {
                        "rows": None,
                        "role": classify_independent(t),
                        "main_rows": None,
                        "main_role": None,
                        "at": datetime.now().strftime("%H:%M:%S"),
                        "error": None,
                    }
                    try:
                        entry["rows"] = int(self.adapter.count_deep(t))
                    except Exception as exc:
                        entry["error"] = str(exc)
                    self.observations[t] = entry
                if entry["rows"] is not None:
                    omission_seen.setdefault(t, int(entry["rows"]))

            # ---- 逐表比对条数与分类 ----
            mismatches, role_mismatches, attach_mismatches = [], [], []
            for t in self.catalog:
                if t in missing:
                    continue
                obs = self.observations.get(t)
                if obs is None or obs.get("rows") is None:
                    # 主程序统计过、核验侧却没有样本：补一次独立复算
                    obs = self.observations.get(t) or {}
                    try:
                        obs["rows"] = int(self.adapter.count_deep(t))
                        obs["role"] = obs.get("role") or classify_independent(t)
                    except Exception as exc:
                        obs["error"] = str(exc)
                    self.observations[t] = obs
                if obs.get("rows") is None:
                    continue
                if int(main_map[t]["rows"]) != int(obs["rows"]):
                    mismatches.append(
                        {
                            "table": t,
                            "main": int(main_map[t]["rows"]),
                            "verify": int(obs["rows"]),
                            "diff": int(obs["rows"]) - int(main_map[t]["rows"]),
                        }
                    )
                if obs.get("role") and obs["role"] != main_map[t].get("role"):
                    role_mismatches.append(
                        {
                            "table": t,
                            "main": ROLE_LABELS.get(main_map[t].get("role"), main_map[t].get("role")),
                            "verify": ROLE_LABELS.get(obs["role"], obs["role"]),
                        }
                    )

                # ---- 附件表：核对「文件个数」----
                if main_map[t].get("role") == "attach":
                    cols = [c for c in str(main_map[t].get("attach_cols") or "").split(",") if c]
                    a_obs = self.attach_observations.get(t)
                    if a_obs is None or a_obs.get("files") is None:
                        try:
                            files = self._recount_attach(t, cols)
                            err = None
                        except Exception as exc:
                            files, err = None, str(exc)
                            self.events.append(f"附件数复算失败：{t} -> {exc}")
                        a_obs = a_obs or {"main_files": main_map[t].get("attach_files")}
                        a_obs["files"] = files
                        a_obs["error"] = err
                        a_obs.setdefault("at", datetime.now().strftime("%H:%M:%S"))
                        self.attach_observations[t] = a_obs
                    main_files = int(main_map[t].get("attach_files") or 0)
                    if a_obs.get("files") is None:
                        attach_mismatches.append(
                            {"table": t, "main": main_files, "verify": None,
                             "diff": 0, "error": a_obs.get("error") or "复算失败"}
                        )
                    elif int(a_obs["files"]) != main_files:
                        attach_mismatches.append(
                            {
                                "table": t,
                                "main": main_files,
                                "verify": int(a_obs["files"]),
                                "diff": int(a_obs["files"]) - main_files,
                                "error": None,
                            }
                        )

            issues = self._build_issues(
                missing, duplicates, mismatches, role_mismatches, extra,
                verify_errors=[t for t in self.catalog
                               if self.observations.get(t, {}).get("rows") is None],
                attach_mismatches=attach_mismatches,
            )
            if issues:
                history_issues.extend(issues)

            main_total = sum(int(r["rows"]) for r in records if r["table"] in self.catalog)
            verify_total = sum(
                int(self.observations[t]["rows"])
                for t in self.catalog
                if self.observations.get(t, {}).get("rows") is not None
            )

            all_covered = (
                len(self.observations) >= len(self.catalog)
                and all(self.observations.get(t, {}).get("rows") is not None for t in self.catalog)
            )
            passed = (
                not missing and not duplicates and not mismatches
                and not role_mismatches and not extra and all_covered
                and not attach_mismatches
            )

            self.events.append(
                f"第 {rounds} 轮核验：目录 {len(self.catalog)} 张 / 主程序 {len(main_map)} 张 / "
                f"主程序合计 {main_total} 条 / 核验合计 {verify_total} 条 / "
                f"遗漏 {len(missing)} / 重复 {len(duplicates)} / 不一致 {len(mismatches)} / "
                f"附件数不一致 {len(attach_mismatches)} -> "
                f"{'通过' if passed else '不通过'}"
            )

            if passed or rounds >= self.max_rounds:
                break

            # ---- 重新统计：遗漏表回补、不一致表双路重算 ----
            self._repair(missing, mismatches, records, rebuild_record,
                         attach_mismatches=attach_mismatches)

        # ---- 结论 ----
        if passed:
            # 以核验后的记录为准，保证导出的数字是双方一致的
            records = [
                r for r in records if r["table"] in self.catalog
            ]
        result = VerifyResult(
            passed=passed,
            rounds=rounds,
            main_total=main_total,
            verify_total=verify_total,
            omitted_rows=sum(omission_seen.values()),
            max_rounds=self.max_rounds,
            history_issues=history_issues,
            omission_tables=sorted(omission_seen),
            issues=issues,
            missing=missing,
            duplicates=duplicates,
            mismatches=mismatches,
            attach_mismatches=attach_mismatches,
            role_mismatches=role_mismatches,
            extra=extra,
            failed_tables=[t for t in self.main_failures],
            records=records,
            observations=self.observations,
            attach_observations=dict(self.attach_observations),
            events=list(self.events),
            catalog_size=len(self.catalog),
        )
        return result

    # ---------------- 内部工具 ----------------
    @staticmethod
    def _index(records: list):
        """按表名索引记录，同时找出重复统计的表。"""
        main_map, duplicates = {}, []
        for r in records:
            name = r["table"]
            if name in main_map:
                duplicates.append(name)
            else:
                main_map[name] = r
        return main_map, duplicates

    @staticmethod
    def _build_issues(missing, duplicates, mismatches, role_mismatches, extra,
                      verify_errors=None, attach_mismatches=None) -> list:
        issues = []
        for t in missing:
            issues.append(Issue("missing", t, "主程序未统计到该表，已由核验模块补算"))
        for t in duplicates:
            issues.append(Issue("duplicate", t, "同一张表被统计了多次"))
        for m in mismatches:
            issues.append(
                Issue(
                    "count_mismatch",
                    m["table"],
                    f"主程序 {m['main']} 条 / 核验 {m['verify']} 条，差 {m['diff']:+d} 条",
                    main_rows=m["main"],
                    verify_rows=m["verify"],
                )
            )
        for m in role_mismatches:
            issues.append(
                Issue("role_mismatch", m["table"], f"主程序判定 {m['main']} / 核验判定 {m['verify']}")
            )
        for m in (attach_mismatches or []):
            if m.get("error"):
                detail = f"附件数无法复算：{m['error']}"
            else:
                detail = f"主程序 {m['main']} 个文件 / 核验 {m['verify']} 个，差 {m['diff']:+d} 个"
            issues.append(Issue("attach_mismatch", m["table"], detail,
                                main_rows=m.get("main"), verify_rows=m.get("verify")))
        for t in extra:
            issues.append(Issue("extra", t, "库目录中不存在该表，疑似脏记录"))
        for t in (verify_errors or []):
            issues.append(
                Issue("verify_error", t, "核验侧复算失败，该表条数无法确认，不能判为通过")
            )
        return issues

    def _repair(self, missing, mismatches, records, rebuild_record,
                attach_mismatches=None) -> None:
        """重新统计：遗漏表回补、不一致表（条数/附件数）重跑主口径与核验口径。"""
        targets = list(missing) + [m["table"] for m in mismatches]
        for m in (attach_mismatches or []):
            if m["table"] not in targets:
                targets.append(m["table"])
        if not targets:
            return
        self.events.append(f"触发重新统计：{len(targets)} 张表 -> {', '.join(targets[:8])}"
                           + (" ..." if len(targets) > 8 else ""))

        for t in targets:
            # 1) 主程序口径重跑（拿到完整记录）
            new_rec = None
            if rebuild_record is not None:
                try:
                    new_rec = rebuild_record(t)
                except Exception as exc:
                    self.main_failures[t] = str(exc)
                    self.events.append(f"重算失败：{t} -> {exc}")
            elif t in missing:
                new_rec = {"table": t, "role": classify(t), "rows": None}

            if new_rec is not None and new_rec.get("rows") is not None:
                replaced = False
                for i, r in enumerate(records):
                    if r["table"] == t:
                        records[i] = new_rec
                        replaced = True
                        break
                if not replaced:
                    records.append(new_rec)

            # 2) 核验口径重算
            try:
                v_rows = int(self.adapter.count_deep(t))
            except Exception as exc:
                v_rows = None
                self.events.append(f"核验重算失败：{t} -> {exc}")
            entry = self.observations.get(t, {})
            entry["rows"] = v_rows
            entry.setdefault("role", classify_independent(t))
            entry["at"] = datetime.now().strftime("%H:%M:%S")
            self.observations[t] = entry

            # 3) 附件数按新记录重算一遍（列名用重算后的记录，避免沿用旧列清单）
            if new_rec is not None and new_rec.get("role") == "attach":
                cols = [c for c in str(new_rec.get("attach_cols") or "").split(",") if c]
                try:
                    files = self._recount_attach(t, cols)
                    err = None
                except Exception as exc:
                    files, err = None, str(exc)
                    self.events.append(f"附件数重算失败：{t} -> {exc}")
                self.attach_observations[t] = {
                    "files": files,
                    "main_files": new_rec.get("attach_files"),
                    "error": err,
                    "at": datetime.now().strftime("%H:%M:%S"),
                }
