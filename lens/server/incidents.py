"""Correlate Docker episodes locally. Only an explicit grant can call OpenRouter."""

import datetime as dt
import json
import sqlite3
import threading
import time
from contextlib import closing

from psycopg.types.json import Jsonb
import psycopg

import live
import rag

SYSTEM = """Ты дежурный инженер. По данным [1] и [2] и инструкции [3] напиши по-русски до четырёх предложений. Опиши влияние и ключевые числа, затем гипотезу и одну проверку. Ссылайся на [1], [2], [3]. Пик CPU дан в процентах одного ядра. Не путай задержку в очереди с временем внешнего ответа. Корреляция не доказывает причину. Не придумывай факты. Если измерений нет, укажи ограничение."""
MAX_BYTES = 3600
MAX_TOKENS = 300
LOCK = threading.Lock()
GRANT = None
DAY = 86_400_000
# Shipped, trusted runbooks only. Private uploads never enter unattended prompts.
GUIDES = (
    (
        "503 queue cpu",
        "Очередь шлюза",
        "При 503 сравните время в очереди с ожиданием внешнего ответа. Проверьте занятость пула обработчиков и ограничения CPU.",
    ),
    (
        "504 timeout upstream",
        "Таймауты",
        "При 504 проверьте таймауты и трассировки внешних вызовов. Внутреннюю причину задержки по данным шлюза установить нельзя.",
    ),
    (
        "ram memory",
        "Память",
        "Сопоставьте рост памяти с лимитом и событиями OOM. Разовый рост сам по себе не доказывает утечку.",
    ),
    (
        "cpu",
        "Процессор",
        "Сравните загрузку с квотой CPU контейнера и временем throttling. Загрузка одного ядра не означает исчерпания всех ядер.",
    ),
    (
        "rx tx network",
        "Сеть",
        "Проверьте размер запросов и ответов, повторы и потери пакетов. Рост скорости обмена не доказывает насыщение канала.",
    ),
)


def now():
    return time.time_ns() // 1_000_000


def clock(ts):
    return dt.datetime.fromtimestamp(ts / 1000, dt.timezone.utc).strftime("%H:%M:%S")


def retrieve(keys):
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(
            "CREATE VIRTUAL TABLE guides USING fts5(tags,title UNINDEXED,body UNINDEXED)"
        )
        db.executemany("INSERT INTO guides VALUES (?,?,?)", GUIDES)
        terms = rag.keywords(" ".join(keys)) + [k for k in keys if k in ("rx", "tx")]
        match = " OR ".join('"' + t + '"' for t in terms)
        row = db.execute(
            "SELECT title,body FROM guides WHERE guides MATCH ? ORDER BY rank,rowid LIMIT 1",
            (match,),
        ).fetchone()
        return dict(title=row[0], body=row[1])


def group(rows):
    cases = []
    for row in sorted(rows, key=lambda r: (r["cid"], r["started"])):
        if (
            not cases
            or cases[-1]["cid"] != row["cid"]
            or row["started"] > cases[-1]["last"] + 10000
        ):
            cases.append(
                dict(
                    id=f"{row['cid']}-{row['started']}",
                    cid=row["cid"],
                    name=row["container"],
                    started=row["started"],
                    last=row["last"],
                    signals=[],
                )
            )
        case = cases[-1]
        case["last"] = max(case["last"], row["last"])
        case["signals"].append(
            {k: row[k] for k in ("metric", "peak", "threshold", "started", "last")}
        )
    return cases


def p95(values):
    return sorted(values)[(len(values) * 95 - 1) // 100] if values else None


def summarize(rows):
    counts = {}
    timings = {k: [] for k in ("ms", "queue_ms", "upstream_ms")}
    http = 0
    errors = 0
    examples = []
    for row in rows:
        errors += row["level"] == "error"
        try:
            obj = json.loads(row["raw"])
        except (ValueError, RecursionError):
            continue
        if not isinstance(obj, dict):
            continue
        code = obj.get("status")
        if type(code) is not int or not 100 <= code <= 599:
            continue
        http += 1
        if code >= 500:
            counts[str(code)] = counts.get(str(code), 0) + 1
        sample = {}
        for k, values in timings.items():
            v = obj.get(k)
            if type(v) is int and 0 <= v <= 600000:
                values.append(v)
                sample[k] = v
        if len(examples) < 3 and code >= 500:
            examples.append(dict(at=row["event_ms"], status=code, **sample))
    return dict(
        lines=len(rows),
        errors=errors,
        http=http,
        server=sum(counts.values()),
        codes=counts,
        p95={k: p95(v) for k, v in timings.items()},
        coverage={k: len(v) for k, v in timings.items()},
        examples=examples,
    )


def describe_logs(data):
    if not data["lines"]:
        return "нет строк"
    if not data["http"]:
        return f"{data['lines']} строк, уровень error у {data['errors']}, нет HTTP-статусов"
    codes = ", ".join(
        f"{k}×{v}"
        for k, v in sorted(data["codes"].items(), key=lambda item: -item[1])[:3]
    )
    timed = ", ".join(
        f"{k}={v} ({data['coverage'][k]}/{data['http']})"
        for k, v in data["p95"].items()
        if v is not None
    )
    return (
        f"5xx {data['server']}/{data['http']} HTTP"
        + (f" ({codes})" if codes else "")
        + ("; P95 мс " + timed if timed else "")
    )


def collect(case):
    # CPU and byte rates describe the preceding five seconds.
    lo = case["started"] - 5000
    end = min(case["last"] + 5000, case["started"] + 60000)
    params = dict(cid=case["cid"], lo=lo, base=lo - 30000, end=end)
    points = live.ch(
        """SELECT ts,cpu,ram,rx,tx FROM metrics WHERE cid={cid:String}
      AND ts>={base:UInt64} AND ts<{end:UInt64} ORDER BY ts""",
        **params,
    )
    metrics = {}
    for k, unit, scale in (
        ("cpu", "%", 1),
        ("ram", "МиБ", 1048576),
        ("rx", "КиБ/с", 1024),
        ("tx", "КиБ/с", 1024),
    ):

        def peak(before):
            values = [
                p[k] for p in points if (p["ts"] < lo) == before and p[k] is not None
            ]
            return round(max(values) / scale, 2) if values else None

        metrics[k] = dict(unit=unit, before=peak(True), during=peak(False))
    # Scope both windows to the same immutable container ID and one project.
    groups = live.ch(
        """SELECT project,count() AS n FROM events WHERE cid={cid:String}
         AND event_ms>={lo:UInt64} AND event_ms<{end:UInt64}
         GROUP BY project ORDER BY n DESC, project LIMIT 1""",
        **params,
    )
    project = groups[0]["project"] if groups else None

    def logs(start, stop):
        if project is None:
            return summarize([])
        rows = live.ch(
            """SELECT event_ms,level,raw FROM events WHERE cid={cid:String}
              AND project={project:String} AND event_ms>={start:UInt64} AND event_ms<{stop:UInt64}
              ORDER BY event_ms DESC, received_ns DESC LIMIT 2000""",
            cid=case["cid"],
            project=project,
            start=start,
            stop=stop,
        )
        return summarize(rows)

    before = logs(lo - 30000, lo)
    during = logs(lo, end)
    tags = sorted(set(s["metric"] for s in case["signals"]))
    if during["codes"]:
        dominant = max(during["codes"], key=during["codes"].get)
        if dominant in ("503", "504"):
            tags = [dominant]
    guide = retrieve(tags)
    readings = ", ".join(
        f"{k.upper()} {v['unit']} {v['before'] if v['before'] is not None else '—'} → {v['during'] if v['during'] is not None else '—'}"
        for k, v in metrics.items()
    )
    prompt = f"""[1] UTC {clock(lo)}–{clock(end)}. Пики за 30 с до окна → в окне. {readings}.
[2] Логи того же контейнера, до 2000 последних строк за окно. До: {describe_logs(before)}. В окне: {describe_logs(during)}. Доли в скобках у P95 — покрытие.
[3] {guide["title"]}. {guide["body"]}"""
    return dict(
        project=project,
        lo=lo,
        end=end,
        metrics=metrics,
        before=before,
        during=during,
        guide=guide,
        prompt=prompt,
    )


def policy():
    with LOCK:
        return (
            GRANT
            if GRANT and GRANT["expires"] > now() and rag.health()["ready"]
            else None
        )


def arm(cid):
    global GRANT
    if not isinstance(cid, str):
        raise ValueError("Не указан контейнер")
    if cid:
        if not rag.health()["ready"]:
            raise ValueError("Подключите OpenRouter в Bloody RAG")
        if not live.ch(
            "SELECT 1 FROM metrics WHERE cid={cid:String} AND ts>={recent:UInt64} LIMIT 1",
            cid=cid,
            recent=now() - 15000,
        ):
            raise ValueError("Нет свежих метрик контейнера")
    with LOCK:
        GRANT = dict(cid=cid, since=now(), expires=now() + 1800000) if cid else None
        return dict(grant=GRANT)


def reserve(case, auto):
    global GRANT
    # Consume permission before dispatch, including on network failure.
    with LOCK:
        if auto:
            if (
                not GRANT
                or GRANT["cid"] != case["cid"]
                or not GRANT["since"] <= case["started"] <= now() < GRANT["expires"]
            ):
                return False
        with live.pg() as db:
            claimed = db.execute(
                """UPDATE investigations SET state='running', automatic=%s
                WHERE id=%s AND state='ready' RETURNING id""",
                (auto, case["id"]),
            ).fetchone()
        if claimed and auto:
            GRANT = None
        return bool(claimed)


def analyze(case, generation):
    state = "failed"
    answer = "Ответ не получен. Автоповтора нет."
    cost = None
    started = now()
    try:
        prompt = case["evidence"]["prompt"]
        if len((prompt + SYSTEM).encode()) > MAX_BYTES:
            raise ValueError("Контекст превышает лимит")
        with rag.LOCK:
            if generation != rag.GENERATION:
                raise ValueError("Подключение изменилось. Автоповтора нет.")
            text, cost = rag.generate(
                prompt, None, system=SYSTEM, max_tokens=MAX_TOKENS, capped=True
            )
        if text:
            state = "done"
            answer = text
    except rag.Unavailable as exc:
        answer = str(exc)
    except (ValueError, TypeError, KeyError, IndexError, OSError):
        answer = "Не удалось обработать запрос. Автоповтора нет."
    with live.pg() as db:
        db.execute(
            """UPDATE investigations SET state=%s,answer=%s,cost=%s,elapsed=%s WHERE id=%s""",
            (state, answer, cost, now() - started, case["id"]),
        )


def cases():
    with live.pg() as db:
        records = db.execute("""SELECT payload,state,answer,automatic,cost,elapsed FROM investigations
              ORDER BY last_ms DESC LIMIT 100""").fetchall()
    return [
        dict(
            obj, state=state, answer=answer, automatic=auto, cost=cost, elapsed=elapsed
        )
        for obj, state, answer, auto, cost, elapsed in records
    ]


def status():
    containers = live.ch(
        """SELECT cid,name FROM metrics WHERE ts>={recent:UInt64}
        ORDER BY ts DESC,name LIMIT 1 BY cid""",
        recent=now() - 15000,
    )
    return dict(cases=cases(), containers=containers, grant=policy(), **rag.health())


def manual(payload):
    generation = rag.GENERATION
    case = next((r for r in cases() if r["id"] == payload.get("id")), None)
    if (
        not case
        or not rag.health()["ready"]
        or case["state"] != "ready"
        or payload.get("approved") != case["evidence"]["prompt"]
    ):
        raise ValueError("Проверьте контекст и подключение OpenRouter")
    if not reserve(case, False):
        raise ValueError("Расследование уже запущено")
    threading.Thread(target=analyze, args=(case, generation), daemon=True).start()
    return {"ok": True}


def snapshot_due(case):
    # Freeze a single snapshot even when an anomaly continues for hours.
    return now() - case["last"] > 22000 or case["last"] - case["started"] >= 60000


def sync():
    items = group(
        live.ch(
            """SELECT cid,any(name) AS container,metric,
           alerts[metric] AS started,max(ts) AS last,any(limits[metric]) AS threshold,
           max(if(mapContains(confirmed,metric),confirmed[metric],
             multiIf(metric='cpu',cpu,metric='ram',toFloat64(ram),metric='rx',toFloat64(rx),toFloat64(tx)))) AS peak
           FROM metrics ARRAY JOIN mapKeys(alerts) AS metric
           WHERE ts>={since:UInt64} GROUP BY cid,metric,started ORDER BY last DESC LIMIT 1000""",
            since=now() - DAY,
        )
    )
    with live.pg() as db:
        db.execute("DELETE FROM investigations WHERE last_ms<%s", (now() - 7 * DAY,))
        known = dict(db.execute("SELECT id,state FROM investigations"))
    for case in sorted(items, key=lambda c: c["last"], reverse=True)[:100]:
        if known.get(case["id"], "open") != "open":
            continue
        final = snapshot_due(case)
        if final:
            case["evidence"] = collect(case)
        with live.pg() as db:
            db.execute(
                """INSERT INTO investigations(id,last_ms,payload,state) VALUES (%s,%s,%s,%s)
              ON CONFLICT(id) DO UPDATE SET last_ms=excluded.last_ms,payload=excluded.payload,state=excluded.state
              WHERE investigations.state='open'""",
                (case["id"], case["last"], Jsonb(case), "ready" if final else "open"),
            )
        generation = rag.GENERATION
        if (
            final
            and case["evidence"]["during"]["lines"]
            and policy()
            and reserve(case, True)
        ):
            threading.Thread(
                target=analyze, args=(case, generation), daemon=True
            ).start()


def worker():
    while True:
        try:
            sync()
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            sqlite3.Error,
            psycopg.Error,
        ) as exc:
            print("Incident worker:", type(exc).__name__, flush=True)
        time.sleep(5)


def init():
    with live.pg() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS investigations(
          id text PRIMARY KEY,last_ms bigint NOT NULL,payload jsonb NOT NULL,state text NOT NULL,
          automatic boolean NOT NULL DEFAULT false,answer text,cost double precision,elapsed integer)""")
        db.execute(
            "UPDATE investigations SET state='failed', answer='Сервер перезапущен. Автоповтора нет.' WHERE state='running'"
        )
    threading.Thread(target=worker, daemon=True).start()
