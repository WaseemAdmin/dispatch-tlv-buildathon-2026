"""Dispatch HTTP entry point. Each successful mutation commits before its reply."""

import json
import os
import socket
import sqlite3
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import domain
import storage


def error(code, message):
    return {"error": {"code": code, "message": message}}


class Dispatch:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.export_cache = None
        self.installed_snapshot = None
        self.db = sqlite3.connect(directory / "dispatch.db", isolation_level=None,
                                  check_same_thread=False, cached_statements=256)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA foreign_keys=ON")
        domain.initialize(self.db)

    def handle(self, method, path, query, auth, key, body):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        with self.lock:
            db = self.db
            if (method == "POST" and path == "/_test/import"
                    and self.installed_snapshot is not None and body == self.installed_snapshot):
                return 204, None
            initial_changes = db.total_changes
            db.execute("BEGIN")
            try:
                if method == "GET" and path == "/_test/export":
                    if self.export_cache is None:
                        self.export_cache = json.dumps(
                            storage.export_state(db), separators=(",", ":")
                        ).encode("ascii")
                    result = 200, self.export_cache
                elif method == "POST" and path == "/_test/import":
                    storage.import_state(db, body)
                    domain.validate_snapshot(db)
                    result = 204, None
                elif method == "POST" and path == "/_test/reset":
                    domain.reset(db, body)
                    result = 204, None
                else:
                    result = domain.request(db, method, path, query, auth, key, body)
                db.commit()
                if db.total_changes != initial_changes:
                    self.export_cache = None
                    self.installed_snapshot = None
                if method == "POST" and path == "/_test/import":
                    self.installed_snapshot = body
                return result
            except BaseException:
                db.rollback()
                raise


def reject_constant(value):
    raise ValueError("Non-finite JSON number")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def read_body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                return None
            return json.loads(self.rfile.read(length).decode("utf-8"), parse_constant=reject_constant)
        except (ValueError, UnicodeError, RecursionError):
            return None

    def dispatch(self):
        content_type = "application/json"
        try:
            url = urlsplit(self.path)
            body = self.read_body()
            is_console = self.command == "GET" and url.path == "/console"
            if is_console:
                status, result = 200, self.server.console_page
                content_type = "text/html"
            else:
                status, result = self.server.app.handle(
                    self.command, unquote(url.path), parse_qs(url.query, keep_blank_values=True),
                    self.headers.get("Authorization"), self.headers.get("Idempotency-Key"), body,
                )
        except domain.Error as exc:
            status, result = exc.status, error(exc.code, exc.message)
        except storage.InvalidSnapshot:
            status, result = 422, error("validation_failed", "Invalid state transfer document")
        except Exception:
            traceback.print_exc()
            status, result = 500, error("internal_error", "Unable to complete the request")
        if isinstance(result, bytes):
            payload = result
        elif result is None:
            payload = b""
        else:
            payload = json.dumps(result, separators=(",", ":")).encode()
        try:
            self.send_response(status)
            if payload:
                self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if payload:
                self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    do_GET = dispatch
    do_POST = dispatch


class Server(ThreadingHTTPServer):
    request_queue_size = 256
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        import sys
        if not isinstance(sys.exception(), (ConnectionResetError, BrokenPipeError, socket.timeout)):
            super().handle_error(request, client_address)


if __name__ == "__main__":
    app = Dispatch(Path(os.environ.get("DATA_DIR", "/data")))
    with Server(("0.0.0.0", int(os.environ.get("PORT", "8000"))), Handler) as server:
        server.app = app
        server.console_page = Path(__file__).with_name("console.html").read_bytes()
        server.serve_forever()
