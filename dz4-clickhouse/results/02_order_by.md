# Протокол выполнения `sql/02_order_by.sql`

ClickHouse 25.8.33.6, HTTP-интерфейс, команды по одной сверху вниз.
Read взят из заголовка `X-ClickHouse-Summary` этого же запроса.

## 2.1 Подготовка: drop hw_events_country

```sql
DROP TABLE IF EXISTS takt.hw_events_country;
```

Ok.

Read: 0 rows, 0 bytes (0 B)

## 2.1 Подготовка: drop hw_events_time

```sql
DROP TABLE IF EXISTS takt.hw_events_time;
```

Ok.

Read: 0 rows, 0 bytes (0 B)

## 2.1 Подготовка: create hw_events_time

```sql
CREATE TABLE takt.hw_events_time
AS takt.listening_events
ENGINE = MergeTree
ORDER BY (ended_at)
SETTINGS
    index_granularity = 8192,
    index_granularity_bytes = 0;
```

Ok.

Read: 0 rows, 0 bytes (0 B)

## 2.1 Подготовка: create hw_events_country

```sql
CREATE TABLE takt.hw_events_country
AS takt.hw_events_time
ENGINE = MergeTree
ORDER BY (country, ended_at)
SETTINGS
    index_granularity = 8192,
    index_granularity_bytes = 0;
```

Ok.

Read: 0 rows, 0 bytes (0 B)

## 2.1 Подготовка: insert hw_events_time

```sql
INSERT INTO takt.hw_events_time
SELECT *
FROM takt.listening_events
WHERE ended_at >= toDateTime('2026-10-13 00:00:00', 'UTC')
  AND ended_at <  toDateTime('2026-10-27 00:00:00', 'UTC');
```

Ok.

Read: 10000000 rows, 623139072 bytes (594.27 MiB)

## 2.1 Подготовка: insert hw_events_country

```sql
INSERT INTO takt.hw_events_country
SELECT * FROM takt.hw_events_time;
```

Ok.

Read: 10000000 rows, 623139072 bytes (594.27 MiB)

## 2.1 Подготовка: optimize hw_events_time

```sql
OPTIMIZE TABLE takt.hw_events_time FINAL;
```

Ok.

Read: 0 rows, 0 bytes (0 B)

## 2.1 Подготовка: optimize hw_events_country

```sql
OPTIMIZE TABLE takt.hw_events_country FINAL;
```

Ok.

Read: 0 rows, 0 bytes (0 B)

## 2.1 Проверка частей

```sql
SELECT
    table,
    count() AS active_parts,
    sum(rows) AS events
FROM system.parts
WHERE database = 'takt'
  AND active
  AND table IN ('hw_events_time', 'hw_events_country')
GROUP BY table
ORDER BY table;
```

```text
   +-table-------------+-active_parts-+---events-+
1. | hw_events_country |            1 | 10000000 |
2. | hw_events_time    |            1 | 10000000 |
   +-------------------+--------------+----------+
```

Read: 2 rows, 89 bytes (89 B)

## 2.1 SHOW CREATE hw_events_time

```sql
SHOW CREATE TABLE takt.hw_events_time;
```

```text
CREATE TABLE takt.hw_events_time
(
    `ended_at` DateTime('UTC') CODEC(Delta(4), ZSTD(1)),
    `user_id` UInt64,
    `track_id` UInt64,
    `country` String,
    `platform` String,
    `app_version` String,
    `played_seconds` UInt32,
    `track_seconds` UInt32
)
ENGINE = MergeTree
ORDER BY ended_at
SETTINGS index_granularity = 8192, index_granularity_bytes = 0
```

Read: 1 rows, 373 bytes (373 B)

## 2.1 SHOW CREATE hw_events_country

```sql
SHOW CREATE TABLE takt.hw_events_country;
```

```text
CREATE TABLE takt.hw_events_country
(
    `ended_at` DateTime('UTC') CODEC(Delta(4), ZSTD(1)),
    `user_id` UInt64,
    `track_id` UInt64,
    `country` String,
    `platform` String,
    `app_version` String,
    `played_seconds` UInt32,
    `track_seconds` UInt32
)
ENGINE = MergeTree
ORDER BY (country, ended_at)
SETTINGS index_granularity = 8192, index_granularity_bytes = 0
```

Read: 1 rows, 387 bytes (387 B)

## 2.2 Q1 Германия, hw_events_time

```sql
SELECT
    country,
    count() AS events_total,
    countIf(played_seconds < 20) AS events_under_20,
    round(100 * countIf(played_seconds < 20) / count(), 2) AS under_20_percent
FROM takt.hw_events_time
WHERE ended_at >= toDateTime('2026-10-24 00:00:00', 'UTC')
  AND ended_at <  toDateTime('2026-10-25 00:00:00', 'UTC')
  AND country = 'DE'
GROUP BY country
ORDER BY country
SETTINGS
    max_threads = 4,
    use_query_cache = 0,
    use_query_condition_cache = 0,
    optimize_move_to_prewhere = 0;
```

```text
   +-country-+-events_total-+-events_under_20-+-under_20_percent-+
1. | DE      |        59423 |           14833 |            24.96 |
   +---------+--------------+-----------------+------------------+
```

Read: 835584 rows, 15040512 bytes (14.34 MiB)

## 2.2 Q2 Германия, hw_events_country

```sql
SELECT
    country,
    count() AS events_total,
    countIf(played_seconds < 20) AS events_under_20,
    round(100 * countIf(played_seconds < 20) / count(), 2) AS under_20_percent
FROM takt.hw_events_country
WHERE ended_at >= toDateTime('2026-10-24 00:00:00', 'UTC')
  AND ended_at <  toDateTime('2026-10-25 00:00:00', 'UTC')
  AND country = 'DE'
GROUP BY country
ORDER BY country
SETTINGS
    max_threads = 4,
    use_query_cache = 0,
    use_query_condition_cache = 0,
    optimize_move_to_prewhere = 0;
```

```text
   +-country-+-events_total-+-events_under_20-+-under_20_percent-+
1. | DE      |        59423 |           14833 |            24.96 |
   +---------+--------------+-----------------+------------------+
```

Read: 65536 rows, 1179648 bytes (1.12 MiB)

## 2.2 Q3 Все страны, hw_events_time

```sql
SELECT
    country,
    count() AS events_total,
    countIf(played_seconds < 20) AS events_under_20,
    round(100 * countIf(played_seconds < 20) / count(), 2) AS under_20_percent
FROM takt.hw_events_time
WHERE ended_at >= toDateTime('2026-10-24 00:00:00', 'UTC')
  AND ended_at <  toDateTime('2026-10-25 00:00:00', 'UTC')
GROUP BY country
ORDER BY country
SETTINGS
    max_threads = 4,
    use_query_cache = 0,
    use_query_condition_cache = 0,
    optimize_move_to_prewhere = 0;
```

```text
   +-country-+-events_total-+-events_under_20-+-under_20_percent-+
1. | BR      |        34608 |            8771 |            25.34 |
2. | BY      |        66713 |           16693 |            25.02 |
3. | DE      |        59423 |           14833 |            24.96 |
4. | KZ      |        97107 |           23856 |            24.57 |
5. | RU      |       451255 |          112679 |            24.97 |
6. | TR      |        66135 |           16438 |            24.86 |
7. | US      |        50128 |           12690 |            25.32 |
   +---------+--------------+-----------------+------------------+
```

Read: 835584 rows, 15040512 bytes (14.34 MiB)

## 2.2 Q4 Все страны, hw_events_country

```sql
SELECT
    country,
    count() AS events_total,
    countIf(played_seconds < 20) AS events_under_20,
    round(100 * countIf(played_seconds < 20) / count(), 2) AS under_20_percent
FROM takt.hw_events_country
WHERE ended_at >= toDateTime('2026-10-24 00:00:00', 'UTC')
  AND ended_at <  toDateTime('2026-10-25 00:00:00', 'UTC')
GROUP BY country
ORDER BY country
SETTINGS
    max_threads = 4,
    use_query_cache = 0,
    use_query_condition_cache = 0,
    optimize_move_to_prewhere = 0;
```

```text
   +-country-+-events_total-+-events_under_20-+-under_20_percent-+
1. | BR      |        34608 |            8771 |            25.34 |
2. | BY      |        66713 |           16693 |            25.02 |
3. | DE      |        59423 |           14833 |            24.96 |
4. | KZ      |        97107 |           23856 |            24.57 |
5. | RU      |       451255 |          112679 |            24.97 |
6. | TR      |        66135 |           16438 |            24.86 |
7. | US      |        50128 |           12690 |            25.32 |
   +---------+--------------+-----------------+------------------+
```

Read: 931456 rows, 16766208 bytes (15.99 MiB)

## 2.2 План Q1 Германия, hw_events_time

```sql
EXPLAIN indexes = 1
SELECT
    country,
    count() AS events_total,
    countIf(played_seconds < 20) AS events_under_20,
    round(100 * countIf(played_seconds < 20) / count(), 2) AS under_20_percent
FROM takt.hw_events_time
WHERE ended_at >= toDateTime('2026-10-24 00:00:00', 'UTC')
  AND ended_at <  toDateTime('2026-10-25 00:00:00', 'UTC')
  AND country = 'DE'
GROUP BY country
ORDER BY country
SETTINGS
    max_threads = 4,
    use_query_cache = 0,
    use_query_condition_cache = 0,
    optimize_move_to_prewhere = 0;
```

```text
Expression ((Project names + (Before ORDER BY + Projection) [lifted up part]))
  Sorting (Sorting for ORDER BY)
    Expression ((Before ORDER BY + Projection))
      Aggregating
        Expression (Before GROUP BY)
          Filter ((WHERE + Change column names to column identifiers))
            ReadFromMergeTree (takt.hw_events_time)
            Indexes:
              PrimaryKey
                Keys:
                  ended_at
                Condition: and((ended_at in (-Inf, 1792886399]), (ended_at in [1792800000, +Inf)))
                Parts: 1/1
                Granules: 102/1221
                Search Algorithm: binary search
                Ranges: 1
```

Read: 16 rows, 780 bytes (780 B)

## 2.2 План Q2 Германия, hw_events_country

```sql
EXPLAIN indexes = 1
SELECT
    country,
    count() AS events_total,
    countIf(played_seconds < 20) AS events_under_20,
    round(100 * countIf(played_seconds < 20) / count(), 2) AS under_20_percent
FROM takt.hw_events_country
WHERE ended_at >= toDateTime('2026-10-24 00:00:00', 'UTC')
  AND ended_at <  toDateTime('2026-10-25 00:00:00', 'UTC')
  AND country = 'DE'
GROUP BY country
ORDER BY country
SETTINGS
    max_threads = 4,
    use_query_cache = 0,
    use_query_condition_cache = 0,
    optimize_move_to_prewhere = 0;
```

```text
Expression ((Project names + (Before ORDER BY + Projection) [lifted up part]))
  Sorting (Sorting for ORDER BY)
    Expression ((Before ORDER BY + Projection))
      Aggregating
        Expression (Before GROUP BY)
          Filter ((WHERE + Change column names to column identifiers))
            ReadFromMergeTree (takt.hw_events_country)
            Indexes:
              PrimaryKey
                Keys:
                  country
                  ended_at
                Condition: and((country in ['DE', 'DE']), and((ended_at in (-Inf, 1792886399]), (ended_at in [1792800000, +Inf))))
                Parts: 1/1
                Granules: 8/1221
                Search Algorithm: binary search
                Ranges: 1
```

Read: 17 rows, 846 bytes (846 B)

## 2.2 План Q3 Все страны, hw_events_time

```sql
EXPLAIN indexes = 1
SELECT
    country,
    count() AS events_total,
    countIf(played_seconds < 20) AS events_under_20,
    round(100 * countIf(played_seconds < 20) / count(), 2) AS under_20_percent
FROM takt.hw_events_time
WHERE ended_at >= toDateTime('2026-10-24 00:00:00', 'UTC')
  AND ended_at <  toDateTime('2026-10-25 00:00:00', 'UTC')
GROUP BY country
ORDER BY country
SETTINGS
    max_threads = 4,
    use_query_cache = 0,
    use_query_condition_cache = 0,
    optimize_move_to_prewhere = 0;
```

```text
Expression ((Project names + (Before ORDER BY + Projection) [lifted up part]))
  Sorting (Sorting for ORDER BY)
    Expression ((Before ORDER BY + Projection))
      Aggregating
        Expression (Before GROUP BY)
          Filter ((WHERE + Change column names to column identifiers))
            ReadFromMergeTree (takt.hw_events_time)
            Indexes:
              PrimaryKey
                Keys:
                  ended_at
                Condition: and((ended_at in (-Inf, 1792886399]), (ended_at in [1792800000, +Inf)))
                Parts: 1/1
                Granules: 102/1221
                Search Algorithm: binary search
                Ranges: 1
```

Read: 16 rows, 780 bytes (780 B)

## 2.2 План Q4 Все страны, hw_events_country

```sql
EXPLAIN indexes = 1
SELECT
    country,
    count() AS events_total,
    countIf(played_seconds < 20) AS events_under_20,
    round(100 * countIf(played_seconds < 20) / count(), 2) AS under_20_percent
FROM takt.hw_events_country
WHERE ended_at >= toDateTime('2026-10-24 00:00:00', 'UTC')
  AND ended_at <  toDateTime('2026-10-25 00:00:00', 'UTC')
GROUP BY country
ORDER BY country
SETTINGS
    max_threads = 4,
    use_query_cache = 0,
    use_query_condition_cache = 0,
    optimize_move_to_prewhere = 0;
```

```text
Expression ((Project names + (Before ORDER BY + Projection) [lifted up part]))
  Sorting (Sorting for ORDER BY)
    Expression ((Before ORDER BY + Projection))
      Aggregating
        Expression (Before GROUP BY)
          Filter ((WHERE + Change column names to column identifiers))
            ReadFromMergeTree (takt.hw_events_country)
            Indexes:
              PrimaryKey
                Keys:
                  ended_at
                Condition: and((ended_at in (-Inf, 1792886399]), (ended_at in [1792800000, +Inf)))
                Parts: 1/1
                Granules: 114/1221
                Search Algorithm: generic exclusion search
                Ranges: 14
```

Read: 16 rows, 795 bytes (795 B)
