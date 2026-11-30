#!/usr/bin/env python3
"""Выполняет SQL-файл задания по одной команде и пишет протокол в results/<имя>.md.

Каждая команда в файле должна предваряться строкой `-- @ <подпись>`.
Для каждой команды в протокол попадают подпись, SQL, ответ сервера и Read rows/bytes
из заголовка X-ClickHouse-Summary (те же показатели, что /play показывает после запроса).

Запуск: python3 scripts/run_sql.py sql/02_order_by.sql
"""
import http.client
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CH_URL = os.environ.get("CH_URL", "http://127.0.0.1:8123/")
AUTH = {"user": "student", "password": "takt"}
ROOT = Path(__file__).resolve().parent.parent


def parse(path: Path) -> list[tuple[str, str]]:
    steps, label, buf = [], None, []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("-- @"):
            label = stripped[4:].strip()
            continue
        if stripped.startswith("--") and not buf:
            continue
        if not stripped and not buf:
            continue
        buf.append(line)
        if stripped.endswith(";"):
            sql = "\n".join(buf).rstrip().rstrip(";")
            steps.append((label or "без подписи", sql))
            label, buf = None, []
    return steps


def output_format(sql: str) -> str:
    head = sql.lstrip().split(None, 1)[0].upper()
    if head in ("SHOW", "EXPLAIN"):
        return "TSVRaw"
    return "PrettyCompactMonoBlock"


def run(sql: str) -> tuple[str, dict]:
    params = {
        **AUTH,
        "wait_end_of_query": "1",
        "default_format": output_format(sql),
        "output_format_pretty_color": "0",
        "output_format_pretty_grid_charset": "ASCII",
    }
    url = CH_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=sql.encode("utf-8"), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=1800) as resp:
            summary = json.loads(resp.headers.get("X-ClickHouse-Summary") or "{}")
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as err:
        sys.exit(f"ClickHouse error:\n{err.read().decode('utf-8')}")
    return body, summary


CONTAINER = os.environ.get("CH_CONTAINER", "takt-clickhouse-homework_clickhouse_1")
READ_ONLY = ("SELECT", "WITH", "EXPLAIN", "SHOW")
MAX_ATTEMPTS = 5


def restart_server() -> None:
    subprocess.run(["podman", "start", CONTAINER], check=True, capture_output=True)
    for _ in range(60):
        try:
            run("SELECT 1")
            return
        except (urllib.error.URLError, ConnectionError):
            time.sleep(2)
    sys.exit("ClickHouse did not come back")


def run_with_retry(sql: str) -> tuple[str, dict]:
    head = sql.lstrip().split(None, 1)[0].upper()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return run(sql)
        except (urllib.error.URLError, ConnectionError, http.client.HTTPException) as err:
            if head not in READ_ONLY:
                sys.exit(f"server dropped during write statement, rerun the file from the start: {err}")
            print(f"  server dropped ({err}), restart and retry {attempt}/{MAX_ATTEMPTS}", flush=True)
            restart_server()
    sys.exit("too many retries")


def human_bytes(n: int) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n:.2f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return str(n)


def main() -> None:
    sql_path = (ROOT / sys.argv[1]).resolve()
    steps = parse(sql_path)
    out_path = ROOT / "results" / (sql_path.stem + ".md")
    lines = [
        f"# Протокол выполнения `sql/{sql_path.name}`",
        "",
        "ClickHouse 25.8.33.6, HTTP-интерфейс, команды по одной сверху вниз.",
        "Read взят из заголовка `X-ClickHouse-Summary` этого же запроса.",
        "",
    ]
    for label, sql in steps:
        print(f"> {label}", flush=True)
        body, summary = run_with_retry(sql)
        rows = int(summary.get("read_rows", 0))
        size = int(summary.get("read_bytes", 0))
        lines += [f"## {label}", "", "```sql", sql + ";", "```", ""]
        if body.strip():
            lines += ["```text", body.rstrip(), "```", ""]
        elif sql.lstrip().upper().startswith("SELECT"):
            lines += ["Результат: 0 строк.", ""]
        else:
            lines += ["Ok.", ""]
        lines += [f"Read: {rows} rows, {size} bytes ({human_bytes(size)})", ""]
        out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"written {out_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
