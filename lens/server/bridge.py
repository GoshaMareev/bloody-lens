"""Batch stdout and stderr of the one selected Docker container."""

import sys
import re
import datetime as dt
import time
import queue
import threading
import live


def pump(lines):
    for line in sys.stdin.buffer:
        line = line[:16384].decode("utf-8", "ignore").replace("\x00", "").rstrip()
        if line:
            lines.put(line)
    lines.put(None)


def docker_event(key, source, cid, line):
    # Docker CLI --timestamps emits RFC3339Nano even for historical --tail lines.
    stamp, _, raw = line.partition(" ")
    try:
        when = dt.datetime.fromisoformat(stamp)
        if not when.tzinfo or not raw.strip():
            return None
    except ValueError:
        return None
    return dict(
        live.event(key, source, raw), cid=cid, event_ms=int(when.timestamp() * 1000)
    )


def main(key, source, cid):
    if not re.fullmatch("[a-f0-9]{64}", cid):
        raise ValueError("Неверный Docker ID")
    live.require(key)
    lines = queue.Queue(1024)
    threading.Thread(target=pump, args=(lines,), daemon=True).start()
    print(f"{source} → {key}", flush=True)
    while True:
        first = lines.get()
        if first is None:
            return
        batch = [first]
        end = time.monotonic() + 1
        while len(batch) < 500:
            try:
                line = lines.get(timeout=max(0, end - time.monotonic()))
            except queue.Empty:
                break
            if line is None:
                lines.put(None)
                break
            batch.append(line)
        events = [
            item for row in batch if (item := docker_event(key, source, cid, row))
        ]
        if events:
            live.insert(events)


if __name__ == "__main__":
    main(*sys.argv[1:])
