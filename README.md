# SQLCheck — 数据库数据量 & 附件数量统计工具

统计 MySQL 库里**所有表的数据总条数**和**文件/图片等附件总量**，每个数字都要过一遍核验模块，核验不通过不出结论。

- 版本：**v3.4.1**
- 语言：Python 3.10+
- 入口：`run.py`

## 核心红线（不可协商）

**本工具对目标数据库只有读权限：不改数据、不改结构、不改会话、不在库内留痕。**

- 全部 SQL 在客户端逐条校验，首关键字仅限 `SELECT / SHOW / DESC / EXPLAIN / WITH`，命中任何写操作即在客户端拦截，不下发数据库；
- 每次运行自动审计并在工作日志第七节留证：SQL 总数、类型分布、拦截数、写入对象（无）；
- 只读测试 29 项全绿，含"跑前跑后库文件哈希与修改时间不变"的硬证据。

详见 [`docs/只读红线.md`](docs/只读红线.md)、[`tests/只读安全测试报告.md`](tests/只读安全测试报告.md)。

## 30 秒上手

```bash
pip install -r requirements.txt        # 装依赖（pymysql / pandas / openpyxl / pillow）
copy config.example.ini config.ini     # 复制配置模板，填账号密码库名
python run.py                          # 统计 + 核验 + 导出 + 写工作日志
```

跑完看两个地方：

- `output/` —— 明细 CSV、汇总 CSV、Excel 报表
- `工作日志/` —— 本次运行的工作日志（生成后请补第九节人工确认）

## 只统计一部分表

库里混着 `sys_`、`imp_`、`gen_` 这类前缀时，不必全库跑完再手工挑：

```bash
python run.py list --prefix imp_                 # 先预览：哪些表会被统计（只读，不统计不写文件）
python run.py stats --prefix imp_                # 只统计 imp_ 开头的表
python run.py stats --exclude-prefix sys_,gen_   # 全库但排除 sys_、gen_
python run.py stats --tables "order,客户档案"      # 点名几张三统计
```

规则：包含（单表 / 批量 / 前缀）与排除（表名 / 前缀）可任意组合，**排除优先**；一条规则都不给就是全库。
范围会写进控制台、汇总表和工作日志第二节，核验模块同步收窄范围，不会把被排除的表误判成「漏表」。

## 目录结构

```
SQLCheck/
├── run.py                  ← 唯一入口（python run.py）
├── config.example.ini      配置模板（复制成 config.ini 后填写）
├── config.ini              本地配置，含密码，不入库
├── requirements.txt        依赖清单
├── README.md               本文件：项目索引
├── CHANGELOG.md            版本变更记录
│
├── src/sqlcheck/           ← 全部业务代码
│   ├── __init__.py         包说明与对外接口
│   ├── paths.py            路径常量（改目录只改这里）
│   ├── config.py           读取 config.ini
│   ├── safety.py           ← 只读防护：SQL 校验、审计记账、写操作拦截
│   ├── selector.py         ← 表范围筛选（单表 / 批量 / 前缀 / 排除）
│   ├── dbcore.py           适配层 + 计数口径（classify / count_strict / count_deep）
│   ├── verifier.py         核验模块
│   ├── exporters.py        CSV / Excel 导出
│   ├── worklog.py          工作日志生成
│   ├── stats.py            主流程编排（run）
│   ├── cli.py              命令行参数
│   └── mindmap.py          思维导图绘制
│
├── sql/db_stats.sql        纯 SQL 方案（Navicat 里直接跑，全库）
├── sql/db_stats_by_prefix.sql  纯 SQL 方案（支持单表/批量/前缀/排除）
├── tests/
│   ├── fake_db.py          SQLite 内存库替身 + 故障注入
│   ├── run_selftest.py     7 场景 24 项自测
│   ├── test_selector.py    10 组 42 项筛选功能测试
│   ├── test_readonly.py    7 组 29 项只读红线测试
│   ├── 自测报告.md         最近一次自测结果
│   ├── 筛选测试报告.md      最近一次筛选测试结果
│   └── 只读安全测试报告.md  最近一次只读测试结果
├── docs/
│   ├── 只读红线.md         核心底线：只读约束、验证方式、违规处置
│   ├── 使用说明.md         怎么配、怎么跑、怎么筛、报错怎么查
│   ├── 开发说明.md         架构、模块职责、常见改动怎么下手
│   ├── 筛选功能说明.md      三种统计方式与排除规则详解
│   ├── 核验模块设计.md     核验规则与重算策略
│   └── 工作流程思维导图.png
├── output/                 运行产物（自动创建，不入库）
└── 工作日志/               每次运行的工作日志 + 模板
```

## 常用命令

| 命令 | 作用 |
| --- | --- |
| `python run.py` | 统计 + 核验 + 导出 + 工作日志 |
| `python run.py stats -q` | 同上，但不打印逐表进度 |
| `python run.py stats --no-excel` | 只出 CSV，跳过 Excel |
| `python run.py stats --max-rounds 5` | 核验不一致时最多重算 5 轮 |
| `python run.py stats --prefix imp_` | 只统计 `imp_` 前缀的表 |
| `python run.py stats --tables "a,b"` | 批量点名统计 |
| `python run.py stats --exclude-prefix sys_,gen_` | 排除指定前缀 |
| `python run.py list --prefix imp_` | 预览筛选会命中哪些表（只读，不统计不写文件） |
| `python run.py selftest` | 跑自测（SQLite 替身，不连真实库） |
| `python run.py filtertest` | 跑筛选功能测试（SQLite 替身） |
| `python run.py readonly` | 跑只读红线测试（证明不改库、不留痕） |
| `python run.py mindmap` | 重新生成思维导图（需 Pillow） |
| `python run.py version` | 查看版本 |

退出码：`0` 成功且核验通过；`1` 运行失败；`2` 核验未通过（数字不可用）。

## 文档导航

- **红线先看这个**：只读约束、边界、违规处置 → [`docs/只读红线.md`](docs/只读红线.md)
- 第一次用、要配环境、报错看不懂 → [`docs/使用说明.md`](docs/使用说明.md)
- 要改代码、加字段、改分类规则 → [`docs/开发说明.md`](docs/开发说明.md)
- 想弄清核验怎么判、为什么判未通过 → [`docs/核验模块设计.md`](docs/核验模块设计.md)
- 不想用 Python、只想在 Navicat 里跑 → [`sql/db_stats.sql`](sql/db_stats.sql)（全库）、[`sql/db_stats_by_prefix.sql`](sql/db_stats_by_prefix.sql)（支持筛选）
- 只想统计 `imp_` 这类部分表 → [`docs/筛选功能说明.md`](docs/筛选功能说明.md)
- 版本变化 → [`CHANGELOG.md`](CHANGELOG.md)

## 核心口径（改之前先确认）

| 项目 | 口径 |
| --- | --- |
| 统计范围 | 默认全库；给了筛选规则则只统计命中表，报表与日志均标注范围，避免把子集当全库 |
| 数据总条数 | 所选范围内所有基础表 `COUNT(*)` 之和（不含视图） |
| 附件总数量 | 所选范围内表名以 `_file` 结尾的表，按**单元格内的文件个数**累加（v3.4 起）。一行一个文件时等于行数；一行多文件（逗号/分号/竖线/顿号/换行分隔，或 JSON 数组）逐个计；同一行多个附件字段（如文件名+地址）取最大值，不重复计。带 `sha256/file_size/storage_key` 等六列的**标准附件明细表**（导入工具生成）直接按行计，避免文件名里的逗号被误判 |
| 附件对照指标 | 同时输出附件行数、有附件行数、单行多文件行数，便于人工核对 |
| 表分类优先级 | `_file` → 附件表；含 `log` → 日志表；含 `_detail` → 明细表；其余 → 业务表 |

> 老口径（`_file` 表每行记 1 个）可用 `python run.py stats --attach-mode row` 复现，用于和历史数字对照。
> 口径细则见 [`docs/附件统计口径.md`](docs/附件统计口径.md)。

聚合口径集中定义在 `src/sqlcheck/dbcore.py` 顶部常量，改一处全项目生效。

