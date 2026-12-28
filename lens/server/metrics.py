"""Container telemetry. Rates use collector time, thresholds use prior samples only."""

from collections import deque
import json
from pathlib import Path
from statistics import median
import threading
import time

import live

SAMPLE = Path("/samples/current.json")
FIELDS = ("cpu", "ram", "rx", "tx")
MIB = 1024**2
GAP = 15_000
LAST = {"stamp": 0, "skipped": 0, "count": 0}


class Detector:
    def __init__(self):
        self.history = deque(maxlen=60)
        self.hits = 0
        self.start = 0
        self.first = 0
        self.threshold = None

    def limit(self, metric, capacity):
        hard = (
            90
            if metric == "cpu"
            else 0.85 * capacity
            if metric == "ram" and capacity
            else None
        )
        if len(self.history) < 6:
            return hard
        center = median(self.history)
        mad = median(abs(v - center) for v in self.history)
        floor = {"cpu": 30, "ram": 64 * MIB, "rx": MIB / 4, "tx": MIB / 4}[metric]
        factor = {"cpu": 0.75, "ram": 0.25, "rx": 3, "tx": 3}[metric]
        dynamic = center + max(floor, 6 * mad, factor * center)
        return min(hard, dynamic) if hard is not None else dynamic

    def check(self, metric, value, capacity, ts):
        limit = self.threshold if self.hits else self.limit(metric, capacity)
        if limit is not None and value >= limit:
            if not self.hits:
                self.start = ts
                self.first = value
                self.threshold = limit
            self.hits += 1
            if self.hits >= 2:
                return (
                    self.start,
                    limit,
                    max(value, self.first) if self.hits == 2 else value,
                )
        else:
            self.hits = 0
            self.history.append(value)
        return None


class Monitor:
    def __init__(self):
        self.traces = {}
        self.last = 0

    def observe(self, batch):
        ts = batch["stamp"]
        if ts <= self.last:
            return []
        if ts - self.last > GAP:
            self.traces.clear()
        current = {}
        rows = []
        for row in batch["rows"]:
            alerts = {}
            confirmed = {}
            limits = {}
            for key in FIELDS:
                if row[key] is None:
                    continue
                pair = (row["cid"], key)
                trace = self.traces.get(pair) or Detector()
                current[pair] = trace
                alarm = trace.check(key, row[key], row["capacity"], ts)
                if alarm:
                    alerts[key], limits[key], confirmed[key] = alarm
            rows.append(
                dict(row, ts=ts, alerts=alerts, limits=limits, confirmed=confirmed)
            )
        self.traces = current
        self.last = ts
        return rows


def worker():
    global LAST
    monitor = Monitor()
    while True:
        try:
            batch = json.loads(SAMPLE.read_bytes())
            if time.time() * 1000 - batch["stamp"] <= GAP:
                rows = monitor.observe(batch)
                if rows:
                    body = b"\n".join(json.dumps(r).encode() for r in rows)
                    live.ch("INSERT INTO metrics FORMAT JSONEachRow", body)
                    LAST = dict(
                        stamp=batch["stamp"], skipped=batch["skipped"], count=len(rows)
                    )
        except FileNotFoundError:
            pass
        except (ValueError, OSError, KeyError, TypeError) as error:
            print("Metrics storage:", type(error).__name__, flush=True)
        time.sleep(1)


def init():
    live.ch("""CREATE TABLE IF NOT EXISTS metrics (
       cid String, name String, ts UInt64, cpu Nullable(Float64), ram Nullable(UInt64),
       capacity Nullable(UInt64), rx Nullable(UInt64), tx Nullable(UInt64),
       alerts Map(String,UInt64), limits Map(String,Float64)
    ) ENGINE=ReplacingMergeTree PARTITION BY toDate(intDiv(ts,1000))
      ORDER BY (cid,ts) TTL toDateTime(intDiv(ts,1000)) + INTERVAL 7 DAY DELETE""")
    live.ch(
        "ALTER TABLE metrics ADD COLUMN IF NOT EXISTS confirmed Map(String,Float64)"
    )
    threading.Thread(target=worker, daemon=True).start()


def report(args):
    minutes = int(args.get("minutes", "15"))
    if minutes not in (15, 60, 1440):
        raise ValueError("Неизвестный интервал метрик")
    now = int(time.time() * 1000)
    since = now - minutes * 60_000
    containers = live.ch(
        """SELECT * FROM metrics WHERE ts>={since:UInt64}
        ORDER BY ts DESC, name LIMIT 1 BY cid""",
        since=since,
    )
    selected = args.get("cid", "")
    if not any(r["cid"] == selected for r in containers):
        selected = next(
            (r["cid"] for r in containers if r["alerts"] and now - r["ts"] <= GAP), None
        )
        if not selected and containers:
            selected = max(containers, key=lambda r: (r["ts"], r["cpu"] or 0))["cid"]
    series = []
    incidents = []
    if containers:
        series = live.ch(
            """SELECT max(ts) AS stamp,max(cpu) AS c,max(ram) AS m,
            max(rx) AS r,max(tx) AS t, groupUniqArrayArray(mapKeys(alerts)) AS flags
            FROM metrics WHERE cid={cid:String} AND ts>={since:UInt64}
            GROUP BY intDiv(ts,{width:UInt64}) ORDER BY stamp""",
            cid=selected,
            since=since,
            width=minutes * 1000 // 3,
        )
        incidents = live.ch(
            """SELECT cid,any(name) AS container,metric,
           alerts[metric] AS started, max(ts) AS last, any(limits[metric]) AS threshold,
           max(if(mapContains(confirmed,metric),confirmed[metric],
               multiIf(metric='cpu',cpu,metric='ram',toFloat64(ram),metric='rx',toFloat64(rx),toFloat64(tx)))) AS peak
           FROM metrics ARRAY JOIN mapKeys(alerts) AS metric
           WHERE ts>={since:UInt64} GROUP BY cid,metric,started ORDER BY last DESC LIMIT 50""",
            since=since,
        )
    return dict(
        now=now,
        collector=LAST,
        containers=containers,
        selected=selected,
        series=series,
        incidents=incidents,
    )
