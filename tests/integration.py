"""Black-box checks against a disposable Compose project, no OpenRouter calls."""

import json
import time
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import incidents
import live
import metrics
import rag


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
start = int(time.time() * 1000) - 65000


# Historical Docker timestamps, identical source name on two different containers.
def event_at(offset, code, cid="1" * 64, key="test-gateway"):
    row = live.event(
        key, "test-probe", json.dumps(dict(status=code, ms=950, path="/private-token"))
    )
    return dict(row, event_ms=start + offset, cid=cid)


live.insert(
    [
        event_at(12000, 200),
        event_at(30000, 503),
        event_at(30100, 200),
        event_at(30000, 504, "2" * 64),
        event_at(30000, 502, key="bloody-lens"),
        event_at(41000, 501),
    ]
)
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

for _ in range(12):
    result = call("incidents")
    if result["cases"] and result["cases"][0]["state"] == "ready":
        break
    time.sleep(1)
(case,) = result["cases"]
assert not result["ready"] and not result["grant"] and not case["automatic"]
e = case["evidence"]
assert e["project"] == "test-gateway" and e["during"]["codes"] == {"503": 1}
assert e["before"]["http"] == 1 and e["during"]["http"] == 2
assert e["metrics"]["cpu"]["before"] == 2 and e["metrics"]["cpu"]["during"] == 80
assert "private-token" not in json.dumps(result) and "Очередь" in e["prompt"]
call("incidents/arm", dict(cid=case["cid"]), 400)
call("incidents/analyze", dict(id=case["id"], approved=e["prompt"]), 400)

# Keep the mock worker separate from the real worker in the Compose server.
connect = live.pg
with connect() as db:
    db.execute("CREATE SCHEMA mock_worker")
    db.execute(
        "CREATE TABLE mock_worker.investigations (LIKE public.investigations INCLUDING ALL)"
    )


def mock_database():
    db = connect()
    db.execute("SET search_path=mock_worker")
    return db


with (
    patch.object(live, "pg", side_effect=mock_database),
    patch.object(rag, "health", return_value={"ready": True}),
    patch.object(incidents, "now", return_value=start + 29000),
):
    incidents.arm(case["cid"])
    with (
        patch.object(incidents, "now", return_value=start + 65000),
        patch.object(rag, "generate", return_value=("demo", 0.0)) as generate,
    ):
        incidents.sync()
        for _ in range(50):
            saved = incidents.cases()[0]
            if saved["state"] == "done":
                break
            time.sleep(0.05)
        incidents.sync()
        assert (
            not incidents.policy() and saved["automatic"] and saved["answer"] == "demo"
        )
        assert generate.call_count == 1 and not incidents.reserve(saved, False)
print(
    "OK: incident isolation, source windows, one-time authorization, mock dispatch and deduplication"
)
