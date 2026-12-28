"""Projects in PostgreSQL, short-lived streams in ClickHouse, snapshots in the library."""

import datetime as dt
import io
import json
import os
import queue
import re
import threading
import time
import urllib.parse
import urllib.request

import psycopg
import store

EVENTS = queue.Queue(maxsize=4096)
DROPPED = 0
LOCAL = "bloody-lens"


def pg():
    return psycopg.connect(
        host="postgres", user="lens", dbname="lens", connect_timeout=4
    )


def ch(sql, body=b"", **params):
    query = {
        "database": "lens",
        "query": sql,
        "default_format": "JSONEachRow",
        "max_threads": 2,
        "output_format_json_quote_64bit_integers": 0,
    }
    query.update({"param_" + k: v for k, v in params.items()})
    req = urllib.request.Request(
        "http://clickhouse:8123/?" + urllib.parse.urlencode(query),
        data=body,
        headers={
            "X-ClickHouse-User": "lens",
            "X-ClickHouse-Key": os.environ["CLICKHOUSE_PASSWORD"],
        },
    )
    with urllib.request.urlopen(req, timeout=10) as result:
        return [json.loads(line) for line in result if line.strip()]


def init():
    with pg() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS projects (id text PRIMARY KEY, name text NOT NULL, created timestamptz DEFAULT now())"
        )
        conn.execute(
            "INSERT INTO projects(id,name) VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (LOCAL, "Bloody Lens"),
        )
    ch("""CREATE TABLE IF NOT EXISTS events (
        project String, source String, at DateTime64(3,'UTC'), level LowCardinality(String), raw String
    ) ENGINE=MergeTree PARTITION BY toDate(at) ORDER BY (project, at, source)
    TTL toDateTime(at) + INTERVAL 7 DAY DELETE""")
    ch("ALTER TABLE events ADD COLUMN IF NOT EXISTS received_ns UInt64 DEFAULT 0")
    ch("ALTER TABLE events ADD COLUMN IF NOT EXISTS cid String DEFAULT ''")
    ch("ALTER TABLE events ADD COLUMN IF NOT EXISTS event_ms UInt64 DEFAULT 0")
    threading.Thread(target=writer, daemon=True).start()


def projects():
    with pg() as conn:
        return [
            dict(id=k, name=n)
            for k, n in conn.execute("SELECT id,name FROM projects ORDER BY created,id")
        ]


def create(data):
    name = data.get("name")
    if (
        not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 60
        or not name.isprintable()
    ):
        raise ValueError("Название проекта должно содержать от 1 до 60 символов")
    key = data.get("id")
    if not isinstance(key, str) or not re.fullmatch("[a-z][a-z0-9-]{1,39}", key):
        raise ValueError(
            "Идентификатор должен начинаться с буквы и содержать 2–40 латинских букв, цифр или дефисов"
        )
    with pg() as conn:
        if not conn.execute(
            "INSERT INTO projects(id,name) VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING id",
            (key, name.strip()),
        ).fetchone():
            raise ValueError("Такой идентификатор уже используется")
    return dict(id=key, name=name.strip())


def require(key):
    if not any(item["id"] == key for item in projects()):
        raise ValueError("Проект не найден")


def event(key, source, raw):
    if (
        not isinstance(raw, str)
        or not raw.strip()
        or len(raw.encode()) > 16384
        or "\0" in raw
    ):
        raise ValueError("Строка лога должна содержать от 1 до 16384 байт")
    code = 0
    level = ""
    try:
        row = json.loads(raw)
        if isinstance(row, dict):
            if type(row.get("status")) is int:
                code = row["status"]
            level = str(row.get("level", "")).lower()
    except (ValueError, RecursionError):
        pass
    if (
        code >= 500
        or level in ("error", "fatal", "critical")
        or re.search(r"\b(ERROR|FATAL|CRITICAL)\b", raw)
    ):
        severity = "error"
    elif (
        code >= 400 or level in ("warn", "warning") or re.search(r"\bWARN(ING)?\b", raw)
    ):
        severity = "warn"
    else:
        severity = "info"
    return dict(
        project=key,
        source=source,
        received_ns=time.time_ns(),
        at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
        level=severity,
        raw=raw,
    )


def insert(batch):
    payload = b"\n".join(json.dumps(e, ensure_ascii=False).encode() for e in batch)
    ch("INSERT INTO events FORMAT JSONEachRow", payload)


def ingest(data):
    key, source, lines = data.get("project"), data.get("source"), data.get("lines")
    require(key)
    if not isinstance(source, str) or not re.fullmatch("[a-zA-Z0-9_.-]{1,100}", source):
        raise ValueError("Укажите имя контейнера")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 500:
        raise ValueError("Ожидается от 1 до 500 строк")
    insert([event(key, source, line) for line in lines])
    return {"accepted": len(lines)}


def record(method, path, code, elapsed):
    global DROPPED
    if path.startswith("/api/live") or path.startswith("/api/projects"):
        return
    # Never record query strings, credentials, bodies or user-supplied paths.
    if path not in {
        "/",
        "/index.html",
        "/app.css",
        "/app.js",
        "/api/health",
        "/api/sources",
        "/api/events",
        "/api/search",
        "/api/import",
        "/api/context",
        "/api/overview",
        "/api/report",
        "/api/rag",
        "/api/rag/preview",
    }:
        return
    raw = json.dumps(
        dict(
            ts=int(time.time() * 1000),
            method=method,
            path=path,
            status=code,
            ms=min(600000, elapsed),
            ip="local",
        ),
        separators=(",", ":"),
    )
    try:
        EVENTS.put_nowait(event(LOCAL, "lens", raw))
    except queue.Full:
        DROPPED += 1


def writer():
    global DROPPED
    while True:
        batch = [EVENTS.get()]
        time.sleep(1)
        while len(batch) < 500 and not EVENTS.empty():
            batch.append(EVENTS.get_nowait())
        try:
            insert(batch)
        except OSError:
            DROPPED += len(batch)


def select(args):
    key = args.get("project", LOCAL)
    require(key)
    minutes = int(args.get("minutes", "15"))
    level = args.get("level", "")
    term = args.get("q", "").strip()
    if (
        minutes not in (15, 60, 1440)
        or level not in ("", "info", "warn", "error")
        or len(term) > 150
    ):
        raise ValueError("Неверный фильтр")
    where = (
        "project={id:String} AND at >= now64(3) - toIntervalMinute({minutes:UInt32})"
    )
    params = dict(id=key, minutes=minutes)
    if level:
        where += " AND level={severity:String}"
        params["severity"] = level
    if term:
        where += " AND positionCaseInsensitiveUTF8(raw,{term:String})>0"
        params["term"] = term
    return where, params


def feed(args):
    where, params = select(args)
    points = ch(
        """SELECT intDiv(toUnixTimestamp(at),{step:UInt32}) AS bucket,count() AS n,
                  countIf(level='error') AS errors,countIf(level='warn') AS warnings
                  FROM events WHERE """
        + where
        + " GROUP BY bucket ORDER BY bucket",
        step=params["minutes"],
        **params,
    )
    rows = ch(
        "SELECT at,source,level,raw FROM events WHERE "
        + where
        + " ORDER BY at DESC, received_ns DESC, raw DESC LIMIT 100",
        **params,
    )
    return dict(rows=rows, series=points, now=int(time.time()), dropped=DROPPED)


def snapshot(args):
    where, params = select(args)
    rows = ch(
        "SELECT raw FROM events WHERE "
        + where
        + " ORDER BY at DESC, received_ns DESC, raw DESC LIMIT 1000",
        **params,
    )
    if not rows:
        raise ValueError("Нет событий для сохранения")
    raw = "\n".join(row["raw"] for row in reversed(rows)).encode()
    kind = "jsonl"
    for line in raw.splitlines():
        try:
            store.decode(line, "jsonl")
        except (KeyError, ValueError, TypeError, OverflowError, RecursionError):
            kind = "text"
            break
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    return store.ingest(
        io.BytesIO(raw),
        len(raw),
        f"{params['id']}-{stamp}." + ("jsonl" if kind == "jsonl" else "txt"),
        kind,
    )
