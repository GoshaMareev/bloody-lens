"""Black-box checks against a disposable Compose project, no OpenRouter calls."""

import json
import time
import live
import metrics
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode


def call(path, payload=None, expected=200, **args):
    req = Request(
        "http://127.0.0.1:8080/api/" + path + "?" + urlencode(args),
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json", "X-Lens": "local"},
    )
    try:
        with urlopen(req, timeout=15) as response:
            assert response.status == expected
            return json.load(response)
    except HTTPError as error:
        assert error.code == expected, (path, error.code)
        return json.load(error)


assert call("projects") == [dict(id="bloody-lens", name="Bloody Lens")]
project = dict(name="Test Gateway", id="test-gateway")
assert call("projects", project, 201) == project
call("projects", project, 400)
call("projects", dict(name="invalid", id="bad/name"), 400)
call("live", expected=400, project="missing")
events = [
    json.dumps(
        dict(
            ip="test",
            method="GET",
            status=code,
            ms=i + 1,
            path="/orders",
            ts=1796909000000 + i * 1000,
        )
    )
    for i, code in enumerate([200, 429, 504])
]
batch = dict(project=project["id"], source="integration", lines=events)
assert call("live/ingest", batch, 201)["accepted"] == 3
assert not call("live", project="bloody-lens", q="/orders")["rows"]
assert len(call("live", project=project["id"], q="ORDERS")["rows"]) == 3
assert call("live", project=project["id"], level="warn")["rows"][0]["raw"] == events[1]
assert call("live", project=project["id"], level="error")["rows"][0]["raw"] == events[2]
snapshot = call("live/snapshot", {}, 201, project=project["id"])
assert snapshot["valid"] == 3
assert call("report", id=snapshot["id"])["requests"] == 3
assert call("search", q="orders", source=snapshot["id"], mode="text")["count"] == 3
preview = call("rag/preview", dict(question="Почему 504?", source=snapshot["id"]))
assert "HTTP 504" in preview["prompt"]
assert preview["refs"][0]["diagnostics"]["path"] == "/orders"
call("live/ingest", dict(batch, lines=["WARN test log"]), 201)
assert (
    call("live/snapshot", {}, 201, project=project["id"], q="test log")["kind"]
    == "text"
)
print(
    "OK: projects, validation, event isolation, filters, snapshot, Blood, Search, RAG preview and text logs"
)

# Feed deterministic data into the isolated ClickHouse. The integration
# environment doesn't need a collector or access to the host Docker daemon.
monitor = metrics.Monitor()
start = int(time.time() * 1000) - 50000
samples = []
for i in range(10):
    sample = dict(
        cid="1" * 64,
        name="test-probe",
        ram=2000,
        capacity=50000,
        rx=1,
        tx=1,
        cpu={6: 80, 7: 65}.get(i, 2),
    )
    samples.extend(monitor.observe(dict(stamp=start + i * 5000, rows=[sample])))
live.ch(
    "INSERT INTO metrics FORMAT JSONEachRow",
    b"\n".join(json.dumps(row).encode() for row in samples),
)
data = call("metrics", minutes=15)
assert data["selected"] == sample["cid"]
assert not data["containers"][0]["alerts"]
assert any("cpu" in row["flags"] for row in data["series"])
(episode,) = data["incidents"]
assert (
    episode["peak"] == 80
    and episode["metric"] == "cpu"
    and episode["started"] == start + 30000
)
call("metrics", minutes=5, expected=400)
print("OK: ClickHouse metrics, chart, incident peak, recovery and interval validation")
