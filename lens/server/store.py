"""Per-source immutable indexes. Publish a complete import with one rename."""

import datetime as dt
import functools
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid
from contextlib import closing

from analyze import NGINX, convert

ROOT = Path(os.environ.get("LENS_DATA", "/data"))
ROOT.mkdir(exist_ok=True, parents=True)
PAGE = 40
MAX = 2 * 1024**3


def folder(key):
    if (
        not re.fullmatch(r"[a-f0-9]{32}", key)
        or not (ROOT / key / "info.json").is_file()
    ):
        raise ValueError("Источник не найден")
    return ROOT / key


def sources():
    items = []
    for path in ROOT.glob("*/info.json"):
        if not path.parent.name.startswith("."):
            try:
                items.append(json.loads(path.read_text()))
            except FileNotFoundError:
                pass
    # Keep the original demo as the default on existing volumes after upgrades.
    return sorted(
        items,
        key=lambda row: (
            row["demo"],
            row["demo"] and row["name"] != "api-gateway.jsonl",
            -row["created"],
        ),
    )


def db(key):
    return sqlite3.connect(f"file:{folder(key)}/index.db?mode=ro&immutable=1", uri=True)


def parse_time(value):
    if isinstance(value, (float, int)) and math.isfinite(value) and 0 < value < 10**14:
        return int(value if value > 10**11 else value * 1000)
    if isinstance(value, str):
        try:
            d = dt.datetime.fromisoformat(value)
            return int(
                (d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)).timestamp()
                * 1000
            )
        except (ValueError, OverflowError, OSError):
            pass
    return None


def decode(raw, kind):
    if kind == "nginx":
        row = json.loads(convert(raw))
        row["method"] = raw.split(b'"')[1].split()[0].decode()
        try:
            when = raw.split(b"[", 1)[1].split(b"]", 1)[0].decode()
            row["ts"] = int(
                dt.datetime.strptime(when, "%d/%b/%Y:%H:%M:%S %z").timestamp() * 1000
            )
        except (IndexError, ValueError):
            pass
    else:
        row = json.loads(raw)
    if not isinstance(row, dict):
        raise ValueError()
    ip, path, status, ms = [row[k] for k in ("ip", "path", "status", "ms")]
    if not all(isinstance(x, str) and x and "\x00" not in x for x in (ip, path)):
        raise ValueError()
    if (
        type(status) is not int
        or type(ms) is not int
        or not (100 <= status <= 599 and 0 <= ms <= 600000)
    ):
        raise ValueError()
    method = row.get("method") or "—"
    if not isinstance(method, str):
        raise ValueError()
    ts = parse_time(row.get("ts", row.get("timestamp", row.get("time"))))
    return ts, method[:20].upper(), ip, path, status, ms


def ingest(stream, size, name, kind="auto", demo=False):
    if kind not in ("auto", "jsonl", "nginx", "text"):
        raise ValueError("Неизвестный формат")
    if not 0 < size <= MAX:
        raise ValueError("Нужен непустой файл размером до 2 ГиБ")
    key = uuid.uuid4().hex
    stage = Path(tempfile.mkdtemp(prefix=".import-", dir=ROOT))
    try:
        with (stage / "raw").open("wb") as out:
            left = size
            while left:
                block = stream.read(min(262144, left))
                if not block:
                    raise ValueError("Загрузка прервана")
                out.write(block)
                left -= len(block)
        with (
            (stage / "raw").open("rb") as src,
            (stage / "normalized").open("wb") as clean,
            closing(sqlite3.connect(stage / "index.db")) as con,
        ):
            con.executescript("""
                PRAGMA journal_mode=OFF;
                PRAGMA synchronous=OFF;
                CREATE TABLE entries(line INTEGER PRIMARY KEY, raw TEXT, ts INTEGER, method TEXT, ip TEXT, path TEXT, status INTEGER, ms INTEGER);
            """)
            if kind == "auto":
                first = next(
                    (
                        s.strip()
                        for s in iter(lambda: src.readline(1048577), b"")
                        if s.strip()
                    ),
                    b"",
                )
                ext = Path(name).suffix.lower()
                if ext in (".md", ".txt", ".csv", ".rst"):
                    kind = "text"
                elif ext in (".ndjson", ".jsonl") or first.startswith(b"{"):
                    kind = "jsonl"
                elif NGINX.fullmatch(first):
                    kind = "nginx"
                else:
                    kind = "text"
                src.seek(0)
            lines = valid = timed = 0
            for raw in iter(lambda: src.readline(1048578), b""):
                if len(raw.rstrip(b"\r\n")) > 1048576 or b"\0" in raw:
                    raise ValueError(
                        "Нужен текст без двоичных данных, до 1 МиБ на строку"
                    )
                lines += 1
                text = raw.decode("utf-8").rstrip("\r\n")
                data = (None,) * 6
                if kind != "text":
                    try:
                        ts, method, ip, path, status, ms = decode(raw, kind)
                        normalized = json.dumps(
                            dict(ip=ip, path=path, status=status, ms=ms),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ).encode()
                        if len(normalized) > 1048576:
                            raise ValueError()
                        clean.write(normalized + b"\n")
                        data = ts, method, ip, path, status, ms
                        valid += 1
                        timed += ts is not None
                    except (
                        ValueError,
                        KeyError,
                        IndexError,
                        TypeError,
                        OverflowError,
                        RecursionError,
                    ):
                        pass
                con.execute(
                    "INSERT INTO entries VALUES (?,?,?,?,?,?,?,?)", (lines, text, *data)
                )
            if kind != "text" and not valid:
                raise ValueError(
                    "Нет событий с ip, path, status и ms. Для обычного текста выберите «Документ»."
                )
            con.executescript("""
                CREATE INDEX by_time ON entries(ts) WHERE status IS NOT NULL;
                CREATE VIRTUAL TABLE words USING fts5(raw,content='entries',content_rowid='line',tokenize='unicode61');
                INSERT INTO words(words) VALUES('rebuild');
            """)
            lo, hi = con.execute(
                "SELECT min(ts),max(ts) FROM entries WHERE status IS NOT NULL"
            ).fetchone()
        report = None
        if valid:
            with (stage / "normalized").open("rb") as f:
                report = json.loads(
                    subprocess.check_output(["/app/analyze"], stdin=f, timeout=180)
                )
            if report["requests"] != valid:
                raise ValueError("Не все события прошли проверку Blood")
            report["invalid"] = lines - valid
            (stage / "report.json").write_text(json.dumps(report))
        (stage / "normalized").unlink()
        info = dict(
            id=key,
            name=name[:150],
            kind=kind,
            lines=lines,
            valid=valid,
            size=size,
            demo=demo,
            created=time.time(),
            timed=bool(valid and timed == valid and hi > lo),
            start=lo,
            end=hi,
        )
        (stage / "info.json").write_text(json.dumps(info))
        stage.rename(ROOT / key)
        return info
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def window(meta, minutes):
    if minutes < 0:
        raise ValueError("Нужен положительный интервал")
    if meta["timed"]:
        hi = meta["end"] + 1
        lo = max(meta["start"], hi - minutes * 60000) if minutes else meta["start"]
        return "ts", lo, hi
    return "line", 1, meta["lines"] + 1


def pct(hist, total, p):
    k = (total * p + 99) // 100
    for ms, num in sorted(hist.items()):
        k -= num
        if k <= 0:
            return ms
    return 0


@functools.lru_cache(maxsize=16)
def overview(key, minutes):
    meta = json.loads((folder(key) / "info.json").read_text())
    if not meta["valid"]:
        raise ValueError("Нужен источник логов")
    col, lo, hi = window(meta, minutes)
    where = f"status IS NOT NULL AND {col}>=? AND {col}<?"
    args = (lo, hi)
    buckets = min(60, hi - lo)

    def boundary(i):
        return lo + (i * (hi - lo) + buckets - 1) // buckets

    series = [
        dict(
            n=0,
            errors=0,
            server=0,
            ips=0,
            p95=0,
            lo=boundary(i),
            hi=boundary(i + 1),
        )
        for i in range(buckets)
    ]
    group = f"(({col}-{lo})*{buckets}/({hi - lo}))"
    with closing(db(key)) as con:
        for i, n, errors, server, ips in con.execute(
            f"SELECT {group},count(*),sum(status>=400),sum(status>=500),count(distinct ip) FROM entries WHERE {where} GROUP BY 1",
            args,
        ):
            series[i].update(n=n, errors=errors, server=server, ips=ips)
        codes = dict(
            con.execute(
                f"SELECT status/100,count(*) FROM entries WHERE {where} GROUP BY 1",
                args,
            )
        )
        hist = [{} for i in series]
        total = {}
        for i, ms, n in con.execute(
            f"SELECT {group},ms,count(*) FROM entries WHERE {where} GROUP BY 1,2", args
        ):
            hist[i][ms] = n
            total[ms] = total.get(ms, 0) + n
        for b, h in zip(series, hist):
            b["p95"] = pct(h, b["n"], 95)
        routes = [
            dict(zip(["path", "count", "avg", "max", "errors"], r))
            for r in con.execute(
                f"SELECT path,count(*),avg(ms),max(ms),sum(status>=400) FROM entries WHERE {where} GROUP BY path ORDER BY count(*) DESC,path LIMIT 500",
                args,
            )
        ]
        n = sum(codes.values())
        if n == meta["valid"]:
            r = json.loads((folder(key) / "report.json").read_text())
            stats = dict(
                n=n,
                errors=r["errors_4xx"] + r["errors_5xx"],
                p95=r["p95_ms"],
                ips=r["unique_ips"],
                p99=r["p99_ms"],
            )
        else:
            ips = con.execute(
                f"SELECT count(distinct ip) FROM entries WHERE {where}", args
            ).fetchone()[0]
            stats = dict(
                n=n,
                errors=codes.get(4, 0) + codes.get(5, 0),
                p95=pct(total, n, 95),
                ips=ips,
                p99=pct(total, n, 99),
            )
    return dict(stats=stats, codes=codes, series=series, routes=routes, lo=lo, hi=hi)


def read(key, args):
    meta = json.loads((folder(key) / "info.json").read_text())
    col, lo, hi = window(meta, int(args.get("minutes", 0)))
    start = int(args.get("lo") or lo)
    end = int(args.get("hi") or hi)
    sql = f" FROM entries WHERE status IS NOT NULL AND {col}>=? AND {col}<?"
    params = [start, end]
    for field in ("method", "path", "ip"):
        if args.get(field):
            sql += f" AND {field}=?"
            params.append(args[field])
    code = args.get("code")
    if code:
        if code == "errors":
            sql += " AND status>=400"
        else:
            sql += " AND status/100=?"
            params.append(int(code))
    if args.get("slow"):
        sql += " AND ms>=1000"
    if args.get("q"):
        sql += " AND instr(lower(raw),lower(?))>0"
        params.append(args["q"])
    order = (
        "ms DESC,line DESC" if args.get("sort") == "slow" else col + " DESC,line DESC"
    )
    with closing(db(key)) as con:
        count = con.execute("SELECT count(*)" + sql, params).fetchone()[0]
        con.row_factory = sqlite3.Row
        rows = [
            dict(x)
            for x in con.execute(
                "SELECT *" + sql + f" ORDER BY {order} LIMIT 40 OFFSET ?",
                [*params, max(0, int(args.get("offset", 0)))],
            )
        ]
    return dict(count=count, rows=rows)


def search(args):
    t = time.perf_counter()
    query = args.get("q", "").strip()
    if not query or len(query) > 256 or "\0" in query:
        raise ValueError("Введите запрос до 256 символов")
    regex = args.get("mode") == "regex"
    tokens = re.findall(r'"([^"]+)"|([^\s"]+)', query)
    expr = " AND ".join(
        '"' + (a or b) + '"' + ("" if a else "*")
        for a, b in tokens
        if re.search(r"\w", a or b)
    )
    if not regex and not expr:
        raise ValueError("Для поиска по символам включите режим Regex")
    matches = []
    skip = max(0, int(args.get("offset", 0)))
    counts = {}
    for meta in sources():
        key = meta["id"]
        if args.get("source") and key != args["source"]:
            continue
        if args.get("kind") and args["kind"] != (
            "text" if meta["kind"] == "text" else "logs"
        ):
            continue
        with closing(db(key)) as con:
            if regex:
                with (folder(key) / "raw").open("rb") as src:
                    proc = subprocess.run(
                        ["/app/search", query, str(skip)],
                        stdin=src,
                        capture_output=True,
                        timeout=12,
                    )
                if proc.returncode:
                    raise ValueError(
                        "Blood не смог обработать выражение. Проверьте синтаксис Regex."
                    )
                res = json.loads(proc.stdout)
                count = res["count"]
                rows = [
                    con.execute(
                        "SELECT line,raw FROM entries WHERE line=?", (i,)
                    ).fetchone()
                    for i in res["lines"]
                ]
            else:
                count = con.execute(
                    "SELECT count(*) FROM words WHERE words MATCH ?", (expr,)
                ).fetchone()[0]
                rows = (
                    con.execute(
                        "SELECT rowid,raw FROM words WHERE words MATCH ? ORDER BY rank LIMIT 40 OFFSET ?",
                        (expr, skip),
                    ).fetchall()
                    if len(matches) < PAGE
                    else []
                )
            if count:
                counts[key] = count
            skip = max(0, skip - count)
            for line, raw in rows[: PAGE - len(matches)]:
                matches.append(dict(source=key, line=line, raw=raw))
    return dict(
        rows=matches,
        count=sum(counts.values()),
        counts=counts,
        elapsed=round((time.perf_counter() - t) * 1000, 1),
    )


def context(key, line):
    with closing(db(key)) as con:
        return dict(
            lines=con.execute(
                "SELECT line,raw FROM entries WHERE line BETWEEN ? AND ? ORDER BY line",
                (line - 3, line + 3),
            ).fetchall()
        )
