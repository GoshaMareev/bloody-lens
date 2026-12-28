import sys
import json
import urllib.request

phase, cid = sys.argv[1:]
with urllib.request.urlopen("http://127.0.0.1:8080/api/metrics?cid=" + cid) as response:
    payload = json.load(response)
assert payload["selected"] == cid
row = next(r for r in payload["containers"] if r["cid"] == cid)
episodes = [a for a in payload["incidents"] if a["cid"] == cid]
print(json.dumps(dict(phase=phase, row=row, episodes=episodes)))
assert payload["now"] - row["ts"] <= 15000
if phase == "load":
    assert row["cpu"] > 30 and row["ram"] > 100 * 1024**2
    assert row["rx"] > 256 * 1024 and row["tx"] > 256 * 1024
    assert set(row["alerts"]) == {"cpu", "ram", "rx", "tx"}
else:
    assert not row["alerts"] and row["cpu"] < 25 and row["ram"] < 64 * 1024**2
if phase == "recovery":
    assert {e["metric"] for e in episodes} == {"cpu", "ram", "rx", "tx"}
    assert len(episodes) == 4
