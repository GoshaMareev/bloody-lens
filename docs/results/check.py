"""Recalculate the published statistics from recorded runs. No network or services."""

import json
from math import isclose
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
MIB = 1024**2


def check(name, rounds):
    data = json.loads((ROOT / f"{name}.json").read_text())
    if set(data["languages"]) != {"blood", "rust", "go"}:
        raise ValueError(f"Unexpected language set in {name}")
    if data["runs"] != rounds or data["warmups"] != 1:
        raise ValueError(f"Unexpected run count in {name}")
    report = data["report"]
    if (
        report["invalid"]
        or sum(x["count"] for x in report["routes"].values()) != report["requests"]
    ):
        raise ValueError(f"Invalid request totals in {name}")
    for lang in ("blood", "rust", "go"):
        result = data["languages"][lang]
        samples = result["samples"]
        if sorted(s["round"] for s in samples) != list(range(1, rounds + 1)):
            raise ValueError(f"Missing or duplicate rounds in {name}/{lang}")
        metrics = {
            key: median(s[key] for s in samples)
            for key in ("seconds", "rss_bytes", "cpu_pct")
        }
        metrics["mib_s"] = data["bytes"] / MIB / metrics["seconds"]
        metrics["records_s"] = report["requests"] / metrics["seconds"]
        for key, value in metrics.items():
            if not isclose(value, result["median"][key]):
                raise ValueError(f"Mismatch for {name}/{lang}/{key}")
        print(
            f"{name:6} {lang:5} {metrics['seconds']:7.4f} s  {metrics['mib_s']:5.1f} MiB/s  {metrics['rss_bytes'] / MIB:5.2f} MiB RSS"
        )
    return data


if __name__ == "__main__":
    docker = check("docker", 10)
    native = check("macos", 10)
    large = check("scale", 3)
    if any(docker[key] != native[key] for key in ("sha256", "bytes", "report")):
        raise ValueError(
            "Different input digest, size or output between the two 100 MiB series"
        )
    if (
        large["bytes"] != 10 * native["bytes"]
        or large["report"]["requests"] != 10 * native["report"]["requests"]
        or large["report"]["unique_ips"] != native["report"]["unique_ips"]
        or large["report"]["routes"].keys() != native["report"]["routes"].keys()
    ):
        raise ValueError("Unexpected input size, request count or keys in scale series")
    print("OK: 69 recorded samples, 9 summaries")
