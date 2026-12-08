# SQLCheck · MySQL 数据量与附件统计核验工具

> 给数据库做一次「体检」：一次跑出**全库数据总条数**和**文件 / 图片等附件总数**，
> 每个数字都由两条不同的 SQL 路径复算比对，核验不通过就不出结论。
> 全程只读、逐条审计、结果落 Excel。

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![MySQL](https://img.shields.io/badge/MySQL-5.7%20%2F%208.0-4479A1)
![License](https://img.shields.io/badge/License-MIT-3DA639)
![ReadOnly](https://img.shields.io/badge/SQL-ReadOnly-success)
![Version](https://img.shields.io/badge/version-3.4.2-informational)

---

## 这个项目解决什么问题

接手一个跑了几年的业务库，需要回答两个很朴素的问题：

1. **这个库里到底有多少条数据？**
2. **里面到底存了多少个文件 / 图片？**

看起来一句 `COUNT(*)` 就行，实际全是坑：

- 表太多、命名不统一，人工一张张数容易漏，也说不清「为什么是这些表」；
- 附件表常见「**一行多个文件**」的存法（`a.jpg,b.jpg`、JSON 数组、文件名+地址两列并存），
  按行数统计会少算；
- 反过来，由导入工具生成的附件明细表是「**一行一个文件**」，文件名里带个逗号就会被多算；
- 换个同事重跑一遍，数字对不上，谁也证明不了自己是对的。

所以做了这个工具：**把统计口径固化成代码，把「算得对不对」交给双路核验，把「有没有改库」交给只读审计。**

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 数据总条数 | 所选范围内所有基础表 `COUNT(*)` 精确求和（不用 `information_schema` 的估算值） |
| 附件总数 | 按「单元格内的文件个数」统计，支持 JSON 数组、中英文逗号/分号/顿号/竖线/换行分隔；标准附件明细表自动按行计 |
| 双路核验 | 主程序 `COUNT(*)`、核验侧 `COUNT(1)` 子查询，两条 SQL 路径独立复算；分类也各写一份独立实现，结果不一致自动重算（默认 3 轮） |
| 表范围筛选 | 单表 / 批量表名 / 前缀包含 / 表名与前缀排除，排除优先；范围会写进报表和日志，避免把子集当全库 |
| 只读红线 | 所有 SQL 在客户端校验，只放行 `SELECT / SHOW / DESC / EXPLAIN / WITH`，写操作不下发数据库；每次运行出审计结论 |
| 报表 | 明细 CSV、汇总 CSV、四工作表 Excel（筛选范围 / 明细统计 / 汇总结果 / 核验差异） |
| 留痕 | 每次运行生成一份九节工作日志，含环境、范围、逐表结果、核验结论、SQL 审计 |

## 工作流程

![工作流程思维导图](docs/工作流程思维导图.png)

一次运行依次做四件事：**定范围 → 逐表统计 → 核验复算 → 导出与留痕**，任何一步发现问题都会在结论里标出来。

## 30 秒上手

```bash
git clone <本仓库地址>
cd SQLCheck
pip install -r requirements.txt

# 复制空白模板，填上自己的数据库信息（模板里没有任何真实地址/账号/库名）
copy config.example.ini config.ini

python run.py            # 统计 + 核验 + 导出 + 写工作日志
```

`config.ini` 需要自己填这五项：

```ini
[mysql]
host =
port =
user =
password =
database =
```

> `config.ini` 已在 `.gitignore` 中，密码不会被提交；仓库里只有空白模板 `config.example.ini`。

跑完看两个地方：

- `output/` —— 明细 CSV、汇总 CSV、Excel 报表
- `工作日志/` —— 本次运行的工作日志

## 常用命令

| 命令 | 作用 |
| --- | --- |
| `python run.py` | 统计 + 核验 + 导出 + 工作日志 |
| `python run.py stats -q` | 同上，不打印逐表进度 |
| `python run.py stats --no-excel` | 只出 CSV |
| `python run.py stats --prefix demo_` | 只统计 `demo_` 前缀的表 |
| `python run.py stats --tables "a,b"` | 批量点名统计 |
| `python run.py stats --exclude-prefix sys_,gen_` | 全库但排除指定前缀 |
| `python run.py stats --attach-mode row` | 老口径（附件表一行记一个），用于和历史数字对照 |
| `python run.py list --prefix demo_` | 只预览会命中哪些表，不统计、不写文件 |
| `python run.py selftest` | 自测（SQLite 替身，不连真实库） |
| `python run.py attachtest` | 附件多文件场景测试 |
| `python run.py filtertest` | 筛选功能测试 |
| `python run.py readonly` | 只读红线测试（含"跑前跑后库文件不变"的硬证据） |
| `python run.py mindmap` | 重新生成流程图（需 Pillow） |

退出码：`0` 成功且核验通过；`1` 运行失败；`2` 核验未通过（数字不可用）。

## 只统计一部分表

```bash
python run.py list --prefix demo_                 # 先看会统计哪些表
python run.py stats --prefix demo_                # 只跑 demo_ 开头的表
python run.py stats --exclude-prefix sys_,gen_   # 全库，但排除 sys_、gen_
python run.py stats --tables "order,客户档案"      # 点名几张表
```

规则：包含（单表 / 批量 / 前缀）与排除（表名 / 前缀）可任意组合，**排除优先**；一条规则都不给就是全库。

## 核心口径

| 项目 | 口径 |
| --- | --- |
| 统计范围 | 默认全库；给了筛选规则则只统计命中表，报表与日志均标注范围 |
| 数据总条数 | 所选范围内所有基础表 `COUNT(*)` 之和（不含视图） |
| 附件总数量 | 表名以 `_file` 结尾的表，按**单元格内文件个数**累加；同一行多个附件字段取最大值，不重复计；带 `sha256/file_size/storage_key` 等六列的标准附件明细表按行计 |
| 附件对照指标 | 同时输出附件行数、有附件行数、单行多文件行数，便于人工核对 |
| 表分类优先级 | `_file` → 附件表；含 `log` → 日志表；含 `_detail` → 明细表；其余 → 业务表 |

口径的边界与已知限制见 [`docs/附件统计口径.md`](docs/附件统计口径.md)，
详细设计见 [`docs/核验模块设计.md`](docs/核验模块设计.md)、[`docs/开发说明.md`](docs/开发说明.md)。

## 只读红线

**本工具对目标数据库只有读权限：不改数据、不改结构、不改会话、不在库内留痕。**

- 全部 SQL 在客户端逐条校验，首关键字仅限 `SELECT / SHOW / DESC / EXPLAIN / WITH`；
- 每次运行自动审计并在工作日志留证：SQL 总数、类型分布、拦截数、写入对象（无）；
- 只读测试 29 项全绿，含「跑前跑后库文件哈希与修改时间不变」的硬证据；
- 建议给工具单独开一个只读账号，从数据库侧再上一把锁（语句见 [`docs/只读红线.md`](docs/只读红线.md)）。

## 质量与验证

所有验证都在 **SQLite 内存库替身**上完成，不连接任何真实业务库：

| 测试 | 覆盖内容 | 结果 |
| --- | --- | --- |
| `selftest` | 7 个场景：复杂表名、空表、宽表、故障注入、核验重算 | 24 / 24 |
| `attachtest` | 单行多文件、JSON 数组、文件名含逗号、标准附件明细表 | 40 / 40 |
| `filtertest` | 单表 / 批量 / 前缀 / 排除、范围标注、空范围提示 | 42 / 42 |
| `readonly` | 只读校验、写操作拦截、跑前跑后库文件不变 | 29 / 29 |

统计精度验收报告（含用例 A–D、精度边界、上线核对 SQL）：
[`docs/验收报告_统计精度_v3.4.1.md`](docs/验收报告_统计精度_v3.4.1.md)。

## 目录结构

```
SQLCheck/
├── run.py                      唯一入口
├── config.example.ini          空白配置模板（自己填）
├── requirements.txt            依赖清单
├── src/sqlcheck/
│   ├── paths.py                路径常量
│   ├── config.py               读取配置
│   ├── safety.py               只读防护：SQL 校验、审计、写操作拦截
│   ├── selector.py             表范围筛选
│   ├── dbcore.py               适配层与计数口径
│   ├── verifier.py             核验模块
│   ├── exporters.py            CSV / Excel 导出
│   ├── worklog.py              工作日志
│   ├── stats.py                主流程编排
│   ├── cli.py                  命令行参数
│   └── mindmap.py              流程图绘制
├── sql/                        纯 SQL 方案（Navicat 里直接跑）
├── tests/                      SQLite 替身与四套测试
├── docs/                       红线、使用、开发、口径、核验、验收报告
└── 工作日志/                    模板与运行留痕
```

## 版本里程碑

| 标签 | 内容 |
| --- | --- |
| `v1.0.0` | 基础版：全库条数统计 |
| `v2.0.0` | 支持 Excel 导出 |
| `v3.0.0` | 引入核验模块与工作日志 |
| `v3.1.0` | 工程化重构（`src` 包结构） |
| `v3.2.0` | 只读红线：SQL 审计 + 写操作拦截 |
| `v3.2.1` | 流程图补充只读防线 |
| `v3.3.0` | 表范围筛选（单表 / 批量 / 前缀 / 排除） |
| `v3.3.1` | 纯 SQL 版支持筛选 |
| `v3.4.0` | 附件按文件个数统计，修复单行多文件漏算 |
| `v3.4.1` | 标准附件明细表按行计，修复文件名含逗号多算 |
| `v3.4.2` | 配置模板全部清空、示例数据脱敏，适合对外发布 |

变更明细见 [`CHANGELOG.md`](CHANGELOG.md)。

## 声明

- 本工具**只读**，但仍请只在**你拥有或获得授权**的数据库上使用；
- 全部逻辑在本机运行，不向任何服务器上传数据，也不含任何真实库配置；
- 附件数字的口径依赖表结构与命名约定（`_file` 结尾、附件字段关键字），换一套业务系统前请先看 `docs/附件统计口径.md` 的边界说明；
- 报表数字用于核对与盘点，不构成任何形式的审计意见或法律结论。

## 许可

[MIT](LICENSE) © 2026 SQLCheck Authors
