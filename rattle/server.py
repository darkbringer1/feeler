"""Tiny local HTTP server serving benchmark SPAs and simulated failing API endpoints."""

from __future__ import annotations

import functools
import http.server
import re
import threading
from pathlib import Path

from rattle.gen_app import generate_procedural_app


class _AppHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        m = re.match(r"^/procedural/(\d+)\.html", self.path)
        if m:
            seed = int(m.group(1))
            html, _ = generate_procedural_app(seed)
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if (
            self.path.startswith("/api/export")
            or self.path.startswith("/api/proc_err")
            or self.path.startswith("/api/audit_export")
        ):
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"export worker crashed"}')
            return
        super().do_GET()

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        if length > 0:
            self.rfile.read(length)
        if (
            self.path.startswith("/api/coupon")
            or self.path.startswith("/api/proc_err")
            or self.path.startswith("/api/transfer")
        ):
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"endpoint returned 500"}')
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def do_DELETE(self) -> None:
        if self.path.startswith("/api/contacts"):
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"bulk delete transaction aborted"}')
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def log_message(self, format: str, *args: object) -> None:
        # Silence per-request stdout noise during RL rollouts.
        pass


class LocalAppServer:
    def __init__(self, apps_dir: Path) -> None:
        self.apps_dir = apps_dir.resolve()
        self._server: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def start(self) -> str:
        handler = functools.partial(_AppHandler, directory=str(self.apps_dir))
        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.base_url

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def url_for(self, app_name: str, proc_seed: int | None = None) -> str:
        if app_name == "procedural":
            seed = 0 if proc_seed is None else proc_seed
            return f"{self.base_url}/procedural/{seed}.html"
        filename = app_name if app_name.endswith(".html") else f"{app_name}.html"
        return f"{self.base_url}/{filename}"

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
