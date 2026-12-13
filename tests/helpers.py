"""Shared helpers and offline test harnesses for Shluz unittest suite."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from typing import Any
import urllib.error
import urllib.request

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_DIR = ROOT_DIR / "app"
WARP_DIR = ROOT_DIR / "warp"
SCRIPTS_DIR = WARP_DIR / "scripts"

for p in (str(APP_DIR), str(WARP_DIR), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import paths  # noqa: E402
import run as core  # noqa: E402
import server  # noqa: E402


class IsolatedEnvMixin:
    """Provides a per-test isolated SHLUZ_DATA_DIR and SHLUZ_MOCK_PROBES=1."""

    def setUp(self) -> None:
        super().setUp()
        self._orig_env = os.environ.copy()
        self._tmp_dir_obj = tempfile.TemporaryDirectory(prefix="shluz-test-")
        self.tmp_dir = Path(self._tmp_dir_obj.name)
        self.data_dir = self.tmp_dir / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        os.environ["SHLUZ_DATA_DIR"] = str(self.data_dir)
        os.environ["SHLUZ_MOCK_PROBES"] = "1"
        os.environ.pop("SHLUZ_LOCAL_PROFILES_DB", None)
        core.refresh_paths()

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._orig_env)
        core.refresh_paths()
        self._tmp_dir_obj.cleanup()
        super().tearDown()


class MockSubHTTPServer:
    """Local ThreadingHTTPServer serving customizable subscription routes."""

    def __init__(self, routes: dict[str, tuple[int, dict[str, str], bytes]]) -> None:
        self.routes = routes
        self.requests: list[dict[str, Any]] = []
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def do_GET(self) -> None:
                parent.requests.append({
                    "path": self.path,
                    "user_agent": self.headers.get("User-Agent", ""),
                })
                route = parent.routes.get(self.path)
                if route is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                status, headers, body = route
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


class ServerClient:
    """Test harness wrapping server.start_server with Bearer-authenticated HTTP + SSE helpers."""

    def __init__(self, *, demo: bool = True) -> None:
        self.httpd, self.url, self.token = server.start_server(port=0, demo=demo, native_window=False)

    def request(
        self,
        method: str,
        path: str,
        body: Any | None = None,
        *,
        headers: dict[str, str] | None = None,
        auth: bool = True,
    ) -> tuple[int, dict[str, Any] | str]:
        hdrs: dict[str, str] = {}
        if auth:
            hdrs["Authorization"] = f"Bearer {self.token}"
        data: bytes | None = None
        if body is not None:
            if isinstance(body, (bytes, bytearray)):
                data = bytes(body)
            elif isinstance(body, str):
                data = body.encode("utf-8")
            else:
                data = json.dumps(body).encode("utf-8")
                hdrs["Content-Type"] = "application/json"
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(f"{self.url.rstrip('/')}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                try:
                    return resp.status, json.loads(raw)
                except Exception:
                    return resp.status, raw
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read().decode("utf-8", errors="replace")
                try:
                    return exc.code, json.loads(raw)
                except Exception:
                    return exc.code, raw
            finally:
                exc.close()

    def get(self, path: str, *, auth: bool = True) -> tuple[int, Any]:
        return self.request("GET", path, auth=auth)

    def post(self, path: str, body: Any | None = None, *, auth: bool = True) -> tuple[int, Any]:
        return self.request("POST", path, body if body is not None else {}, auth=auth)

    def patch(self, path: str, body: Any | None = None, *, auth: bool = True) -> tuple[int, Any]:
        return self.request("PATCH", path, body if body is not None else {}, auth=auth)

    def delete(self, path: str, *, auth: bool = True) -> tuple[int, Any]:
        return self.request("DELETE", path, auth=auth)

    def open_sse(self, *, use_query_token: bool = True) -> Any:
        qs = f"?token={self.token}" if use_query_token else ""
        req = urllib.request.Request(f"{self.url.rstrip('/')}/api/events{qs}")
        if not use_query_token:
            req.add_header("Authorization", f"Bearer {self.token}")
        return urllib.request.urlopen(req, timeout=5.0)

    def close(self) -> None:
        self.httpd.controller.shutdown()
        self.httpd.shutdown()
        self.httpd.server_close()
