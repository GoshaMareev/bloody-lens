"""No listener, network, database access, user requests or dynamic Docker paths."""

from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import re
import socket
import time

OUT = Path("/samples")
INTERVAL = 5


class Engine(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(3)
        self.sock.connect("/var/run/docker.sock")


def read(path):
    conn = Engine("localhost")
    try:
        conn.request("GET", "/v1.45/containers/" + path)
        response = conn.getresponse()
        if response.status != 200:
            raise OSError("Docker stats HTTP %s" % response.status)
        return json.load(response)
    finally:
        conn.close()


def counters(stats, now):
    cpu = stats["cpu_stats"]
    mem = stats["memory_stats"]
    details = mem.get("stats", {})
    cache = details.get("total_inactive_file", details.get("inactive_file", 0))
    usage = mem.get("usage")
    if usage is not None and 0 < cache < usage:
        usage -= cache
    nets = stats.get("networks", {})
    return dict(
        time=now,
        total=cpu["cpu_usage"]["total_usage"],
        system=cpu.get("system_cpu_usage", 0),
        cores=cpu.get("online_cpus") or len(cpu["cpu_usage"].get("percpu_usage", [])),
        ram=usage,
        capacity=mem.get("limit"),
        **{
            k: sum(n[k + "_bytes"] for n in nets.values()) if nets else None
            for k in ("rx", "tx")
        },
    )


def rates(prev, cur):
    values = dict(cpu=None, ram=cur["ram"], capacity=cur["capacity"], rx=None, tx=None)
    if not prev or not 0 < (elapsed := cur["time"] - prev["time"]) <= 3 * INTERVAL:
        return values
    used = cur["total"] - prev["total"]
    system = cur["system"] - prev["system"]
    if used < 0:
        return values
    if system > 0 and cur["cores"]:
        values["cpu"] = round(100 * used / system * cur["cores"], 3)
    for k in ("rx", "tx"):
        if cur[k] is not None and prev[k] is not None and cur[k] >= prev[k]:
            values[k] = round((cur[k] - prev[k]) / elapsed)
    return values


def sample(item):
    cid = item["Id"]
    if not re.fullmatch("[0-9a-f]{64}", cid):
        return None
    try:
        stats = read(cid + "/stats?stream=false&one-shot=true")
        return (
            cid,
            (item.get("Names") or [cid[:12]])[0].lstrip("/"),
            counters(stats, time.monotonic()),
        )
    except (OSError, KeyError, ValueError, TypeError, http.client.HTTPException):
        return None


def main():
    prev = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        while True:
            start = time.monotonic()
            try:
                containers = read("json")
                rows = []
                current = {}
                for result in pool.map(sample, containers):
                    if result:
                        cid, name, cur = result
                        rows.append(
                            dict(cid=cid, name=name, **rates(prev.get(cid), cur))
                        )
                        current[cid] = cur
                prev = current
                batch = dict(
                    stamp=time.time_ns() // 1_000_000,
                    rows=rows,
                    skipped=len(containers) - len(rows),
                )
                if containers and not rows:
                    raise OSError("No container stats available")
                tmp = OUT / "next.tmp"
                tmp.write_text(json.dumps(batch, separators=(",", ":")))
                tmp.replace(OUT / "current.json")
            except (OSError, ValueError, http.client.HTTPException) as exc:
                print("Collector error:", type(exc).__name__, str(exc)[:100])
            time.sleep(max(0.1, INTERVAL - (time.monotonic() - start)))


if __name__ == "__main__":
    main()
