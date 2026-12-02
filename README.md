# SQLCheck — 数据库数据量与附件统计工具

统计 MySQL 数据库中：
1. 所有表的数据总条数（逐表 `COUNT(*)`，精确值）
2. 文件/图片等附件的总数量（按 `_file` 结尾的附件表行数统计）

## 目录结构

```
SQLCheck/
├── db_stats.py          # Python 统计工具（逐表 COUNT，导出 CSV + Excel）
├── db_stats.sql         # 纯 SQL 统计脚本（估算版 / 精确版 / 存储过程版）
├── requirements.txt     # Python 依赖清单
├── config.example.ini   # 数据库配置模板（复制为 config.ini 后填写）
├── config.ini           # 本地配置（含密码，已被 .gitignore 忽略，不入库）
├── table_stats.csv      # 运行产物：每表明细（自动生成，不入库）
├── summary.csv          # 运行产物：汇总结果（自动生成，不入库）
└── *_数据统计结果_*.xlsx # 运行产物：Excel 报表（自动生成，不入库）
```

## 环境依赖

- Python 3.10+
- 依赖库：`pymysql`、`pandas`、`openpyxl`

```bash
pip install -r requirements.txt
```

> 若未安装 `pandas` / `openpyxl`，工具仍可正常导出 CSV，仅跳过 Excel 报表。

## 使用步骤（Python 工具）

1. 复制配置模板：
   ```bash
   copy config.example.ini config.ini
   ```
2. 打开 `config.ini`，填写本地数据库的 `user` / `password` / `database`。
3. 运行统计：
   ```bash
   python db_stats.py
   ```
4. 控制台输出分类汇总；同目录生成：
   - `table_stats.csv`：每张表的表名、类型、行数、附件字段、非空附件数
   - `summary.csv`：表总数、总条数、各类表合计、附件总数
   - `{库名}_数据统计结果_时间戳.xlsx`：Excel 报表，含「明细统计」「汇总结果」两个工作表

## 表分类规则

| 类型 | 判定规则 | 示例 |
| --- | --- | --- |
| 附件表 | 表名以 `_file` 结尾 | `imp_xxx_file` |
| 日志表 | 表名含 `log` | `imp_xxx_workflow_log` |
| 明细表 | 表名含 `_detail` | `imp_xxx_detail_1` |
| 业务表 | 其余表 | `imp_xxx` |

> 附件数量口径：附件表每一行记为 1 个附件记录。

## 纯 SQL 方案

不想跑 Python 时，可直接在 Navicat 中执行 `db_stats.sql`：
- **估算版**：基于 `information_schema.TABLE_ROWS`，秒出结果，InnoDB 下为近似值。
- **精确版**：先执行 `SET SESSION group_concat_max_len = 10240000;`，再用生成语句拼出逐表 `COUNT(*)` 的 SQL，复制结果执行。
- **存储过程版**：`sp_count_all_rows(库名)` 统计总条数，`sp_count_attach_rows(库名)` 统计附件数。

## 版本记录

### v2.0（Excel 导出版）
- 新增 Excel（.xlsx）报表导出：「明细统计」「汇总结果」双工作表，按内容自适应列宽，文件名带库名与时间戳。
- 保留原有 CSV 导出；`pandas` / `openpyxl` 为可选依赖，缺失时仅跳过 Excel，不影响 CSV。
- 新增 `requirements.txt` 依赖清单。

### v1.0（首版）
- Python 工具：遍历全库表逐表精确 COUNT，按业务/明细/附件/日志分类汇总，导出 CSV 明细与汇总。
- SQL 脚本：估算查询、精确语句生成、两个统计存储过程。
- 配置与版本管理：`config.ini` 本地隔离不入库，提供 `config.example.ini` 模板。
