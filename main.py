"""Запуск: python main.py [--port 8000] [--db data.db] [--reset]"""
import argparse
import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app import db, service
from app.fifo import InsufficientStock

STATIC = Path(__file__).parent / "static"
LOCK = threading.Lock()  # SQLite + одно соединение: сериализуем запросы


def make_handler(conn):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _handle(self, fn):
            try:
                with LOCK:
                    self._send(200, fn())
            except (ValueError, InsufficientStock, sqlite3.IntegrityError) as e:
                self._send(400, {"error": str(e)})
            except Exception as e:  # noqa
                self._send(500, {"error": f"Внутренняя ошибка: {e}"})

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            df, dt = q.get("from") or "0000-01-01", q.get("to") or "9999-12-31"
            if u.path in ("/", "/index.html"):
                return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            routes = {
                "/api/summary": lambda: service.summary(conn, df, dt),
                "/api/sales": lambda: service.sale_rows(conn, df, dt, q.get("product"), q.get("marketplace")),
                "/api/receipts": lambda: service.receipt_rows(conn, df, dt),
                "/api/stock": lambda: service.stock(conn, dt),
                "/api/bounds": lambda: service.top_bounds(conn),
            }
            if u.path in routes:
                return self._handle(routes[u.path])
            self._send(404, {"error": "not found"})

        def _body(self):
            return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")

        def do_POST(self):
            p = urlparse(self.path).path
            try:
                body = self._body()
            except json.JSONDecodeError:
                return self._send(400, {"error": "bad json"})
            actions = {"/api/receipts": service.add_receipt, "/api/sales": service.add_sale}
            if p in actions:
                return self._handle(lambda: (actions[p](conn, body), {"ok": True})[1])
            if p == "/api/reset":
                return self._handle(lambda: (db.seed(conn), {"ok": True})[1])
            self._send(404, {"error": "not found"})

        def do_DELETE(self):
            parts = urlparse(self.path).path.strip("/").split("/")
            if len(parts) == 3 and parts[0] == "api" and parts[2].isdigit():
                return self._handle(lambda: (service.delete(conn, parts[1], int(parts[2])), {"ok": True})[1])
            self._send(404, {"error": "not found"})

    return H


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--db", default=str(Path(__file__).parent / "data.db"))
    ap.add_argument("--reset", action="store_true", help="пересоздать тестовые данные")
    a = ap.parse_args()
    conn = db.connect(a.db)
    if a.reset or not conn.execute("SELECT 1 FROM sales LIMIT 1").fetchone():
        db.seed(conn)
    print(f"Открыть: http://localhost:{a.port}")
    ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(conn)).serve_forever()
