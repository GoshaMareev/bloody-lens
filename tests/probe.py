"""Exercise public read-only Lens routes and emit one JSONL log per request."""

import json
import time
from urllib.request import Request, urlopen

for index in range(24):
    path = ["/api/health", "/api/sources", "/api/projects", "/api/rag/status"][
        index % 4
    ]
    start = time.monotonic()
    req = Request("http://lens:8080" + path, headers={"Host": "localhost"})
    with urlopen(req, timeout=10) as response:
        response.read()
        print(
            json.dumps(
                dict(
                    ts=int(time.time() * 1000),
                    ip="probe",
                    path=path,
                    method="GET",
                    ms=round((time.monotonic() - start) * 1000),
                    status=response.status,
                )
            ),
            flush=True,
        )
    time.sleep(0.35)
