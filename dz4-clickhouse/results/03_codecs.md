# Протокол выполнения `sql/03_codecs.sql`

ClickHouse 25.8.33.6, HTTP-интерфейс, команды по одной сверху вниз.
Read взят из заголовка `X-ClickHouse-Summary` этого же запроса.

## 3.1 Подготовка: drop hw_codec_mixed

```sql
DROP TABLE IF EXISTS takt.hw_codec_mixed;
```

Ok.

Read: 0 rows, 0 bytes (0 B)

## 3.1 Подготовка: drop hw_codec_ordered

```sql
DROP TABLE IF EXISTS takt.hw_codec_ordered;
```

Ok.

Read: 0 rows, 0 bytes (0 B)

## 3.1 Подготовка: create hw_codec_ordered

```sql
CREATE TABLE takt.hw_codec_ordered
(
    event_no       UInt64,
    t_zstd         DateTime('UTC') CODEC(ZSTD(1)),
    t_delta        DateTime('UTC') CODEC(Delta, ZSTD(1)),
    t_double_delta DateTime('UTC') CODEC(DoubleDelta, ZSTD(1))
)
ENGINE = MergeTree
ORDER BY event_no
SETTINGS
    index_granularity = 8192,
    index_granularity_bytes = 0,
    min_bytes_for_wide_part = 0,
    min_rows_for_wide_part = 0;
```

Ok.

Read: 0 rows, 0 bytes (0 B)

## 3.1 Подготовка: create hw_codec_mixed

```sql
CREATE TABLE takt.hw_codec_mixed
AS takt.hw_codec_ordered
ENGINE = MergeTree
ORDER BY (cityHash64(event_no), event_no)
SETTINGS
    index_granularity = 8192,
    index_granularity_bytes = 0,
    min_bytes_for_wide_part = 0,
    min_rows_for_wide_part = 0;
```

Ok.

Read: 0 rows, 0 bytes (0 B)

## 3.1 Подготовка: insert hw_codec_ordered

```sql
INSERT INTO takt.hw_codec_ordered
SELECT
    number,
    toDateTime('2026-10-20 00:00:00', 'UTC')
        + toIntervalSecond(number) AS event_time,
    event_time,
    event_time
FROM numbers(500000);
```

Ok.

Read: 500000 rows, 4000000 bytes (3.81 MiB)

## 3.1 Подготовка: insert hw_codec_mixed

```sql
INSERT INTO takt.hw_codec_mixed
SELECT * FROM takt.hw_codec_ordered;
```

Ok.

Read: 500000 rows, 10000000 bytes (9.54 MiB)

## 3.1 Подготовка: optimize hw_codec_ordered

```sql
OPTIMIZE TABLE takt.hw_codec_ordered FINAL;
```

Ok.

Read: 0 rows, 0 bytes (0 B)

## 3.1 Подготовка: optimize hw_codec_mixed

```sql
OPTIMIZE TABLE takt.hw_codec_mixed FINAL;
```

Ok.

Read: 0 rows, 0 bytes (0 B)

## 3.1 Контроль данных

```sql
WITH toDateTime('2026-10-20 00:00:00', 'UTC') AS base
SELECT
    source,
    count() AS rows_count,
    uniqExact(event_no) AS unique_ids,
    min(event_no) AS first_id,
    max(event_no) AS last_id,
    countIf(
        t_zstd != base + toIntervalSecond(event_no)
        OR t_delta != t_zstd
        OR t_double_delta != t_zstd
    ) AS bad_rows
FROM
(
    SELECT 'ordered' AS source, *
    FROM takt.hw_codec_ordered
    UNION ALL
    SELECT 'mixed' AS source, *
    FROM takt.hw_codec_mixed
)
GROUP BY source
ORDER BY source;
```

```text
   +-source--+-rows_count-+-unique_ids-+-first_id-+-last_id-+-bad_rows-+
1. | mixed   |     500000 |     500000 |        0 |  499999 |        0 |
2. | ordered |     500000 |     500000 |        0 |  499999 |        0 |
   +---------+------------+------------+----------+---------+----------+
```

Read: 1000000 rows, 20000000 bytes (19.07 MiB)

## 3.1 Контроль частей

```sql
SELECT
    table,
    part_type,
    count() AS active_parts,
    sum(rows) AS events
FROM system.parts
WHERE database = 'takt'
  AND active
  AND table IN ('hw_codec_ordered', 'hw_codec_mixed')
GROUP BY table, part_type
ORDER BY table;
```

```text
   +-table------------+-part_type-+-active_parts-+-events-+
1. | hw_codec_mixed   | Wide      |            1 | 500000 |
2. | hw_codec_ordered | Wide      |            1 | 500000 |
   +------------------+-----------+--------------+--------+
```

Read: 2 rows, 112 bytes (112 B)

## 3.2 Первые шесть значений mixed

```sql
SELECT
    event_no,
    t_zstd,
    toInt64(toUnixTimestamp(t_zstd))
      - toInt64(toUnixTimestamp(
          toDateTime('2026-10-20 00:00:00', 'UTC')
        )) AS seconds_from_start
FROM takt.hw_codec_mixed
ORDER BY cityHash64(event_no), event_no
LIMIT 6;
```

```text
   +-event_no-+--------------t_zstd-+-seconds_from_start-+
1. |    36993 | 2026-10-20 10:16:33 |              36993 |
2. |   222135 | 2026-10-22 13:42:15 |             222135 |
3. |   480696 | 2026-10-25 13:31:36 |             480696 |
4. |   440268 | 2026-10-25 02:17:48 |             440268 |
5. |   486310 | 2026-10-25 15:05:10 |             486310 |
6. |   296535 | 2026-10-23 10:22:15 |             296535 |
   +----------+---------------------+--------------------+
```

Read: 8192 rows, 131072 bytes (128.00 KiB)

## 3.2 Первые шесть значений ordered

```sql
SELECT
    event_no,
    t_zstd,
    toInt64(toUnixTimestamp(t_zstd))
      - toInt64(toUnixTimestamp(
          toDateTime('2026-10-20 00:00:00', 'UTC')
        )) AS seconds_from_start
FROM takt.hw_codec_ordered
ORDER BY event_no
LIMIT 6;
```

```text
   +-event_no-+--------------t_zstd-+-seconds_from_start-+
1. |        0 | 2026-10-20 00:00:00 |                  0 |
2. |        1 | 2026-10-20 00:00:01 |                  1 |
3. |        2 | 2026-10-20 00:00:02 |                  2 |
4. |        3 | 2026-10-20 00:00:03 |                  3 |
5. |        4 | 2026-10-20 00:00:04 |                  4 |
6. |        5 | 2026-10-20 00:00:05 |                  5 |
   +----------+---------------------+--------------------+
```

Read: 8192 rows, 131072 bytes (128.00 KiB)

## 3.3 Размеры колонок

```sql
SELECT
    table,
    column,
    sum(column_data_uncompressed_bytes) AS uncompressed_bytes,
    sum(column_data_compressed_bytes) AS compressed_bytes,
    round(
        sum(column_data_uncompressed_bytes)
        / nullIf(sum(column_data_compressed_bytes), 0),
        2
    ) AS compression_ratio
FROM system.parts_columns
WHERE database = 'takt'
  AND active
  AND table IN ('hw_codec_ordered', 'hw_codec_mixed')
  AND column IN ('t_zstd', 't_delta', 't_double_delta')
GROUP BY table, column
ORDER BY table, column;
```

```text
   +-table------------+-column---------+-uncompressed_bytes-+-compressed_bytes-+-compression_ratio-+
1. | hw_codec_mixed   | t_delta        |            2000000 |          1586160 |              1.26 |
2. | hw_codec_mixed   | t_double_delta |            2000000 |          1962850 |              1.02 |
3. | hw_codec_mixed   | t_zstd         |            2000000 |          1543831 |               1.3 |
4. | hw_codec_ordered | t_delta        |            2000000 |             2234 |            895.26 |
5. | hw_codec_ordered | t_double_delta |            2000000 |             2325 |            860.22 |
6. | hw_codec_ordered | t_zstd         |            2000000 |          1332284 |               1.5 |
   +------------------+----------------+--------------------+------------------+-------------------+
```

Read: 8 rows, 550 bytes (550 B)
