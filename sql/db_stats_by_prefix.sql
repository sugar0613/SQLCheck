-- =====================================================================
-- SQLCheck 纯 SQL 版：按「表名 / 表名前缀」筛选后统计条数与附件数
-- 适用：MySQL 5.7 / 8.x，Navicat、DataGrip、命令行均可
-- 特点：
--   * 只读：全文仅 SELECT 与 SET（会话变量），不改数据、不改结构、不建对象
--   * 支持三种统计方式：指定单表 / 批量表名 / 表名前缀
--   * 支持两种排除：排除表名 / 排除前缀（排除优先）
--   * 先看「范围预览」，确认命中哪些表，再算数
-- 用法：改下面参数区的 5 个值，然后按小节顺序执行
-- =====================================================================


-- ---------------------------------------------------------------------
-- 0. 参数区（只改这里）
-- ---------------------------------------------------------------------
SET @db               = 'your_database';   -- 要统计的库名
SET @include_tables   = '';             -- 指定表名，逗号分隔，例：'order,客户档案'
SET @include_prefixes = 'imp_';         -- 表名前缀，逗号分隔，例：'imp_' 或 'imp_,sys_'
SET @exclude_tables   = '';             -- 排除的表名，逗号分隔，例：'order'
SET @exclude_prefixes = '';             -- 排除的前缀，逗号分隔，例：'sys_,gen_'

-- 说明：一条包含规则都不给（两个 include 都为空）= 全库统计；只给 exclude = 全库减去排除项。

-- 生成前缀匹配的正则（避免 LIKE 里 _ 被当通配符；空值用不可能命中的占位符）
SET @inc_re = CONCAT('^(', REPLACE(REPLACE(REPLACE(IFNULL(NULLIF(@include_prefixes, ''), '##none##'), ',', '|'), '，', '|'), ' ', ''), ')');
SET @exc_re = CONCAT('^(', REPLACE(REPLACE(REPLACE(IFNULL(NULLIF(@exclude_prefixes, ''), '##none##'), ',', '|'), '，', '|'), ' ', ''), ')');

-- 表名清单去掉空格、把中文逗号换成英文逗号，避免 FIND_IN_SET 因空格匹配不上
SET @inc_tbls = REPLACE(REPLACE(IFNULL(@include_tables, ''), ' ', ''), '，', ',');
SET @exc_tbls = REPLACE(REPLACE(IFNULL(@exclude_tables, ''), ' ', ''), '，', ',');

-- 放宽 GROUP_CONCAT 长度（表很多时否则生成语句会被截断）。
-- 仅影响当前会话，不写库、不持久化。
SET SESSION group_concat_max_len = 10240000;


-- ---------------------------------------------------------------------
-- 1. 范围预览：每张表「统计 / 不统计」及原因（先跑这个）
-- ---------------------------------------------------------------------
SELECT
    t.表名,
    t.表类型,
    CASE WHEN t.判定 IN ('full', 'inc_table', 'inc_prefix') THEN '统计' ELSE '不统计' END AS 是否统计,
    CASE t.判定
        WHEN 'full'       THEN '全库统计（未设筛选）'
        WHEN 'inc_table'  THEN '指定表名命中'
        WHEN 'inc_prefix' THEN CONCAT('命中前缀 ', @include_prefixes)
        WHEN 'exc_table'  THEN '命中排除表名'
        WHEN 'exc_prefix' THEN CONCAT('命中排除前缀 ', @exclude_prefixes)
        ELSE '未命中包含条件'
    END AS 判定原因
FROM (
    SELECT
        TABLE_NAME AS 表名,
        CASE
            WHEN RIGHT(TABLE_NAME, 5) = '_file'        THEN '附件表'
            WHEN INSTR(LOWER(TABLE_NAME), 'log') > 0   THEN '日志表'
            WHEN INSTR(LOWER(TABLE_NAME), '_detail') > 0 THEN '明细表'
            ELSE '业务表'
        END AS 表类型,
        CASE
            WHEN @exc_tbls <> ''
                 AND FIND_IN_SET(TABLE_NAME, @exc_tbls) > 0            THEN 'exc_table'
            WHEN @exclude_prefixes <> ''
                 AND TABLE_NAME REGEXP @exc_re                               THEN 'exc_prefix'
            WHEN @inc_tbls = '' AND @include_prefixes = ''             THEN 'full'
            WHEN @inc_tbls <> ''
                 AND FIND_IN_SET(TABLE_NAME, @inc_tbls) > 0            THEN 'inc_table'
            WHEN @include_prefixes <> ''
                 AND TABLE_NAME REGEXP @inc_re                               THEN 'inc_prefix'
            ELSE 'miss'
        END AS 判定
    FROM information_schema.TABLES
    WHERE TABLE_SCHEMA = @db
      AND TABLE_TYPE = 'BASE TABLE'
) t
ORDER BY 是否统计 DESC, t.表名;


-- 1.1 数量核对：库内共几张、参与统计几张、未参与几张
SELECT
    COUNT(*)                                                                   AS 库内表数,
    SUM(CASE WHEN 判定 IN ('full', 'inc_table', 'inc_prefix') THEN 1 ELSE 0 END) AS 参与统计表数,
    SUM(CASE WHEN 判定 NOT IN ('full', 'inc_table', 'inc_prefix') THEN 1 ELSE 0 END) AS 未参与表数
FROM (
    SELECT
        CASE
            WHEN @exc_tbls <> ''
                 AND FIND_IN_SET(TABLE_NAME, @exc_tbls) > 0            THEN 'exc_table'
            WHEN @exclude_prefixes <> ''
                 AND TABLE_NAME REGEXP @exc_re                               THEN 'exc_prefix'
            WHEN @inc_tbls = '' AND @include_prefixes = ''             THEN 'full'
            WHEN @inc_tbls <> ''
                 AND FIND_IN_SET(TABLE_NAME, @inc_tbls) > 0            THEN 'inc_table'
            WHEN @include_prefixes <> ''
                 AND TABLE_NAME REGEXP @inc_re                               THEN 'inc_prefix'
            ELSE 'miss'
        END AS 判定
    FROM information_schema.TABLES
    WHERE TABLE_SCHEMA = @db
      AND TABLE_TYPE = 'BASE TABLE'
) x;


-- ---------------------------------------------------------------------
-- 2. 估算版（秒出，InnoDB 下 TABLE_ROWS 为近似值，只作数量级参考）
-- ---------------------------------------------------------------------
SELECT
    COUNT(*)                                                            AS 参与统计表数,
    SUM(TABLE_ROWS)                                                     AS 数据总条数_估算,
    SUM(CASE WHEN RIGHT(TABLE_NAME, 5) = '_file' THEN TABLE_ROWS ELSE 0 END) AS 附件总数量_估算
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = @db
  AND TABLE_TYPE = 'BASE TABLE'
  AND (
        (@inc_tbls = '' AND @include_prefixes = '')
     OR (@inc_tbls <> '' AND FIND_IN_SET(TABLE_NAME, @inc_tbls) > 0)
     OR (@include_prefixes <> '' AND TABLE_NAME REGEXP @inc_re)
  )
  AND (@exc_tbls = ''   OR FIND_IN_SET(TABLE_NAME, @exc_tbls) = 0)
  AND (@exclude_prefixes = '' OR TABLE_NAME NOT REGEXP @exc_re);


-- ---------------------------------------------------------------------
-- 3. 精确版（三步：生成 SQL → 复制结果 → 新窗口执行）
--    生成的语句只含 SELECT COUNT(*)，同样只读。
-- ---------------------------------------------------------------------

-- 3.1 生成「逐表精确条数」SQL：执行后一列多行，每行 表名 + 行数，便于逐张核对
SELECT
    CONCAT(
        'SELECT ''', TABLE_NAME, ''' AS 表名, COUNT(*) AS 行数 FROM `',
        REPLACE(TABLE_NAME, '`', '``'), '`'
    ) AS 逐表SQL
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = @db
  AND TABLE_TYPE = 'BASE TABLE'
  AND (
        (@inc_tbls = '' AND @include_prefixes = '')
     OR (@inc_tbls <> '' AND FIND_IN_SET(TABLE_NAME, @inc_tbls) > 0)
     OR (@include_prefixes <> '' AND TABLE_NAME REGEXP @inc_re)
  )
  AND (@exc_tbls = ''   OR FIND_IN_SET(TABLE_NAME, @exc_tbls) = 0)
  AND (@exclude_prefixes = '' OR TABLE_NAME NOT REGEXP @exc_re)
ORDER BY TABLE_NAME;
-- ↑ 这一列有多行时，用下面的 3.2 一次拼成一整条更好复制。


-- 3.2 生成「范围内数据总条数」SQL（一行，整串复制执行）
SELECT
    CONCAT(
        'SELECT SUM(行数) AS 数据总条数_精确, COUNT(*) AS 表数 FROM (',
        GROUP_CONCAT(
            CONCAT('SELECT COUNT(*) AS 行数 FROM `', REPLACE(TABLE_NAME, '`', '``'), '`')
            SEPARATOR ' UNION ALL '
        ),
        ') AS t'
    ) AS 总条数SQL
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = @db
  AND TABLE_TYPE = 'BASE TABLE'
  AND (
        (@inc_tbls = '' AND @include_prefixes = '')
     OR (@inc_tbls <> '' AND FIND_IN_SET(TABLE_NAME, @inc_tbls) > 0)
     OR (@include_prefixes <> '' AND TABLE_NAME REGEXP @inc_re)
  )
  AND (@exc_tbls = ''   OR FIND_IN_SET(TABLE_NAME, @exc_tbls) = 0)
  AND (@exclude_prefixes = '' OR TABLE_NAME NOT REGEXP @exc_re);


-- 3.3 生成「范围内附件总数量」SQL（附件 = _file 结尾表的行数合计）
--
-- 注意：这里算的是「附件表行数」，即旧口径（一行记 1 个）。
--       如果附件表存在「一行存多个文件」（逗号/分号/竖线/顿号拼接、JSON 数组）
--       或「文件名 + 地址分两列存同一个文件」，行数并不等于文件个数。
--       文件个数的权威口径在 Python 版 v3.4：python run.py stats（默认 --attach-mode file）。
--       本 SQL 的用途是快速核对总量级，两者差值就是「单行多文件」被旧口径少算的部分。
SELECT
    CONCAT(
        'SELECT SUM(行数) AS 附件总数量_精确, COUNT(*) AS 附件表数 FROM (',
        GROUP_CONCAT(
            CONCAT('SELECT COUNT(*) AS 行数 FROM `', REPLACE(TABLE_NAME, '`', '``'), '`')
            SEPARATOR ' UNION ALL '
        ),
        ') AS t'
    ) AS 附件数SQL
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = @db
  AND TABLE_TYPE = 'BASE TABLE'
  AND RIGHT(TABLE_NAME, 5) = '_file'
  AND (
        (@inc_tbls = '' AND @include_prefixes = '')
     OR (@inc_tbls <> '' AND FIND_IN_SET(TABLE_NAME, @inc_tbls) > 0)
     OR (@include_prefixes <> '' AND TABLE_NAME REGEXP @inc_re)
  )
  AND (@exc_tbls = ''   OR FIND_IN_SET(TABLE_NAME, @exc_tbls) = 0)
  AND (@exclude_prefixes = '' OR TABLE_NAME NOT REGEXP @exc_re);


-- ---------------------------------------------------------------------
-- 4. 拼接是否被截断的自检（执行完 3.2 后跑一下）
--    若「生成长度」接近「上限」，说明被截断了，需要分批生成
-- ---------------------------------------------------------------------
SELECT
    @@session.group_concat_max_len AS 拼接上限_字节,
    SUM(LENGTH(TABLE_NAME) + 45)   AS 预估生成长度_字节,
    CASE
        WHEN SUM(LENGTH(TABLE_NAME) + 45) >= @@session.group_concat_max_len - 100
        THEN '可能被截断：把表分批统计（见文件末尾说明）'
        ELSE '正常'
    END AS 结论
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = @db
  AND TABLE_TYPE = 'BASE TABLE'
  AND (
        (@inc_tbls = '' AND @include_prefixes = '')
     OR (@inc_tbls <> '' AND FIND_IN_SET(TABLE_NAME, @inc_tbls) > 0)
     OR (@include_prefixes <> '' AND TABLE_NAME REGEXP @inc_re)
  )
  AND (@exc_tbls = ''   OR FIND_IN_SET(TABLE_NAME, @exc_tbls) = 0)
  AND (@exclude_prefixes = '' OR TABLE_NAME NOT REGEXP @exc_re);


-- ---------------------------------------------------------------------
-- 5. 前缀匹配自检（不碰任何业务表，纯字符串运算）
-- ---------------------------------------------------------------------
SELECT
    'imp_anquan_jiancha' REGEXP @inc_re AS 应命中_imp表,
    'gen_xxx'            REGEXP @inc_re AS 应不命中_gen表,
    'sys_user'           REGEXP @inc_re AS 应不命中_sys表;


-- =====================================================================
-- 常见问题
-- =====================================================================
-- Q1 预览里一张表都没命中？
--    看 1.1 的「参与统计表数」。为 0 说明前缀/表名写错，或是库名写错（@db）。
--
-- Q2 结果比全库少了很多，是不是漏了？
--    预览里「不统计」的表就是被排除的，逐张有原因；这是正常的范围收窄。
--
-- Q3 3.2 生成的 SQL 太长 / 执行报语法错误？
--    多半是 GROUP_CONCAT 被截断。先跑第 4 节自检；真超长就把表分批，例如在
--    WHERE 里加 TABLE_NAME LIKE 'i%' 之类缩小范围，分几批算完再相加。
--
-- Q4 为什么不用 LIKE '%_file' 判断附件表？
--    LIKE 里 _ 是「任意一个字符」的通配符，'%_file' 会把 'abcfile' 也算进来。
--    本脚本统一用 RIGHT(TABLE_NAME,5) = '_file'，精确匹配。
--
-- Q5 为什么不用 CREATE PROCEDURE 一次算完？
--    存储过程会在库里创建一个对象，属于结构变更，与「只读、不留痕」的底线冲突。
--    本脚本只用 SELECT，宁可多一步复制粘贴。
--
-- Q6 表名大小写？
--    默认排序规则下 REGEXP / FIND_IN_SET 不区分大小写；若实例开了
--    lower_case_table_names=0 且表名真有大写，请按实际大小写填参数。
-- =====================================================================
