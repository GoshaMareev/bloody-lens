"""No external calls or writes to the real database."""

import io
import json
import unittest
from unittest.mock import patch

import bridge
import incidents as ic
import rag


class Incidents(unittest.TestCase):
    def test_stamp(self):
        event = bridge.docker_event(
            "x", "web", "a" * 64, '2026-01-01T00:00:00.123456789Z {"status":503}'
        )
        self.assertEqual(event["event_ms"], 1767225600123)
        self.assertEqual(event["level"], "error")
        self.assertIsNone(
            bridge.docker_event("x", "web", "a" * 64, "Error from daemon")
        )

    def test_group(self):
        def signal(cid, t):
            return dict(
                cid=cid,
                metric="cpu",
                container="shared-name",
                started=t,
                last=t + 5000,
                peak=80,
                threshold=30,
            )

        rows = [signal("a", 15000), signal("b", 0), signal("a", 0), signal("a", 30001)]
        self.assertEqual([len(g["signals"]) for g in ic.group(rows)], [2, 1, 1])

    def test_retrieval(self):
        for key, title in (
            ("504", "Таймауты"),
            ("503", "Очередь шлюза"),
            ("ram", "Память"),
            ("cpu", "Процессор"),
            ("rx", "Сеть"),
            ("tx", "Сеть"),
        ):
            self.assertEqual(ic.retrieve([key])["title"], title)

    def test_numeric_only(self):
        rows = [
            dict(level="error", event_ms=1, raw=raw)
            for raw in [
                '{"status":503,"path":"/secret","ms":150,"queue_ms":true,"upstream_ms":-1}',
                '{"status":200,"ms":"secret"}',
                "secret",
                '{"status":700}',
            ]
        ]
        data = ic.summarize(rows)
        self.assertEqual(data["coverage"], dict(ms=1, queue_ms=0, upstream_ms=0))
        self.assertEqual(data["http"], 2)
        self.assertNotIn("secret", json.dumps(data) + ic.describe_logs(data))
        self.assertEqual(ic.p95(range(1, 101)), 95)
        self.assertIsNone(ic.p95([]))

    def test_permission(self):
        with (
            patch.object(ic, "GRANT", dict(cid="a", since=10, expires=20)),
            patch.object(ic, "now", return_value=18) as now,
        ):
            for cid, start in [("b", 12), ("a", 9), ("a", 19)]:
                self.assertFalse(ic.reserve(dict(cid=cid, started=start), True))
            now.return_value = 20
            self.assertFalse(ic.reserve(dict(cid="a", started=12), True))
            self.assertIsNone(ic.policy())

    def test_freeze(self):
        with patch.object(ic, "now", return_value=70000):
            self.assertTrue(ic.snapshot_due(dict(started=10000, last=70000)))
            self.assertFalse(ic.snapshot_due(dict(started=20000, last=70000)))
            self.assertTrue(ic.snapshot_due(dict(started=20000, last=45000)))

    def test_request(self):
        stream = io.BytesIO(
            b'data: {"choices":[{"delta":{"content":"test"}}],"usage":{"cost":0.0002}}\ndata: [DONE]\n'
        )
        with (
            patch.object(rag, "remote", return_value=stream) as remote,
            patch.object(rag, "_KEY", "mock"),
        ):
            self.assertEqual(
                rag.generate(
                    "prompt",
                    None,
                    system=ic.SYSTEM,
                    max_tokens=ic.MAX_TOKENS,
                    capped=True,
                ),
                ("test", 0.0002),
            )
            body = remote.call_args.args[1]
            self.assertTrue(body["provider"]["zdr"])
            self.assertEqual(body["provider"]["max_price"]["completion"], 1.6)
            self.assertEqual(body["max_tokens"], 300)


unittest.main()
