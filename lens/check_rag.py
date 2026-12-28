"""Offline checks. Run in the Lens container with make rag-test. No API key needed."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import rag
import store


class Chat(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store.ROOT = Path(tmp.name)
        self.gateway = self.add(
            "events.jsonl",
            json.dumps(
                dict(
                    ip="192.0.2.15",
                    path="/cart",
                    method="GET",
                    ms=801,
                    status=504,
                    message="upstream timeout",
                )
            ),
        )
        self.doc = self.add(
            "runbook.md", "HTTP 504 указывает на таймаут.\nКонтакт help@example.org\n"
        )
        self.add("demo.md", "504 — демопример", True)
        self.args = dict(question="Почему возникли ошибки 504?", source=self.gateway)
        rag._KEY = ""

    def add(self, name, s, demo=False):
        b = s.encode()
        return store.ingest(io.BytesIO(b), len(b), name, demo=demo)["id"]

    @patch.object(rag, "remote", side_effect=AssertionError("unexpected network"))
    def test_preview_and_consent(self, _):
        preview = rag.answer(self.args, preview=True)
        text = preview["prompt"]
        self.assertIn("upstream timeout", text)
        self.assertNotIn("Пик", text)  # No timestamps in this file.
        self.assertIn("таймаут", text)
        self.assertNotIn("демопример", text)
        self.assertNotIn("192.0.2.15", text)
        self.assertNotIn("help@example.org", text)
        self.assertEqual(
            [r["source"] for r in preview["refs"]], [self.gateway, self.doc]
        )
        with self.assertRaises(ValueError):
            rag.answer(self.args)
        with self.assertRaises(ValueError):
            rag.answer(dict(self.args, approved=text + "!"))
        with self.assertRaises(rag.Unavailable):
            rag.answer(dict(self.args, approved=text))
        missing = rag.answer(
            dict(self.args, question="Какой диаметр Венеры?"), preview=True
        )
        self.assertTrue(missing["insufficient"])

    @patch.object(rag, "remote")
    def test_stream_contract(self, remote):
        events = []
        key = "sk-or-" + "x" * 30
        remote.return_value = io.BytesIO(b'{"data":{}}')
        status = rag.configure({"key": key})
        self.assertTrue(status["ready"])
        self.assertNotIn(key, str(status))
        preview = rag.answer(self.args, preview=True)
        frames = [
            {"choices": [{"delta": {"content": t}}]} for t in ("Таймаут ", "[1] [9]")
        ]
        frames.append({"choices": [], "usage": {"cost": 0.00016}})
        remote.return_value = io.BytesIO(
            (
                ": ping\n\n"
                + "".join("data: " + json.dumps(f) + "\n\n" for f in frames)
                + "data: [DONE]\n\n"
            ).encode()
        )
        result = rag.answer(dict(self.args, approved=preview["prompt"]), events.append)
        body = remote.call_args.args[1]
        self.assertTrue(body["provider"]["zdr"])
        self.assertEqual(body["messages"][-1]["content"], preview["prompt"])
        self.assertNotIn(key, str(body))
        self.assertNotIn("help@example.org", str(body))
        self.assertIn("sources", events[0])
        self.assertEqual(result["cost"], 0.00016)
        self.assertEqual(result["answer"].strip(), "Таймаут [1]")
        self.assertFalse(rag.configure({"key": ""})["ready"])

    @patch.object(rag, "generate")
    def test_partial_evidence(self, generate):
        preview = rag.answer(self.args, preview=True)
        args = dict(self.args, approved=preview["prompt"])
        text = "Шлюз не дождался ответа [1]. Нет данных о CPU."
        generate.return_value = text, 0
        self.assertEqual(rag.answer(args)["answer"], text)
        generate.return_value = "НЕТ ДАННЫХ.", 0
        self.assertTrue(rag.answer(args)["insufficient"])

    def test_upload_and_delete(self):
        saved = self.add("custom.txt", "Архивы хранятся 38 дней.\n")
        preview = rag.answer(
            dict(question="Сколько дней хранятся архивы?", source=saved), preview=True
        )
        self.assertIn("38", preview["prompt"])
        self.assertEqual(len(preview["refs"]), 1)
        self.assertEqual(preview["refs"][0]["source"], saved)
        self.assertNotIn("таймаут", preview["prompt"])
        (store.folder(saved) / "info.json").unlink()
        with self.assertRaises(ValueError):
            rag.answer(
                dict(
                    question="Сколько дней хранятся архивы?",
                    source=saved,
                    approved=preview["prompt"],
                )
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
