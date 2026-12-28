"""Batch stdout and stderr of the one selected Docker container."""

import sys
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


def main(key, source):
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
        live.insert([live.event(key, source, row) for row in batch])


if __name__ == "__main__":
    main(*sys.argv[1:])
