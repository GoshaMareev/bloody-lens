"""Real CPU and working set. Deterministic, synthetic gateway logs."""

import json
import time

time.sleep(2)
start = time.monotonic()
block = None
i = 0
while (elapsed := time.monotonic() - start) < 104:
    loaded = 48 <= elapsed < 75
    if loaded and block is None:
        block = bytearray(96 * 1024**2)
    elif not loaded:
        block = None
    print(
        json.dumps(
            dict(
                method="GET",
                path="/synthetic/orders",
                ip="192.0.2.1",
                status=503 if loaded and i % 2 else 200,
                ms=960 if loaded else 70,
                queue_ms=890 if loaded else 4,
                upstream_ms=60,
                ts=int(time.time() * 1000),
            )
        ),
        flush=True,
    )
    i += 1
    if loaded:
        deadline = time.monotonic() + 0.38
        while time.monotonic() < deadline:
            pass
    else:
        time.sleep(0.4)
