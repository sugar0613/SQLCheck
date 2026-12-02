# 变更记录

遵循「一版一标签」，每次改动都对应一个 Git tag，想回退直接 `git checkout vX.Y`。

## v3.2.0 — 只读红线

**安全（核心红线）**
- 新增 `src/sqlcheck/safety.py`：`is_read_only()` 只读校验、`GuardedCursor` 游标级强制拦截、`SqlAuditor` 逐条审计。
- 所有 SQL 首关键字仅限 `SELECT / SHOW / DESC / DESCRIBE / EXPLAIN / WITH`；命中 INSERT/UPDATE/DELETE/DROP/ALTER/CREATE/TRUNCATE/REPLACE/RENAME/GRANT/LOCK/CALL/SET/BEGIN/COMMIT 等关键字即在客户端拦截，不下发数据库。
- `MySQLAdapter` 全部游标改走 `_cursor()` 受保护出口，上层代码绕不过。
- 控制台新增「只读校验」结论行；工作日志新增第六节「只读校验（核心红线）」，人工确认栏增加只读确认项。

**测试**
- 新增 `tests/test_readonly.py`（命令 `python run.py readonly`）：7 组 29 项检查全通过。
  - 完整流程 47 条 SQL 全部 SELECT；
  - 跑前/跑后库文件 SHA-256、修改时间、表清单、行数、内容哈希、建表语句六项一致；
  - 故意下发的 6 类写/会话语句全部拦截且数据未变；
  - 源码 AST 静态扫描、会话语句检查、连接层防线、异常路径只读。

**文档**
- 新增 `docs/只读红线.md`（核心底线文档：声明、边界清单、三道防线、验证结果、违规处置、开发约束、发布检查清单）。
- README 置顶「核心红线」段落；使用说明新增只读保障与只读账号加固建议；开发说明新增"新增 SQL 必过校验"约定。

## v3.1.0 — 工程化重构

**结构**
- 源码统一收进 `src/sqlcheck/` 包，根目录只留 `run.py` 一个入口。
- 按职责拆模块：`paths`（路径）、`config`（配置）、`dbcore`（连库与口径）、`verifier`（核验）、`exporters`（报表）、`worklog`（日志）、`stats`（编排）、`cli`（命令行）、`mindmap`（绘图）。
- 运行产物统一落 `output/`，不再污染根目录；目录不存在自动创建。
- SQL 脚本移到 `sql/`，思维导图生成脚本从 `docs/` 移进包内，`docs/` 只放文档与配图。

**能力**
- 新增统一命令行：`stats` / `selftest` / `mindmap` / `version`，支持 `-q`、`--no-excel`、`--max-rounds`、`--mode`。
- 路径集中到 `paths.py`，换机器或换输出目录只改一个文件。

**文档**
- README 改为项目索引；新增 `docs/使用说明.md`、`docs/开发说明.md`、`docs/核验模块设计.md`、本 `CHANGELOG.md`。

**验证**
- 重构后回跑自测：24/24 项通过，数字与重构前一致（13 表 / 455 条 / 18 个附件）。

## v3.0.0 — 核验版

- 新增核验模块 `verifier.py`：逐表独立复算（`COUNT(1)` 子查询，另一条 SQL 路径）、独立分类实现、表目录差集查遗漏与重复、总数比对、最多 3 轮自动重算；修不回来判「未通过」，不把错数当结论。
- 主程序改为「统计 → 核验 → 导出 → 写日志」四段式，核验通过后用双方一致的记录导出。
- 新增 `dbcore.py` 适配层，主程序与核验模块共用接口但走不同计数路径；适配层可替换，测试用 SQLite 替身。
- 新增 `worklog.py`：每次运行自动生成 Markdown 工作日志，含核验过程、差异明细、人工确认栏。
- Excel 增加「核验差异」工作表；明细 CSV 增加「核验行数 / 核验一致」列。
- 新增 `tests/` 自测（7 场景 24 项）与 `docs/工作流程思维导图.png`。

## v2.0.0 — Excel 导出版

- 新增 Excel（.xlsx）报表导出：「明细统计」「汇总结果」双工作表，自适应列宽，文件名带库名与时间戳。
- 保留 CSV 导出；`pandas` / `openpyxl` 为可选依赖，缺失时仅跳过 Excel。
- 新增 `requirements.txt`。

## v1.0.0 — 首版

- 遍历全库表逐表精确 `COUNT(*)`，按业务/明细/附件/日志分类汇总，导出 CSV 明细与汇总。
- `db_stats.sql`：估算查询、精确语句生成、两个统计存储过程。
- 配置与版本管理：`config.ini` 本地隔离不入库，提供 `config.example.ini` 模板。
