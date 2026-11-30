# Протокол выполнения `sql/01_report.sql`

ClickHouse 25.8.33.6, HTTP-интерфейс, команды по одной сверху вниз.
Read взят из заголовка `X-ClickHouse-Summary` этого же запроса.

## 0 Проверка стенда: версия

```sql
SELECT version();
```

```text
   +-version()-+
1. | 25.8.33.6 |
   +-----------+
```

Read: 1 rows, 1 bytes (1 B)

## 0 Проверка стенда: история 13-26 октября

```sql
SELECT count() AS history_events
FROM takt.listening_events
WHERE ended_at >= toDateTime('2026-10-13 00:00:00', 'UTC')
  AND ended_at <  toDateTime('2026-10-27 00:00:00', 'UTC');
```

```text
   +-history_events-+
1. |       10000000 | -- 10.00 million
   +----------------+
```

Read: 1 rows, 16 bytes (16 B)

## 1.1 Отчёт по 10 млн событий

```sql
SELECT
    country,
    count() AS events_total,
    countIf(played_seconds < 20) AS events_under_20,
    round(100 * countIf(played_seconds < 20) / count(), 2) AS under_20_percent
FROM takt.listening_events
WHERE ended_at >= toDateTime('2026-10-20 00:00:00', 'UTC')
  AND ended_at <  toDateTime('2026-10-27 00:00:00', 'UTC')
GROUP BY country
ORDER BY country;
```

```text
   +-country-+-events_total-+-events_under_20-+-under_20_percent-+
1. | BR      |       208591 |           50164 |            24.05 |
2. | BY      |       412122 |           96784 |            23.48 |
3. | DE      |       365433 |           86748 |            23.74 |
4. | KZ      |       602366 |          141272 |            23.45 |
5. | RU      |      2771858 |          653114 |            23.56 |
6. | TR      |       404729 |           96227 |            23.78 |
7. | US      |       310003 |           73447 |            23.69 |
   +---------+--------------+-----------------+------------------+
```

Read: 5084800 rows, 91526400 bytes (87.29 MiB)

## 1.2 Контроль на values

```sql
SELECT
    country,
    count() AS events_total,
    countIf(played_seconds < 20) AS events_under_20,
    round(100 * countIf(played_seconds < 20) / count(), 2) AS under_20_percent
FROM values(
    'ended_at DateTime(\'UTC\'), country String, user_id UInt64, played_seconds UInt32',
    ('2026-10-19 23:59:59', 'RU', 101, 5),
    ('2026-10-20 00:00:00', 'RU', 101, 19),
    ('2026-10-22 12:00:00', 'RU', 101, 20),
    ('2026-10-26 23:59:59', 'RU', 102, 21),
    ('2026-10-27 00:00:00', 'RU', 103, 1),
    ('2026-10-21 10:00:00', 'KZ', 201, 5),
    ('2026-10-21 10:01:00', 'KZ', 201, 20)
)
WHERE ended_at >= toDateTime('2026-10-20 00:00:00', 'UTC')
  AND ended_at <  toDateTime('2026-10-27 00:00:00', 'UTC')
GROUP BY country
ORDER BY country;
```

```text
   +-country-+-events_total-+-events_under_20-+-under_20_percent-+
1. | KZ      |            2 |               1 |               50 |
2. | RU      |            3 |               1 |            33.33 |
   +---------+--------------+-----------------+------------------+
```

Read: 7 rows, 126 bytes (126 B)
