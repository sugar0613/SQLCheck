-- =====================================================================
-- 数据库数据量 & 附件统计 SQL 脚本（在 Navicat / MySQL 客户端直接执行）
-- 说明：
--   * 估算版：基于 information_schema.TABLE_ROWS，秒出结果，InnoDB 下为近似值
--   * 精确版：逐表 COUNT(*)，结果 100% 准确，数据量大时稍慢
--   * 附件表规则：表名以 _file 结尾（可在下方 LIKE 条件中调整）
-- 注意：执行前把 'your_database' 替换为你实际要统计的库名
-- =====================================================================

-- ---------------------------------------------------------------------
-- 一、估算版
-- ---------------------------------------------------------------------

-- 1. 每张表的估算行数（明细）
SELECT
    TABLE_NAME                       AS 表名,
    TABLE_ROWS                       AS 估算行数,
    ROUND(DATA_LENGTH / 1024 / 1024, 2) AS 数据大小_MB
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = 'your_database'
  AND TABLE_TYPE = 'BASE TABLE'
ORDER BY TABLE_NAME;

-- 2. 全库数据总条数（估算）
SELECT SUM(TABLE_ROWS) AS 全库数据总条数_估算
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = 'your_database'
  AND TABLE_TYPE = 'BASE TABLE';

-- 3. 附件表清单及附件数量（估算）
SELECT
    TABLE_NAME          AS 附件表名,
    TABLE_ROWS          AS 附件数量_估算
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = 'your_database'
  AND TABLE_TYPE = 'BASE TABLE'
  AND TABLE_NAME LIKE '%_file'
ORDER BY TABLE_NAME;

-- 4. 附件总数量（估算）
SELECT SUM(TABLE_ROWS) AS 附件总数量_估算
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = 'your_database'
  AND TABLE_TYPE = 'BASE TABLE'
  AND TABLE_NAME LIKE '%_file';

-- ---------------------------------------------------------------------
-- 二、精确版（先调大拼接长度，再生成语句，最后执行生成的语句）
-- ---------------------------------------------------------------------

-- 0. 临时放宽 GROUP_CONCAT 长度限制（表多时否则会被截断报语法错误）
SET SESSION group_concat_max_len = 10240000;

-- 1. 生成「全库总条数」精确统计 SQL（把结果列里的一整串复制出来执行）
SELECT
    CONCAT(
        'SELECT SUM(记录数) AS 全库数据总条数_精确 FROM (',
        GROUP_CONCAT('SELECT COUNT(*) AS 记录数 FROM `', TABLE_NAME, '`' SEPARATOR ' UNION ALL '),
        ') AS t'
    ) AS 统计总条数SQL
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = 'your_database'
  AND TABLE_TYPE = 'BASE TABLE';

-- 2. 生成「附件总数量」精确统计 SQL（把结果列里的一整串复制出来执行）
SELECT
    CONCAT(
        'SELECT SUM(记录数) AS 附件总数量_精确 FROM (',
        GROUP_CONCAT('SELECT COUNT(*) AS 记录数 FROM `', TABLE_NAME, '`' SEPARATOR ' UNION ALL '),
        ') AS t'
    ) AS 统计附件数SQL
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = 'your_database'
  AND TABLE_TYPE = 'BASE TABLE'
  AND TABLE_NAME LIKE '%_file';

-- ---------------------------------------------------------------------
-- 三、存储过程版（创建一次，调用即可出精确结果，无需手动复制拼接）
-- ---------------------------------------------------------------------

-- 统计全库数据总条数
DELIMITER //
DROP PROCEDURE IF EXISTS sp_count_all_rows //
CREATE PROCEDURE sp_count_all_rows(IN 库名 VARCHAR(100))
BEGIN
    SET SESSION group_concat_max_len = 10240000;
    SET @sql = NULL;
    SELECT CONCAT(
               'SELECT SUM(记录数) AS 全库数据总条数_精确 FROM (',
               GROUP_CONCAT('SELECT COUNT(*) AS 记录数 FROM `', TABLE_NAME, '`' SEPARATOR ' UNION ALL '),
               ') AS t'
           ) INTO @sql
    FROM information_schema.TABLES
    WHERE TABLE_SCHEMA = 库名 AND TABLE_TYPE = 'BASE TABLE';

    PREPARE stmt FROM @sql;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
END //
DELIMITER ;

-- 统计附件总数量（_file 结尾的表）
DELIMITER //
DROP PROCEDURE IF EXISTS sp_count_attach_rows //
CREATE PROCEDURE sp_count_attach_rows(IN 库名 VARCHAR(100))
BEGIN
    SET SESSION group_concat_max_len = 10240000;
    SET @sql = NULL;
    SELECT CONCAT(
               'SELECT SUM(记录数) AS 附件总数量_精确 FROM (',
               GROUP_CONCAT('SELECT COUNT(*) AS 记录数 FROM `', TABLE_NAME, '`' SEPARATOR ' UNION ALL '),
               ') AS t'
           ) INTO @sql
    FROM information_schema.TABLES
    WHERE TABLE_SCHEMA = 库名
      AND TABLE_TYPE = 'BASE TABLE'
      AND TABLE_NAME LIKE '%_file';

    PREPARE stmt FROM @sql;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
END //
DELIMITER ;

-- 调用示例：
-- CALL sp_count_all_rows('your_database');
-- CALL sp_count_attach_rows('your_database');
