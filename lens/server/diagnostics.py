"""Compare one route with its own recent baseline, using existing immutable logs."""

from collections import Counter
import datetime as dt
import json

import store

MINUTE = 60_000
OPTIONAL = {
    "queue_ms": "Очередь шлюза P95, мс",
    "upstream_ms": "Ожидание upstream P95, мс",
    "gateway_cpu_pct": "CPU шлюза P95, %",
    "workers": "Занятость пула P95, %",
}


def telemetry(raw, ms):
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return
    if not isinstance(data, dict):
        return
    for name in ("queue_ms", "upstream_ms"):
        value = data.get(name)
        if type(value) is int and 0 <= value <= ms:
            yield name, value
    cpu = data.get("gateway_cpu_pct")
    if type(cpu) in (int, float) and 0 <= cpu <= 100:
        yield "gateway_cpu_pct", round(cpu, 1)
    busy, limit = data.get("workers_busy"), data.get("workers_limit")
    if type(busy) is int and type(limit) is int and 0 <= busy <= limit and limit:
        yield "workers", round(100 * (busy / limit), 1)


def period(db, path, start, end):
    # Keep the denominator independent of the status filter used to find the incident.
    latency, others = Counter(), Counter()
    samples = {name: Counter() for name in OPTIONAL}
    codes = Counter()
    upstream_errors = 0
    for local, status, ms, raw in db.execute(
        """SELECT path=?1, status, ms, CASE WHEN path=?1 THEN raw END
           FROM entries WHERE status IS NOT NULL AND ts>=?2 AND ts<?3""",
        (path, start, end),
    ):
        if not local:
            others[ms] += 1
            continue
        latency[ms] += 1
        codes[status] += 1
        for name, value in telemetry(raw, ms):
            samples[name][value] += 1
            if name == "upstream_ms" and status >= 500:
                upstream_errors += 1

    n = latency.total()

    def p95(hist):
        count = hist.total()
        if not count:
            return None
        value = str(store.pct(hist, count, 95))
        if hist is not others and count < n:
            value += f" ({count}/{n})"
        return value

    server = sum(count for code, count in codes.items() if code >= 500)
    values = {
        "Запросов": str(n) if end > start else None,
        "Запросов в секунду": f"{1000 * n / (end - start):.2f}"
        if end > start
        else None,
        "Доля 5xx": f"{server / n:.2%}" if n else None,
        "Доля 503": f"{codes[503] / n:.2%}" if n else None,
        "Доля 504": f"{codes[504] / n:.2%}" if n else None,
        "Ответ P95, мс": p95(latency),
        "Другие пути P95, мс": p95(others),
    }
    for name, label in OPTIONAL.items():
        values[label] = p95(samples[name])
    values["Замеры upstream у 5xx"] = (
        f"{upstream_errors} из {server}" if server and samples["upstream_ms"] else None
    )
    return values


def compare(db, path, minute, lo, hi):
    start = minute * MINUTE
    baseline = max(lo, start - 5 * MINUTE)
    prev = period(db, path, baseline, start)
    now = period(db, path, max(start, lo), min(start + MINUTE, hi))
    stamp = dt.datetime.fromtimestamp(start / 1000, dt.timezone.utc).strftime(
        "%Y-%m-%d %H:%M"
    )
    duration = max(0, start - baseline)
    before = (
        f"За {duration // MINUTE} мин до"
        if duration % MINUTE == 0
        else f"За {duration / 1000:g} с до"
    )
    if not duration:
        before = "Нет базы"
    current = stamp[-5:]
    if start < lo or start + MINUTE > hi:
        current += " (часть минуты)"
    rows = [
        [label, prev[label] or "—", now[label] or "—"]
        for label in prev
        if prev[label] or now[label]
    ]
    missing = [label.split(" P95")[0] for label in OPTIONAL.values() if not now[label]]
    note = (
        "Нет измерений в выбранную минуту — " + ", ".join(missing) + "."
        if missing
        else ""
    )
    if any("(" in cell for row in rows for cell in row[1:]):
        note += " В скобках указано покрытие измерений."
    if (now["Замеры upstream у 5xx"] or "").startswith("0 из"):
        note += " Для самих 5xx ожидание upstream неизвестно. P95 по другим статусам их не описывает."
    return dict(
        path=path[:100],
        stamp=stamp,
        before=before,
        current=current,
        rows=rows,
        note=note.strip(),
    )


def describe(data):
    # Raw sample sizes are useful in the UI, but the intervals differ in length.
    # Give the model comparable per-second rates only.
    lines = [
        f"Все статусы на {data['path']}, {data['stamp']} UTC. {data['before']} → {data['current']}.",
        *(
            f"{label} {before} → {current}"
            for label, before, current in data["rows"]
            if label != "Запросов"
        ),
    ]
    if data["note"]:
        lines.append(data["note"])
    return "\n".join(lines)
