"""Run inside the image with disposable data and the production Blood binaries."""

from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import diagnostics
import rag
import server
import store


class Lens(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store.ROOT = Path(tmp.name)

    def load(self, name, text, kind="auto"):
        b = text.encode()
        return store.ingest(BytesIO(b), len(b), name, kind)

    def test_intervals(self):
        first = 1780025800000
        text = "\n".join(
            json.dumps(
                dict(
                    ts=first + i * 1200,
                    method="get",
                    ip=str(i % 3),
                    path="/route",
                    status=503 if i % 10 == 0 else 204,
                    ms=i,
                )
            )
            for i in range(100)
        )
        meta = self.load("log.jsonl", text)
        key = meta["id"]
        self.assertTrue(meta["timed"])
        self.assertEqual(
            store.overview(key, 0)["stats"],
            dict(n=100, errors=10, ips=3, p95=94, p99=98),
        )
        window = store.overview(key, 1)
        self.assertEqual(window["stats"], dict(n=50, errors=5, ips=3, p95=97, p99=99))
        self.assertEqual(sum(b["n"] for b in window["series"]), 50)
        for b in window["series"]:
            self.assertEqual(store.read(key, b)["count"], b["n"])
        self.assertEqual(
            store.read(key, dict(minutes=1, method="GET", code="5", sort="slow"))[
                "rows"
            ][0]["ms"],
            90,
        )

    def test_invalid(self):
        meta = self.load(
            "test.ndjson",
            '{"ip":"a","path":"/a","status":404,"ms":1000}\ninvalid\n{}\n',
        )
        key = meta["id"]
        self.assertFalse(meta["timed"])
        self.assertEqual(meta["valid"], 1)
        self.assertEqual(meta["lines"], 3)
        self.assertEqual(store.overview(key, 0)["stats"]["errors"], 1)
        self.assertEqual(store.read(key, dict(slow=1, code="4"))["count"], 1)
        self.assertEqual(store.search(dict(q="invalid", kind="logs"))["count"], 1)
        self.assertEqual(store.context(key, 2)["lines"][1], (2, "invalid"))

    def test_nginx(self):
        meta = self.load(
            "access.log",
            '192.0.2.4 - - [10/Oct/2026:13:55:36 +0000] "POST /a?q=1 HTTP/1.1" 504 12 "-" "curl" 1.253\n',
        )
        self.assertEqual(meta["kind"], "nginx")
        row = store.read(meta["id"], {})["rows"][0]
        self.assertEqual((row["method"], row["path"], row["ms"]), ("POST", "/a", 1253))
        self.assertTrue(row["ts"])

    def test_both_search_modes(self):
        a = self.load("a.md", "ошибка upstream timeout 504\n" * 36)
        self.load("b.txt", "504 upstream timeout\n" * 50 + "upstream and timeout")
        self.assertEqual(store.search(dict(q="ОШИБ"))["count"], 36)
        self.assertEqual(store.search(dict(q="upstream timeout"))["count"], 87)
        for mode, q in [("text", '"upstream timeout"'), ("regex", "50[34]")]:
            hits = []
            for offset in (0, 40, 80):
                r = store.search(dict(q=q, mode=mode, offset=offset))
                self.assertEqual(r["count"], 86)
                hits.extend((h["source"], h["line"]) for h in r["rows"])
            self.assertEqual(len(set(hits)), 86)
            self.assertEqual(
                store.search(dict(q=q, mode=mode, source=a["id"]))["count"], 36
            )
        with self.assertRaises(ValueError):
            store.search(dict(q="[", mode="regex"))

    def test_rag_aggregates(self):
        meta = self.load(
            "events.jsonl",
            "\n".join(
                json.dumps(
                    dict(
                        ip="1.2.3.4",
                        path=path,
                        status=code,
                        ms=ms,
                        ts="2026-01-02T" + time + "Z",
                    )
                )
                for path, code, ms, time in [
                    ("/a", 504, 1222, "13:40:02"),
                    ("/b", 200, 35, "13:37:01"),
                    ("/a", 504, 2400, "13:40:06"),
                    ("/c", 504, 2406, "13:21:04"),
                ]
            ),
        )
        response = rag.log_evidence("Где пик 504?", meta, 15)
        self.assertEqual(response[0]["line"], 3)
        self.assertIn("Пики совпали.", response[0]["stats"])
        self.assertIn("13:40 UTC (2 за минуту)", response[0]["stats"])
        self.assertIn(
            "P95 = 2406", rag.log_evidence("Какие P95 и P99?", meta, 0)[0]["stats"]
        )
        self.assertIn(
            "P95 = 2400", rag.log_evidence("Какие P95 и P99?", meta, 15)[0]["stats"]
        )
        self.assertFalse(rag.log_evidence("HTTP 504 на /b?", meta, 0))
        self.assertFalse(rag.log_evidence("Какая погода в Берлине?", meta, 0))
        self.assertFalse(rag.log_evidence("Ошибка 504 в 13:37?", meta, 0))

    def test_rag_distinct_peaks(self):
        # The busiest minute in the file falls outside the selected interval.
        rows = [("10", "/old", 504)] * 6 + [("39", "/pay", 504)] * 2
        rows += [("40", "/pay", 504)] + [("40", "/home", 200)] * 3
        rows += [("41", "/other", 503)] * 2
        meta = self.load(
            "traffic.jsonl",
            "\n".join(
                json.dumps(
                    dict(
                        ts=f"2026-01-02T13:{minute}:01Z",
                        path=path,
                        status=status,
                        ms=50,
                        ip="1.2.3.4",
                    )
                )
                for minute, path, status in rows
            ),
        )

        def stats(q):
            return rag.log_evidence(q, meta, 15)[0]["stats"]

        traffic = "Пик общей нагрузки (все запросы по всем путям) — 2026-01-02 13:40 UTC (4 за минуту)"
        filtered = stats("Где пик 504 на /pay?")
        self.assertIn(
            "Пик ошибок HTTP 504 · /pay — 2026-01-02 13:39 UTC (2 за минуту)", filtered
        )
        self.assertIn(traffic, filtered)
        self.assertIn("Пики в разные минуты", filtered)
        self.assertIn(traffic, stats("Когда пик нагрузки?"))
        self.assertNotIn("Пик ошибок", stats("Когда всплеск трафика?"))
        self.assertIn("Пик по фильтру HTTP 200", stats("Пик HTTP 200"))
        tied = stats("Пик 5xx")
        self.assertIn("Максимум повторялся", tied)
        self.assertNotIn("Пики ", tied)
        self.assertNotIn("Пик", stats("Сколько 504 в 13:40?"))
        comparison = stats("В 13:40 совпали пики 504 и нагрузки?")
        self.assertIn("13:39 UTC (2 за минуту)", comparison)
        self.assertIn(traffic, comparison)

    def test_diagnostics(self):
        server.telemetry_demo()
        server.telemetry_demo()
        (meta,) = store.sources()
        self.assertTrue(meta["demo"])

        def metrics(question):
            ref = rag.log_evidence(question, meta, 60)[0]
            data = ref["diagnostics"]
            self.assertIn(data["path"], ref["text"])
            return data, {
                label: (before, during) for label, before, during in data["rows"]
            }

        data, rows = metrics("Почему возникли ошибки 504?")
        self.assertEqual(data["stamp"], "2026-12-10 14:08")
        self.assertEqual(rows["Запросов"], ("300", "60"))
        self.assertEqual(rows["Доля 504"], ("0.00%", "50.00%"))
        self.assertEqual(rows["Очередь шлюза P95, мс"], ("4", "4"))
        self.assertEqual(rows["Ожидание upstream P95, мс"][1], "2000")
        self.assertEqual(rows["Замеры upstream у 5xx"][1], "30 из 30")
        data, rows = metrics("В чём причина 503?")
        self.assertEqual(data["path"], "/api/v1/search")
        self.assertEqual(data["current"], "14:17")
        self.assertEqual(rows["Доля 5xx"], ("0.00%", "50.00%"))
        self.assertEqual(rows["Доля 503"], ("0.00%", "50.00%"))
        self.assertEqual(rows["Запросов в секунду"], ("1.00", "3.00"))
        prompt = diagnostics.describe(data)
        self.assertIn("Запросов в секунду 1.00 → 3.00", prompt)
        self.assertNotIn("300 → 180", prompt)
        self.assertEqual(rows["Доля 504"][1], "0.00%")
        self.assertEqual(rows["Занятость пула P95, %"][1], "100.0")
        self.assertGreater(int(rows["Очередь шлюза P95, мс"][1]), 900)
        self.assertIn("(90/180)", rows["Ожидание upstream P95, мс"][1])
        self.assertEqual(rows["Замеры upstream у 5xx"][1], "0 из 90")
        self.assertIn("Для самих 5xx", data["note"])
        self.assertIn("покрытие", data["note"])
        data, rows = metrics("Перегрузка в 14:08?")
        self.assertEqual(data["current"], "14:08")
        self.assertEqual(rows["Доля 504"][1], "50.00%")

    def test_incomplete_metrics(self):
        rows = [
            dict(ts="2026-01-02T13:00:01Z", ms=123, status=200, queue_ms=10),
            dict(
                ts="2026-01-02T13:15:01Z",
                ms=100,
                status=504,
                queue_ms=-1,
                upstream_ms=123,
                gateway_cpu_pct=105,
                workers_busy=9,
                workers_limit=8,
            ),
            dict(
                ts="2026-01-02T13:15:15Z",
                ms=200,
                status=200,
                queue_ms=True,
                gateway_cpu_pct="60",
                workers_busy=0,
                workers_limit=0,
            ),
        ]
        meta = self.load(
            "short.jsonl",
            "\n".join(json.dumps(dict(r, path="/a", ip="1.2.3.4")) for r in rows),
        )
        ref = rag.log_evidence("Почему 504?", meta, 15)[0]
        data = ref["diagnostics"]
        self.assertIn("часть минуты", data["current"])
        self.assertIn("Нет измерений", data["note"])
        self.assertIn("Доля 504 — → 50.00%", ref["text"])
        self.assertNotIn("CPU шлюза P95", ref["text"])
        self.assertNotIn("Очередь шлюза P95", ref["text"])
        self.assertNotIn("Занятость пула P95", ref["text"])
        self.assertNotIn("Ожидание upstream P95", ref["text"])
        self.assertEqual(
            dict(
                diagnostics.telemetry(
                    '{"queue_ms":0,"upstream_ms":0,"gateway_cpu_pct":0,"workers_busy":0,"workers_limit":2}',
                    100,
                )
            ),
            dict(queue_ms=0, upstream_ms=0, gateway_cpu_pct=0, workers=0),
        )
        ref = rag.log_evidence("Почему 504?", meta, 0)[0]
        self.assertIn("Доля 504 — → 50.00%", ref["text"])

    def test_rag_document_boundaries(self):
        src = self.load("ops.md", "abc\n" + "x" * 1500 + "\n\nсрочный регламент\n")
        self.assertEqual(
            rag.lexical(src["id"], rag.keywords("срочный регламент"))[0][0], 4
        )
        self.assertEqual(rag.documents("срочный регламент", [src])[0]["line"], 4)

    def test_atomic_failure(self):
        for content in ("\0", "", "x" * 1048577):
            with self.assertRaises(ValueError):
                self.load("bad.txt", content)
        with self.assertRaises(ValueError):
            self.load("bad.jsonl", "invalid")
        self.assertEqual(list(store.ROOT.iterdir()), [])
        with self.assertRaises(ValueError):
            store.folder("../data")


if __name__ == "__main__":
    unittest.main(verbosity=2)
