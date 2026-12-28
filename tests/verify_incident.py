import json
import re
import sys
import time
from urllib.request import Request, urlopen

cid = sys.argv[1]
assert re.fullmatch("[a-f0-9]{64}", cid)
paid = sys.argv[2] == "--openrouter"


def call(arm=None):
    base = "http://127.0.0.1:8080/api/incidents"
    request = Request(
        base + ("/arm" if arm is not None else ""),
        data=json.dumps({"cid": arm}).encode() if arm is not None else None,
        headers={"Content-Type": "application/json", "X-Lens": "local"},
    )
    with urlopen(request, timeout=10) as result:
        return json.load(result)


armed = False
try:
    for attempt in range(55):
        info = call()
        if paid and not armed:
            assert info["ready"] and not info["grant"], (
                "Connect OpenRouter and cancel any outstanding permission first"
            )
            if any(x["cid"] == cid for x in info["containers"]):
                armed = call(cid)["grant"]["cid"] == cid
                assert armed
                print("Armed once", cid[:12])
            assert attempt < 12 or armed
        rows = [c for c in info["cases"] if c["cid"] == cid]
        if rows:
            (case,) = rows
            print(case["name"], case["state"], [s["metric"] for s in case["signals"]])
            if case["state"] in ("done", "failed") or (
                not paid and case["state"] == "ready"
            ):
                e = case["evidence"]
                print(
                    e["prompt"], case["answer"], case["cost"], case["elapsed"], sep="\n"
                )
                assert {"cpu", "ram"} <= {s["metric"] for s in case["signals"]}
                assert e["before"]["http"] and not e["before"]["server"]
                assert (
                    e["during"]["codes"]["503"] >= 5
                    and "Очередь" in e["guide"]["title"]
                )
                assert "synthetic" not in e["prompt"] and cid not in e["prompt"]
                assert case["automatic"] == paid and case["state"] == (
                    "done" if paid else "ready"
                )
                if paid:
                    assert not info["grant"] and case["answer"]
                print("PASS")
                break
        time.sleep(3)
    else:
        raise TimeoutError("No final incident")
finally:
    if armed and (call()["grant"] or {}).get("cid") == cid:
        call("")
