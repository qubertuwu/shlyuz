"""Opaque-box E2E test harness helpers (pure Python stdlib).

Provides:
- isolated_env(): full SHLUZ_DATA_DIR / XDG_* / HOME / SHLUZ_MOCK_PROBES=1 isolation
- ServerHandle: ephemeral-port app/server.py lifecycle, token extraction, clean shutdown & restart
- ApiClient & SSEStream: HTTP REST (GET/POST/PATCH/DELETE) & SSE (/api/events) client
- MockSubServer: local ThreadingHTTPServer serving subscription formats & edge-case routes
"""

from __future__ import annotations

import base64
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

E2E_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = E2E_DIR / "fixtures"
SUB_FIXTURES_DIR = FIXTURES_DIR / "subs"
ROOT_DIR = E2E_DIR.parent.parent
SERVER_SCRIPT = ROOT_DIR / "app" / "server.py"

_LISTENING_RE = re.compile(r"http://127\.0\.0\.1:(\d+)/")
_META_TOKEN_RE = re.compile(
    r'<meta\s+name=["\']shluz-token["\']\s+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)

# Forbidden legacy / third-party strings on public surfaces (matching PROJECT.md §3).
FORBIDDEN_PUBLIC_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("throne", re.compile(r"(?<![A-Za-z])throne(?:_vless|_db|-\d+)?(?![A-Za-z])", re.IGNORECASE)),
    ("agvpn", re.compile(r"(?<![A-Za-z])agvpn(?![A-Za-z])", re.IGNORECASE)),
    ("clash_api", re.compile(r"(?<![A-Za-z])clash[\s_-]*(?:api[\s_-]*port|api|verge|port)(?![A-Za-z])", re.IGNORECASE)),
    ("xray", re.compile(r"(?<![A-Za-z])xray(?:vless)?(?![A-Za-z])", re.IGNORECASE)),
    ("shlyuz", re.compile(r"(?<![A-Za-z])shlyuz(?![A-Za-z])", re.IGNORECASE)),
    ("shlyuz_cyr_brand", re.compile(r"ШЛЮЗ|«Шлюз»|(?<![А-Яа-яЁё])Шлюз(?:а|у|ом|е)?(?![А-Яа-яЁё])")),
    ("opencode_warp", re.compile(r"(?<![A-Za-z])opencode[-_ ]warp(?![A-Za-z])", re.IGNORECASE)),
]


def isolated_env(data_dir: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Create an isolated environment dict backed strictly by data_dir."""
    data_dir = Path(data_dir).resolve()
    home_dir = data_dir / "home"
    xdg_data = data_dir / "xdg_data"
    xdg_config = data_dir / "xdg_config"
    xdg_state = data_dir / "xdg_state"
    xdg_cache = data_dir / "xdg_cache"
    xdg_runtime = data_dir / "xdg_runtime"
    shluz_data = data_dir / "shluz_data"

    for d in (home_dir, xdg_data, xdg_config, xdg_state, xdg_cache, xdg_runtime, shluz_data):
        d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(xdg_runtime, 0o700)
    except OSError:
        pass

    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home_dir),
            "SHLUZ_DATA_DIR": str(shluz_data),
            "XDG_DATA_HOME": str(xdg_data),
            "XDG_CONFIG_HOME": str(xdg_config),
            "XDG_STATE_HOME": str(xdg_state),
            "XDG_CACHE_HOME": str(xdg_cache),
            "XDG_RUNTIME_DIR": str(xdg_runtime),
            "SHLUZ_MOCK_PROBES": "1",
            "PYTHONUNBUFFERED": "1",
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }
    )
    if extra:
        env.update(extra)
    return env


@dataclass(frozen=True)
class ApiResponse:
    status: int
    headers: dict[str, str]
    text: str
    data: Any


class ApiClient:
    """Stdlib HTTP client for Shluz REST endpoints (never raises on 4xx/5xx)."""

    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        raw_body: bytes | None = None,
        headers: dict[str, str] | None = None,
        token: str | None = "__default__",
        query_token: bool = False,
        timeout: float = 10.0,
    ) -> ApiResponse:
        if not path.startswith("/"):
            path = "/" + path
        use_token = self.token if token == "__default__" else token
        url = f"{self.base_url}{path}"
        if query_token and use_token is not None:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}token={urllib.parse.quote(use_token)}"

        req_headers: dict[str, str] = {}
        if use_token is not None and not query_token:
            req_headers["Authorization"] = f"Bearer {use_token}"
        body_bytes: bytes | None = None
        if raw_body is not None:
            body_bytes = raw_body
            req_headers.setdefault("Content-Type", "application/json")
        elif json_body is not None:
            body_bytes = json.dumps(json_body).encode("utf-8")
            req_headers["Content-Type"] = "application/json"
        if headers:
            req_headers.update(headers)

        req = urllib.request.Request(url, data=body_bytes, headers=req_headers, method=method.upper())
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                raw = resp.read()
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                status = resp.status
        except urllib.error.HTTPError as err:
            try:
                raw = err.read() if err.fp is not None else b""
                resp_headers = {k.lower(): v for k, v in (err.headers.items() if err.headers else [])}
                status = err.code
            finally:
                err.close()

        text = raw.decode("utf-8", errors="replace")
        parsed: Any = None
        try:
            parsed = json.loads(text)
        except Exception:
            parsed = None
        return ApiResponse(status=status, headers=resp_headers, text=text, data=parsed)

    def get(self, path: str, **kwargs: Any) -> ApiResponse:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, json_body: Any = None, **kwargs: Any) -> ApiResponse:
        return self.request("POST", path, json_body=json_body, **kwargs)

    def patch(self, path: str, json_body: Any = None, **kwargs: Any) -> ApiResponse:
        return self.request("PATCH", path, json_body=json_body, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> ApiResponse:
        return self.request("DELETE", path, **kwargs)

    def get_raw(self, path: str, timeout: float = 10.0) -> ApiResponse:
        return self.request("GET", path, token=None, timeout=timeout)

    def wait_until_idle(self, timeout: float = 10.0, poll_interval: float = 0.05) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last_data: dict[str, Any] = {}
        while time.monotonic() < deadline:
            resp = self.get("/api/state", timeout=min(5.0, timeout))
            if resp.status == 200 and isinstance(resp.data, dict):
                last_data = resp.data
                if not last_data.get("busy", False):
                    return last_data
            time.sleep(poll_interval)
        raise TimeoutError(f"Server remained busy after {timeout}s: last state={last_data!r}")


@dataclass(frozen=True)
class SSEEvent:
    event: str
    data: Any
    raw_data: str
    is_comment: bool = False


class SSEStream:
    """Streaming SSE reader for /api/events?token=..."""

    def __init__(self, base_url: str, token: str | None) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._queue: queue.Queue[SSEEvent] = queue.Queue()
        self._stop_event = threading.Event()
        self._connected_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._resp: Any = None
        self.http_status: int | None = None
        self.connect_error: str | None = None
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def connect(self, timeout: float = 5.0) -> "SSEStream":
        if self._thread is not None:
            return self
        url = f"{self.base_url}/api/events"
        if self.token is not None:
            url += f"?token={urllib.parse.quote(self.token)}"

        def _reader() -> None:
            req = urllib.request.Request(url, headers={"Accept": "text/event-stream"})
            try:
                resp = self._opener.open(req, timeout=timeout)
                self._resp = resp
                self.http_status = resp.status
                self._connected_event.set()
                event_name = "message"
                data_lines: list[str] = []
                while not self._stop_event.is_set():
                    raw_line = resp.readline()
                    if not raw_line:
                        break
                    line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                    if line == "":
                        if data_lines:
                            raw_data = "\n".join(data_lines)
                            try:
                                parsed = json.loads(raw_data)
                            except Exception:
                                parsed = raw_data
                            self._queue.put(SSEEvent(event=event_name, data=parsed, raw_data=raw_data))
                        event_name = "message"
                        data_lines = []
                    elif line.startswith(":"):
                        self._queue.put(SSEEvent(event="comment", data=None, raw_data=line[1:].strip(), is_comment=True))
                    elif line.startswith("event:"):
                        event_name = line[6:].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[5:].lstrip())
            except urllib.error.HTTPError as err:
                self.http_status = err.code
                self.connect_error = f"HTTP {err.code}"
                err.close()
                self._connected_event.set()
            except Exception as exc:
                if not self._stop_event.is_set():
                    self.connect_error = repr(exc)
                self._connected_event.set()

        self._thread = threading.Thread(target=_reader, daemon=True)
        self._thread.start()
        if not self._connected_event.wait(timeout=timeout):
            raise TimeoutError(f"SSE connection timed out after {timeout}s")
        return self

    def next_event(self, event_name: str | None = None, timeout: float = 5.0, include_comments: bool = False) -> SSEEvent:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for SSE event {event_name!r}")
            try:
                ev = self._queue.get(timeout=min(remaining, 0.25))
            except queue.Empty:
                if self.connect_error and self.http_status != 200:
                    raise RuntimeError(f"SSE error ({self.http_status}): {self.connect_error}")
                continue
            if ev.is_comment and not include_comments:
                continue
            if event_name is None or ev.event == event_name:
                return ev

    def collect(self, duration: float = 0.5, include_comments: bool = False) -> list[SSEEvent]:
        deadline = time.monotonic() + duration
        out: list[SSEEvent] = []
        while time.monotonic() < deadline:
            try:
                ev = self._queue.get(timeout=0.05)
                if ev.is_comment and not include_comments:
                    continue
                out.append(ev)
            except queue.Empty:
                continue
        return out

    def close(self) -> None:
        self._stop_event.set()
        if self._resp is not None:
            try:
                self._resp.close()
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None

    def __enter__(self) -> "SSEStream":
        return self.connect()

    def __exit__(self, *_: Any) -> None:
        self.close()


class ServerHandle:
    """Manages an isolated app/server.py subprocess bound to 127.0.0.1:0."""

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        demo: bool = False,
        port: int = 0,
        env_overrides: dict[str, str] | None = None,
        startup_timeout: float = 10.0,
    ) -> None:
        self._owns_data_dir = data_dir is None
        self.data_dir = Path(data_dir).resolve() if data_dir is not None else Path(tempfile.mkdtemp(prefix="shluz-e2e-"))
        self.demo = demo
        self.requested_port = port
        self.env_overrides = dict(env_overrides or {})
        self.startup_timeout = startup_timeout

        self.proc: subprocess.Popen[str] | None = None
        self.base_url: str = ""
        self.port: int = 0
        self.token: str = ""
        self.client: ApiClient | None = None
        self.stdout_lines: deque[str] = deque(maxlen=500)
        self.stderr_lines: deque[str] = deque(maxlen=500)
        self.returncode: int | None = None
        self._threads: list[threading.Thread] = []
        self._listening_event = threading.Event()
        self._streams: list[SSEStream] = []

    @property
    def shluz_data_dir(self) -> Path:
        return self.data_dir / "shluz_data"

    @property
    def stderr_text(self) -> str:
        return "".join(self.stderr_lines)

    @property
    def stdout_text(self) -> str:
        return "".join(self.stdout_lines)

    def start(self) -> "ServerHandle":
        if self.proc is not None and self.proc.poll() is None:
            return self

        self.stdout_lines.clear()
        self.stderr_lines.clear()
        self._listening_event.clear()
        self.returncode = None

        env = isolated_env(self.data_dir, self.env_overrides)
        cmd = [sys.executable, str(SERVER_SCRIPT), "--port", str(self.requested_port)]
        if self.demo:
            cmd.append("--demo")

        self.proc = subprocess.Popen(
            cmd,
            cwd=str(ROOT_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        def _pump(stream: Any, target: deque[str], check_listen: bool) -> None:
            try:
                for line in iter(stream.readline, ""):
                    target.append(line)
                    if check_listen and not self._listening_event.is_set():
                        m = _LISTENING_RE.search(line)
                        if m:
                            self.port = int(m.group(1))
                            self.base_url = f"http://127.0.0.1:{self.port}"
                            self._listening_event.set()
            finally:
                try:
                    stream.close()
                except Exception:
                    pass

        t_out = threading.Thread(target=_pump, args=(self.proc.stdout, self.stdout_lines, True), daemon=True)
        t_err = threading.Thread(target=_pump, args=(self.proc.stderr, self.stderr_lines, False), daemon=True)
        t_out.start()
        t_err.start()
        self._threads = [t_out, t_err]

        deadline = time.monotonic() + self.startup_timeout
        while not self._listening_event.is_set():
            if self.proc.poll() is not None:
                for t in self._threads:
                    t.join(timeout=1.0)
                raise RuntimeError(
                    f"Server exited early with rc={self.proc.returncode}\n"
                    f"STDOUT:\n{self.stdout_text}\nSTDERR:\n{self.stderr_text}"
                )
            if time.monotonic() >= deadline:
                self.stop(cleanup=False)
                raise TimeoutError(
                    f"Server did not listen within {self.startup_timeout}s\n"
                    f"STDOUT:\n{self.stdout_text}\nSTDERR:\n{self.stderr_text}"
                )
            time.sleep(0.02)

        # Extract <meta name="shluz-token" content="..."> from GET /
        raw_client = ApiClient(self.base_url, "")
        token = ""
        token_deadline = time.monotonic() + 3.0
        last_resp: ApiResponse | None = None
        while time.monotonic() < token_deadline:
            try:
                last_resp = raw_client.get_raw("/", timeout=2.0)
                if last_resp.status == 200:
                    m = _META_TOKEN_RE.search(last_resp.text)
                    if m:
                        token = m.group(1)
                        break
            except Exception:
                pass
            time.sleep(0.05)

        if not token:
            self.stop(cleanup=False)
            raise RuntimeError(
                f"Failed to extract <meta name='shluz-token'> from {self.base_url}/: "
                f"last_resp={last_resp}"
            )

        self.token = token
        self.client = ApiClient(self.base_url, self.token)
        return self

    def sse(self, token: str | None = "__default__") -> SSEStream:
        use_token = self.token if token == "__default__" else token
        stream = SSEStream(self.base_url, use_token)
        self._streams.append(stream)
        return stream

    def stop(self, *, cleanup: bool = True) -> None:
        for s in self._streams:
            s.close()
        self._streams.clear()

        if self.proc is not None:
            if self.proc.poll() is None:
                for sig, wait_s in ((signal.SIGINT, 3.0), (signal.SIGTERM, 2.0), (signal.SIGKILL, 1.0)):
                    if self.proc.poll() is not None:
                        break
                    try:
                        self.proc.send_signal(sig)
                    except ProcessLookupError:
                        break
                    try:
                        self.proc.wait(timeout=wait_s)
                    except subprocess.TimeoutExpired:
                        continue
            self.returncode = self.proc.returncode
            for t in self._threads:
                t.join(timeout=1.0)
            self._threads = []
            self.proc = None

        if cleanup and self._owns_data_dir and self.data_dir.exists():
            shutil.rmtree(self.data_dir, ignore_errors=True)

    def restart(self) -> "ServerHandle":
        self.stop(cleanup=False)
        return self.start()

    def assert_clean_stderr(self) -> None:
        err = self.stderr_text
        if "Traceback (most recent call last):" in err or "Unhandled exception" in err:
            raise AssertionError(f"Unhandled exception detected in server stderr:\n{err}")

    def __enter__(self) -> "ServerHandle":
        return self.start()

    def __exit__(self, *_: Any) -> None:
        self.stop(cleanup=True)


class MockSubServer:
    """Local ThreadingHTTPServer serving deterministic subscription payloads & edge cases."""

    def __init__(self) -> None:
        self.mutable_version: int = 1
        self._routes: dict[str, tuple[int, bytes, dict[str, str], float]] = {}
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0
        self.base_url: str = ""

    def set_route(
        self,
        path: str,
        *,
        status: int = 200,
        body: bytes | str = b"",
        headers: dict[str, str] | None = None,
        delay: float = 0.0,
    ) -> None:
        if not path.startswith("/"):
            path = "/" + path
        raw = body.encode("utf-8") if isinstance(body, str) else body
        with self._lock:
            self._routes[path] = (status, raw, dict(headers or {}), delay)

    def _mutable_payload(self) -> bytes:
        v = self.mutable_version
        lines = [
            "vless://11111111-1111-4111-8111-111111111111@de-mut.example.invalid:443?security=tls#DE%20Mutable%20Alpha",
        ]
        if v == 1:
            lines.append(
                "trojan://pass1@nl-mut.example.invalid:443?security=tls#NL%20Mutable%20Beta"
            )
        elif v == 2:
            lines.append(
                "ss://YWVzLTI1Ni1nY206cGFzczI=@fi-mut.example.invalid:8388#FI%20Mutable%20Gamma"
            )
        else:
            lines.append(
                "trojan://pass1@nl-mut.example.invalid:443?security=tls#NL%20Mutable%20Beta"
            )
            lines.append(
                "ss://YWVzLTI1Ni1nY206cGFzczI=@fi-mut.example.invalid:8388#FI%20Mutable%20Gamma"
            )
            lines.append(
                "hy2://hy2mut@us-mut.example.invalid:443?insecure=1#US%20Mutable%20Delta"
            )
        return ("\n".join(lines) + "\n").encode("utf-8")

    def _resolve_response(self, raw_path: str) -> tuple[int, bytes, dict[str, str], float]:
        parsed = urllib.parse.urlsplit(raw_path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        with self._lock:
            custom = self._routes.get(path)
        if custom is not None:
            return custom

        default_userinfo = "upload=1073741824; download=5368709120; total=107374182400; expire=1893456000"
        if path == "/sub/base64":
            body = (SUB_FIXTURES_DIR / "sub_base64.txt").read_bytes()
            return (
                200,
                body,
                {
                    "Content-Type": "text/plain; charset=utf-8",
                    "subscription-userinfo": default_userinfo,
                    "profile-title": "base64:" + base64.b64encode("Shluz Base64 Sub".encode("utf-8")).decode("ascii"),
                },
                0.0,
            )
        if path == "/sub/uri-list":
            body = (SUB_FIXTURES_DIR / "sub_uri_list.txt").read_bytes()
            return (
                200,
                body,
                {
                    "Content-Type": "text/plain; charset=utf-8",
                    "subscription-userinfo": default_userinfo,
                    "profile-title": "Shluz URI List",
                },
                0.0,
            )
        if path == "/sub/json":
            body = (SUB_FIXTURES_DIR / "sub_json.json").read_bytes()
            return (
                200,
                body,
                {"Content-Type": "application/json; charset=utf-8", "profile-title": "Shluz JSON Sub"},
                0.0,
            )
        if path == "/sub/clash-yaml":
            body = (SUB_FIXTURES_DIR / "sub_clash.yaml").read_bytes()
            return (
                200,
                body,
                {
                    "Content-Type": "text/yaml; charset=utf-8",
                    "subscription-userinfo": default_userinfo,
                    "profile-title": "Shluz YAML Sub",
                },
                0.0,
            )
        if path == "/sub/mutable":
            return (
                200,
                self._mutable_payload(),
                {
                    "Content-Type": "text/plain; charset=utf-8",
                    "subscription-userinfo": f"upload={self.mutable_version * 1000}; download=2000; total=100000; expire=1893456000",
                    "profile-title": f"Mutable v{self.mutable_version}",
                },
                0.0,
            )
        if path == "/sub/empty":
            body = (SUB_FIXTURES_DIR / "sub_empty.txt").read_bytes()
            return 200, body, {"Content-Type": "text/plain; charset=utf-8"}, 0.0
        if path == "/sub/malformed":
            body = (SUB_FIXTURES_DIR / "sub_malformed.txt").read_bytes()
            return 200, body, {"Content-Type": "text/html; charset=utf-8"}, 0.0
        if path == "/sub/oversized":
            line = b"vless://11111111-1111-4111-8111-111111111111@oversized.example.invalid:443#BigNode\n"
            repeat = (6 * 1024 * 1024) // len(line) + 100
            return 200, line * repeat, {"Content-Type": "text/plain; charset=utf-8"}, 0.0
        if path == "/sub/500":
            return 500, b"Internal Server Error", {"Content-Type": "text/plain"}, 0.0
        if path == "/sub/404":
            return 404, b"Not Found", {"Content-Type": "text/plain"}, 0.0
        if path == "/sub/slow":
            delay = float(qs.get("delay", ["5.0"])[0])
            return 200, (SUB_FIXTURES_DIR / "sub_uri_list.txt").read_bytes(), {"Content-Type": "text/plain"}, delay
        return 404, b"Unknown mock route", {"Content-Type": "text/plain"}, 0.0

    def url(self, path: str) -> str:
        if not path.startswith("/"):
            path = "/" + path
        return f"{self.base_url}{path}"

    def start(self) -> "MockSubServer":
        if self._httpd is not None:
            return self
        self._stop_event.clear()
        owner = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_GET(self) -> None:
                hdrs = {k.lower(): v for k, v in self.headers.items()}
                with owner._lock:
                    owner.requests.append(("GET", self.path, hdrs))
                status, body, resp_headers, delay = owner._resolve_response(self.path)
                if delay > 0:
                    deadline = time.monotonic() + delay
                    while time.monotonic() < deadline:
                        if owner._stop_event.is_set():
                            return
                        time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
                try:
                    self.send_response(status)
                    for k, v in resp_headers.items():
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        class _Server(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._httpd = _Server(("127.0.0.1", 0), _Handler)
        self.port = self._httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop_event.set()
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> "MockSubServer":
        return self.start()

    def __exit__(self, *_: Any) -> None:
        self.stop()


def find_forbidden_public_tokens(text: str, *, include_bare_clash: bool = True) -> list[str]:
    """Return list of forbidden public brand/client tokens matched in text."""
    hits: list[str] = []
    for name, pat in FORBIDDEN_PUBLIC_PATTERNS:
        if pat.search(text):
            hits.append(name)
    if include_bare_clash and re.search(r"(?<![A-Za-z])clash(?![A-Za-z])", text, re.IGNORECASE):
        if "clash" not in hits:
            hits.append("clash")
    return hits
