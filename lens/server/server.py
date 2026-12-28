import datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
import mimetypes
from pathlib import Path
import random
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.error
import psycopg
import live
import metrics
import incidents
import urllib.parse as url

import store
import rag

PUBLIC = Path("/app/public")
imports = threading.Lock()
queries = threading.BoundedSemaphore(4)


def telemetry_demo():
    """Two synthetic incidents. Keep the original gateway dataset unchanged."""
    name = "gateway-metrics.jsonl"
    if any(s["demo"] and s["name"] == name for s in store.sources()):
        return
    start = int(
        dt.datetime(2026, 12, 10, 14, tzinfo=dt.timezone.utc).timestamp() * 1000
    )
    buffer = io.BytesIO()
    for minute in range(20):
        saturated = minute == 17
        count = 360 if saturated else 120
        for j in range(count):
            checkout = j % 2 == 0
            timeout = minute == 8 and checkout and j % 4 == 0
            rejected = saturated and j % 4 == 1
            queue = (850 + j % 151) if saturated else j % 5
            upstream = 2000 if timeout else 35 + j % 31
            event = dict(
                ts=start + minute * 60000 + j * 59999 // (count - 1),
                method="POST" if checkout else "GET",
                path="/api/v1/checkout" if checkout else "/api/v1/search",
                status=504 if timeout else 503 if rejected else 200,
                ms=queue + (0 if rejected else upstream) + 4,
                ip=f"192.0.2.{1 + j % 200}",
                message="upstream timeout · payments"
                if timeout
                else "service unavailable"
                if rejected
                else "",
                gateway_cpu_pct=96 + j % 4 if saturated else 28 + j % 8,
                workers_busy=32 if saturated else 8 + j % 5,
                workers_limit=32,
                queue_ms=queue,
            )
            if not rejected:
                event["upstream_ms"] = upstream
            buffer.write(json.dumps(event, ensure_ascii=False).encode() + b"\n")
    store.ingest(io.BytesIO(buffer.getvalue()), buffer.tell(), name, "jsonl", True)


def demo():
    telemetry_demo()
    marker = store.ROOT / ".seeded"
    if marker.exists():
        return
    rng = random.Random(57)
    start = int(
        dt.datetime(2026, 12, 10, 12, tzinfo=dt.timezone.utc).timestamp() * 1000
    )
    routes = [
        ("GET", "/api/v1/products"),
        ("GET", "/api/v1/orders"),
        ("GET", "/api/v1/users/me"),
        ("POST", "/api/v1/checkout"),
        ("POST", "/api/v1/auth/login"),
        ("GET", "/api/v1/search"),
        ("GET", "/health"),
        ("PUT", "/api/v1/cart"),
        ("GET", "/api/v1/invoices"),
        ("POST", "/api/v1/payments"),
        ("GET", "/api/v1/settings"),
        ("DELETE", "/api/v1/cart/items"),
    ]
    buffer = io.BytesIO()
    for i in range(120):
        t = i - 60
        noise = rng.uniform(-76, 76)
        volume = int(
            480
            + 68 * math.sin(i * 0.45)
            + 55 * math.sin(i * 0.17)
            + noise
            + 180 * math.exp(-(((t - 14) / 4) ** 2))
            + 410 * math.exp(-(((t - 39) / 3.3) ** 2))
            + 120 * math.exp(-(((t - 53) / 2) ** 2))
        )
        surge = math.exp(-(((t - 39) / 2.1) ** 2))
        for j in range(volume):
            method, path = rng.choices(
                routes, [18, 14, 13, 9, 7, 12, 5, 5, 5, 5, 5, 2]
            )[0]
            status = rng.choices(
                [200, 201, 304, 400, 401, 404, 429, 500, 502, 504],
                [79, 7, 7, 1, 1, 1.4, 0.7, 0.7, 0.7, 0.5],
            )[0]
            if status == 201 and method != "POST":
                status = 200
            if rng.random() < surge * 0.55:
                status = 504
                method, path = "POST", "/api/v1/checkout"
            ms = int(8 + rng.expovariate(1 / (43 + 30 * math.sin(i * 0.42) ** 2)))
            if status >= 500:
                ms += rng.randint(200, 1400)
            if status == 504:
                ms += 1200
            msg = {
                504: "upstream timeout · payments",
                502: "bad gateway · billing",
                500: "internal error",
                401: "token expired",
                429: "rate limit",
                404: "not found",
            }.get(status, "")
            record = dict(
                ts=start + i * 60000 + j * 59999 // max(1, volume - 1),
                method=method,
                path=path,
                status=status,
                ms=ms,
                ip=f"10.0.{rng.randrange(18)}.{rng.randrange(1, 255)}",
                message=msg,
            )
            buffer.write(
                json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode()
                + b"\n"
            )
    existing = {s["name"] for s in store.sources() if s["demo"]}
    if "api-gateway.jsonl" not in existing:
        store.ingest(
            io.BytesIO(buffer.getvalue()),
            buffer.tell(),
            "api-gateway.jsonl",
            "jsonl",
            True,
        )
    documents = {
        "payments.md": """# Платёжный сервис
Обработчик POST /api/v1/checkout обращается к сервису payments.
Код 504 и сообщение upstream timeout означают, что шлюз не дождался ответа.
Сравните P95 до и после всплеска. Проверьте таймауты и доступность payments.
Повторные списания требуют ключа идемпотентности.
""",
        "gateway.md": """# Коды ответов шлюза
401 token expired — требуется обновление токена.
429 rate limit — превышен лимит запросов с одного IP.
502 bad gateway — некорректный ответ вышестоящего сервиса.
Для расследования задержек используйте фильтр запросов от 1000 мс.
""",
    }
    for name, text in documents.items():
        if name not in existing:
            raw = text.encode()
            store.ingest(io.BytesIO(raw), len(raw), name, "text", True)
    marker.touch()


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        self.status_code = int(code)

    def log_message(self, *_):
        pass

    def send(self, data, code=200, typ="application/json; charset=utf-8"):
        body = (
            data
            if isinstance(data, bytes)
            else json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        )
        self.send_response(code)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def stream_chat(self, payload):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()

        def emit(event):
            self.wfile.write(json.dumps(event, ensure_ascii=False).encode() + b"\n")
            self.wfile.flush()

        try:
            emit({"result": rag.answer(payload, emit)})
        except (BrokenPipeError, ConnectionResetError):
            return
        except (rag.Unavailable, ValueError) as e:
            emit({"error": str(e)})
        except (OSError, sqlite3.Error):
            emit({"error": "Источники недоступны. Проверьте контейнеры Bloody RAG."})

    def dispatch(self):
        host = self.headers.get("Host", "")
        if host.split(":")[0] not in ("127.0.0.1", "localhost") or (
            self.headers.get("Origin")
            and self.headers.get("Origin") != "http://" + host
        ):
            return self.send({"error": "Доступ только с этого компьютера"}, 403)
        uri = url.urlsplit(self.path)
        args = dict(url.parse_qsl(uri.query, max_num_fields=32))
        key = args.get("id", "")
        path = uri.path
        if self.command == "POST":
            if self.headers.get("X-Lens") != "local":
                return self.send({"error": "Invalid request"}, 403)
            if path in ("/api/projects", "/api/live/ingest"):
                n = int(self.headers.get("Content-Length", 0))
                if not 0 < n <= 1048576:
                    raise ValueError("Нужен JSON размером до 1 МиБ")
                payload = json.loads(self.rfile.read(n))
                if not isinstance(payload, dict):
                    raise ValueError("Нужен объект JSON")
                return self.send(
                    live.create(payload)
                    if path == "/api/projects"
                    else live.ingest(payload),
                    201,
                )
            if path == "/api/live/snapshot":
                with imports:
                    return self.send(live.snapshot(args), 201)
            if path in (
                "/api/rag",
                "/api/rag/preview",
                "/api/rag/key",
                "/api/incidents/arm",
                "/api/incidents/analyze",
            ):
                n = int(self.headers.get("Content-Length", 0))
                if not 0 < n <= 65536:
                    raise ValueError("Недопустимый размер запроса")
                try:
                    payload = json.loads(self.rfile.read(n))
                    if not isinstance(payload, dict):
                        raise ValueError("Нужен объект JSON")
                    if path == "/api/incidents/analyze":
                        return self.send(incidents.manual(payload))
                    if path == "/api/incidents/arm":
                        with rag.LOCK:
                            return self.send(incidents.arm(payload.get("cid")))
                    if path == "/api/rag/key":
                        with rag.LOCK:
                            incidents.arm("")
                            return self.send(rag.configure(payload))
                    if path == "/api/rag/preview":
                        return self.send(rag.answer(payload, preview=True))
                    if self.headers.get("Accept") == "application/x-ndjson":
                        return self.stream_chat(payload)
                    return self.send(rag.answer(payload))
                except rag.Unavailable as e:
                    return self.send({"error": str(e)}, 503)
            with imports:
                if path == "/api/import":
                    item = store.ingest(
                        self.rfile,
                        int(self.headers.get("Content-Length", 0)),
                        args.get("name") or "file",
                        args.get("kind", "auto"),
                    )
                    return self.send(item, 201)
                if path == "/api/delete":
                    p = store.folder(key)
                    if json.loads((p / "info.json").read_text())["demo"]:
                        raise ValueError("Демоисточник защищён")
                    shutil.rmtree(p)
                    store.overview.cache_clear()
                    return self.send({"ok": True})
            return self.send({"error": "Не найдено"}, 404)
        if path == "/api/incidents":
            return self.send(incidents.status())
        if path == "/api/metrics":
            with queries:
                return self.send(metrics.report(args))
        if path == "/api/projects":
            return self.send(live.projects())
        if path == "/api/live":
            with queries:
                return self.send(live.feed(args))
        if path == "/api/rag/status":
            return self.send(rag.health())
        if path == "/api/health":
            return self.send({"ok": True})
        if path == "/api/sources":
            return self.send(store.sources())
        if path == "/api/report":
            p = store.folder(key) / "report.json"
            return self.send(p.read_bytes())
        if path == "/api/overview":
            return self.send(store.overview(key, int(args.get("minutes", 0))))
        if path == "/api/events":
            return self.send(store.read(key, args))
        if path == "/api/context":
            return self.send(store.context(key, int(args["line"])))
        if path == "/api/search":
            with queries:
                return self.send(store.search(args))
        if path == "/":
            path = "/index.html"
        if path.count("/") == 1 and (PUBLIC / path[1:]).is_file():
            return self.send(
                (PUBLIC / path[1:]).read_bytes(),
                typ=mimetypes.guess_type(path)[0] or "application/octet-stream",
            )
        self.send({"error": "Страница не найдена"}, 404)

    def do_GET(self):
        started = time.monotonic()
        self.status_code = 500
        try:
            self.dispatch()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (psycopg.Error, urllib.error.URLError) as exc:
            print("Storage failure", type(exc).__name__, flush=True)
            self.send(
                {
                    "error": "Хранилище событий недоступно. Проверьте PostgreSQL и ClickHouse."
                },
                503,
            )
        except UnicodeError:
            self.send({"error": "Нужен текстовый файл в кодировке UTF-8"}, 400)
        except subprocess.TimeoutExpired:
            self.send({"error": "Истекло время операции. Уточните запрос."}, 408)
        except (ValueError, KeyError, sqlite3.Error, OverflowError) as e:
            self.send({"error": str(e)}, 400)
        except (OSError, subprocess.SubprocessError):
            self.send(
                {
                    "error": "Не удалось обработать файл. Проверьте размер и доступное место."
                },
                500,
            )

        finally:
            live.record(
                self.command,
                self.path.split("?", 1)[0],
                self.status_code,
                round(1000 * (time.monotonic() - started)),
            )

    do_POST = do_GET


if __name__ == "__main__":
    live.init()
    metrics.init()
    demo()
    incidents.init()
    print("Bloody Lens + Search ready")
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
