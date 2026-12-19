#!/usr/bin/env python3
"""Shluz — Local HTTP + SSE bridge, live traffic telemetry & desktop settings controller.

Binds strictly to 127.0.0.1 on an ephemeral port with a per-session bearer token,
serves the built React UI from app/ui/dist/, streams live sing-box Core API traffic
and latency telemetry, and bridges REST + SSE commands to Rotator / ProcessManager.
"""

from __future__ import annotations

import argparse
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import mimetypes
import os
from pathlib import Path
import queue
import random
import re
import shlex
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from typing import Any, Callable
import urllib.parse
import urllib.request

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
WARP_DIR = ROOT_DIR / "warp"
UI_DIST_DIR = APP_DIR / "ui" / "dist"

if str(WARP_DIR) not in sys.path:
    sys.path.insert(0, str(WARP_DIR))
if str(WARP_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(WARP_DIR / "scripts"))

import health_check  # noqa: E402
import paths  # noqa: E402
import profile_store  # noqa: E402
import run as core  # noqa: E402
import subscriptions  # noqa: E402

_EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE00-\U0000FE0F"
    "\U0000200D"
    "\U000020E3"
    "]+",
    flags=re.UNICODE,
)
_STEP_RE = re.compile(r"\[(?:warp|vless|probe)\s+(\d+)/(\d+)\]")
_ISO_CC_RE = re.compile(r"\b([A-Z]{2})\b")

DEFAULT_SETTINGS: dict[str, Any] = {
    "max_tries": 15,
    "auto_launch_app": False,
    "minimize_to_tray": True,
    "notifications": True,
    "autostart": False,
    "auto_connect": False,
    "auto_reset_quota": True,
    "last_node_tag": "",
    "last_mode": "auto",
    "excluded_countries": ["RU", "BY", "CN", "IR", "SY"],
    "favorite_tags": [],
    "max_nodes": 2500,
    "auto_refresh_hops": True,
    "hop_refresh_minutes": 180,
    "quota_recheck_minutes": 0,
}

MAX_BODY_DEFAULT = 65536
MAX_BODY_IMPORT = 5 * 1024 * 1024


class _HttpError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _current_paths() -> dict[str, Path]:
    return paths.build_paths()


def _log_streams() -> dict[str, Path]:
    logs = _current_paths()["LOGS_DIR"]
    return {
        "rotator": logs / "rotator.log",
        "sing-box": logs / "sing-box.log",
        "usque": logs / "usque.log",
        "warp-relay": logs / "warp-relay.log",
    }


def _autostart_file() -> Path:
    _, real_home, _, _ = paths.resolve_real_user()
    return real_home / ".config" / "autostart" / "shluz.desktop"


def sanitize_node_name(raw: str) -> str:
    cleaned = _EMOJI_RE.sub("", raw or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -|•·")
    return cleaned or "Unnamed node"


def _normalize_countries(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return list(DEFAULT_SETTINGS["excluded_countries"])
    out: list[str] = []
    seen: set[str] = set()
    for c in raw:
        code = str(c).strip().upper()[:2]
        if len(code) == 2 and code.isalpha() and code not in seen:
            seen.add(code)
            out.append(code)
    return out


def _normalize_settings(data: dict[str, Any]) -> dict[str, Any]:
    cfg = dict(DEFAULT_SETTINGS)
    for key in ("auto_launch_app", "minimize_to_tray", "notifications", "autostart", "auto_connect", "auto_reset_quota"):
        if isinstance(data.get(key), bool):
            cfg[key] = data[key]
    mt = data.get("max_tries")
    if isinstance(mt, int) and not isinstance(mt, bool) and 1 <= mt <= 50:
        cfg["max_tries"] = mt
    if isinstance(data.get("last_node_tag"), str):
        cfg["last_node_tag"] = data["last_node_tag"].strip()
    if data.get("last_mode") in ("auto", "warp", "vless"):
        cfg["last_mode"] = data["last_mode"]
    if "excluded_countries" in data:
        cfg["excluded_countries"] = _normalize_countries(data["excluded_countries"])
    if isinstance(data.get("favorite_tags"), list):
        cfg["favorite_tags"] = [str(t).strip() for t in data["favorite_tags"] if str(t).strip()]
    if isinstance(data.get("auto_refresh_hops"), bool):
        cfg["auto_refresh_hops"] = data["auto_refresh_hops"]
    for key, lo, hi in (("max_nodes", 100, 20000), ("hop_refresh_minutes", 10, 1440), ("quota_recheck_minutes", 0, 1440)):
        val = data.get(key)
        if isinstance(val, int) and not isinstance(val, bool) and lo <= val <= hi:
            cfg[key] = val
    return cfg


def _sync_autostart(enabled: bool) -> bool:
    if core.IS_WINDOWS:
        return enabled
    autostart_file = _autostart_file()
    _, real_home, _, _ = paths.resolve_real_user()
    try:
        if enabled:
            paths.ensure_dir(autostart_file.parent)
            exec_bin = real_home / ".local" / "bin" / "shluz"
            exec_cmd = str(exec_bin) if exec_bin.exists() else str(ROOT_DIR / "shluz.sh")
            icon_png = APP_DIR / "icon.png"
            icon_path = str(icon_png if icon_png.is_file() else APP_DIR / "icon.svg")
            content = (
                "[Desktop Entry]\n"
                "Name=Shluz\n"
                "GenericName=OpenCode Tunnel Controller\n"
                "Comment=WARP & VLESS tunnel controller for OpenCode\n"
                f"Exec={exec_cmd} --minimized\n"
                f"Icon={icon_path}\n"
                "Terminal=false\n"
                "Type=Application\n"
                "X-GNOME-Autostart-enabled=true\n"
            )
            paths.atomic_write_text(autostart_file, content)
            return True
        if autostart_file.exists():
            autostart_file.unlink()
        return False
    except OSError:
        return enabled


def _load_settings() -> dict[str, Any]:
    settings_file = _current_paths()["SETTINGS_FILE"]
    if not settings_file.is_file():
        migrated = paths.migrate_legacy_settings(settings_file, DEFAULT_SETTINGS)
        if migrated is not None:
            cfg = _normalize_settings(migrated)
            if not core.IS_WINDOWS:
                cfg["autostart"] = _autostart_file().is_file()
            return cfg

    cfg = dict(DEFAULT_SETTINGS)
    if settings_file.is_file():
        try:
            data = json.loads(settings_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg = _normalize_settings(data)
        except Exception:
            pass
    if not core.IS_WINDOWS:
        cfg["autostart"] = _autostart_file().is_file()
    return cfg


def _save_settings(cfg: dict[str, Any]) -> None:
    settings_file = _current_paths()["SETTINGS_FILE"]
    try:
        paths.atomic_write_json(settings_file, cfg)
    except OSError as exc:
        core.log(f"[warn] Could not save settings to {settings_file}: {exc}", "yellow")


def _tail_lines(path: Path, max_lines: int = 200, max_bytes: int = 262144) -> list[str]:
    size = path.stat().st_size
    if size <= 0:
        return []
    offset = max(0, size - max_bytes)
    with path.open("rb") as fh:
        fh.seek(offset)
        raw = fh.read()
    if offset > 0:
        nl = raw.find(b"\n")
        if nl >= 0:
            raw = raw[nl + 1 :]
    text = raw.decode("utf-8", errors="replace")
    return text.splitlines()[-max_lines:]


def _parse_log_line(raw: str) -> dict[str, str]:
    m = re.match(r"^\[(\d{2}:\d{2}:\d{2})\]\s*(.*)$", raw.strip())
    ts = m.group(1) if m else time.strftime("%H:%M:%S")
    body = m.group(2) if m else raw.strip()
    tag = "[log]"
    text = body
    tm = re.match(r"^(\[[^\]]+\])\s*(.*)$", body)
    if tm:
        tag = tm.group(1)
        text = tm.group(2)
    low = body.lower()
    tone = "muted"
    if "check ok" in low or "-> ok" in low or "200 ok" in low:
        tone = "ok"
    elif "error" in low or "failed" in low or "limit" in low or "timed out" in low:
        tone = "err"
    elif "switching" in low or "trying" in low or "warn" in low or "sweeping" in low:
        tone = "accent"
    return {"ts": ts, "tag": tag, "text": sanitize_node_name(text), "tone": tone}


def _node_to_api_dict(entry: dict[str, Any], favorite_tags: set[str]) -> dict[str, Any]:
    out = entry.get("outbound") if isinstance(entry.get("outbound"), dict) else {}
    tag = str(entry.get("tag") or out.get("tag") or "")
    health_raw = entry.get("health") if isinstance(entry.get("health"), dict) else {}
    lat_raw = entry.get("latency", -1)
    try:
        lat = int(lat_raw)
    except (TypeError, ValueError):
        lat = -1

    h_status = str(health_raw.get("status") or "")
    if h_status not in ("ok", "timeout", "error", "untested", "checking"):
        h_status = "ok" if lat > 0 else "untested"
    h_lat = health_raw.get("latency_ms")
    if h_status == "ok" and (not isinstance(h_lat, int) or h_lat <= 0):
        h_lat = lat if lat > 0 else None
    elif h_status != "ok":
        h_lat = None

    is_live = h_status == "ok" and isinstance(h_lat, int) and h_lat > 0
    if is_live and lat <= 0 and h_lat is not None:
        lat = h_lat
    if not is_live and h_status in ("timeout", "error", "untested", "checking"):
        lat = -1

    server = str(entry.get("server") or out.get("server") or "")
    port_raw = entry.get("port") or out.get("server_port") or 0
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        port = 0

    cc = str(entry.get("country") or "").strip().upper()
    if not cc or cc == "--":
        m = _ISO_CC_RE.search(sanitize_node_name(str(entry.get("name") or "")))
        cc = m.group(1) if m else "--"

    return {
        "tag": tag,
        "name": sanitize_node_name(str(entry.get("name") or tag)),
        "country": cc,
        "proto": str(entry.get("proto") or profile_store.format_proto(out) if out else entry.get("type") or "vless"),
        "server": server,
        "port": port,
        "sub_id": str(entry.get("sub_id") or ""),
        "sub_name": str(entry.get("sub_name") or ""),
        "source_type": str(entry.get("source_type") or "local_db"),
        "favorite": bool(entry.get("favorite") or (tag in favorite_tags)),
        "latency": lat,
        "live": is_live,
        "health": {
            "status": h_status,
            "latency_ms": h_lat,
            "checked_at": health_raw.get("checked_at"),
            "error": str(health_raw.get("error") or ""),
        },
    }


def _seed_demo_data() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    demo_subs = [
        {
            "id": "sub_demo_primary",
            "name": "Primary Edge Pool",
            "url": "https://sub.example.invalid/primary",
            "enabled": True,
            "auto_update_hours": 12,
            "last_updated": "2026-12-13T09:00:00Z",
            "last_error": "",
            "node_count": 4,
            "live_count": 3,
            "traffic": {
                "upload": 2_147_483_648,
                "download": 12_884_901_888,
                "total": 107_374_182_400,
                "expire": 1829865600,
            },
        },
        {
            "id": "sub_demo_backup",
            "name": "Backup Transit",
            "url": "https://sub.example.invalid/backup",
            "enabled": True,
            "auto_update_hours": 24,
            "last_updated": "2026-12-13T08:30:00Z",
            "last_error": "",
            "node_count": 2,
            "live_count": 1,
            "traffic": None,
        },
    ]
    demo_nodes = [
        {
            "tag": "node-5900",
            "name": "Netherlands · AMS Edge",
            "country": "NL",
            "type": "vless",
            "proto": "vless / reality",
            "server": "91.215.43.114",
            "port": 443,
            "sub_id": "sub_demo_primary",
            "sub_name": "Primary Edge Pool",
            "source_type": "subscription",
            "favorite": True,
            "latency": 87,
            "live": True,
            "health": {"status": "ok", "latency_ms": 87, "checked_at": "2026-12-13T09:05:00Z", "error": ""},
            "outbound": {"type": "vless", "tag": "node-5900", "server": "91.215.43.114", "server_port": 443, "uuid": "11111111-1111-1111-1111-111111111111"},
        },
        {
            "tag": "node-6720",
            "name": "US East · Reality Edge",
            "country": "US",
            "type": "vless",
            "proto": "vless / reality",
            "server": "38.17.65.235",
            "port": 443,
            "sub_id": "sub_demo_primary",
            "sub_name": "Primary Edge Pool",
            "source_type": "subscription",
            "favorite": True,
            "latency": 114,
            "live": True,
            "health": {"status": "ok", "latency_ms": 114, "checked_at": "2026-12-13T09:05:00Z", "error": ""},
            "outbound": {"type": "vless", "tag": "node-6720", "server": "38.17.65.235", "server_port": 443, "uuid": "22222222-2222-2222-2222-222222222222"},
        },
        {
            "tag": "node-439",
            "name": "Japan · NRT Transit",
            "country": "JP",
            "type": "vless",
            "proto": "vless / tls",
            "server": "158.101.158.101",
            "port": 443,
            "sub_id": "sub_demo_primary",
            "sub_name": "Primary Edge Pool",
            "source_type": "subscription",
            "favorite": False,
            "latency": 126,
            "live": True,
            "health": {"status": "ok", "latency_ms": 126, "checked_at": "2026-12-13T09:05:00Z", "error": ""},
            "outbound": {"type": "vless", "tag": "node-439", "server": "158.101.158.101", "server_port": 443, "uuid": "33333333-3333-3333-3333-333333333333"},
        },
        {
            "tag": "node-5899",
            "name": "Netherlands · Standby",
            "country": "NL",
            "type": "vless",
            "proto": "vless / ws",
            "server": "91.215.43.115",
            "port": 443,
            "sub_id": "sub_demo_primary",
            "sub_name": "Primary Edge Pool",
            "source_type": "subscription",
            "favorite": False,
            "latency": -1,
            "live": False,
            "health": {"status": "timeout", "latency_ms": None, "checked_at": "2026-12-13T09:05:00Z", "error": "Probe timed out"},
            "outbound": {"type": "vless", "tag": "node-5899", "server": "91.215.43.115", "server_port": 443, "uuid": "44444444-4444-4444-4444-444444444444"},
        },
        {
            "tag": "node-3029",
            "name": "Germany · FRA Direct",
            "country": "DE",
            "type": "vless",
            "proto": "vless / reality",
            "server": "45.142.212.19",
            "port": 443,
            "sub_id": "sub_demo_backup",
            "sub_name": "Backup Transit",
            "source_type": "subscription",
            "favorite": False,
            "latency": 94,
            "live": True,
            "health": {"status": "ok", "latency_ms": 94, "checked_at": "2026-12-13T09:05:00Z", "error": ""},
            "outbound": {"type": "vless", "tag": "node-3029", "server": "45.142.212.19", "server_port": 443, "uuid": "55555555-5555-5555-5555-555555555555"},
        },
        {
            "tag": "node-2948",
            "name": "Poland · WAW #1",
            "country": "PL",
            "type": "vless",
            "proto": "vless / reality",
            "server": "185.203.11.42",
            "port": 443,
            "sub_id": "sub_demo_backup",
            "sub_name": "Backup Transit",
            "source_type": "subscription",
            "favorite": False,
            "latency": -1,
            "live": False,
            "health": {"status": "untested", "latency_ms": None, "checked_at": None, "error": ""},
            "outbound": {"type": "vless", "tag": "node-2948", "server": "185.203.11.42", "server_port": 443, "uuid": "66666666-6666-6666-6666-666666666666"},
        },
    ]
    return demo_subs, demo_nodes


class ShluzController:
    """Thread-safe controller wrapping core.Rotator with live metrics, subscriptions & SSE."""

    def __init__(self, *, demo: bool = False, native_window: bool = False) -> None:
        self.demo = demo
        self.native_window = native_window
        self.window_action_handler: Callable[[str], None] | None = None
        self.tray_update_handler: Callable[[dict[str, Any]], None] | None = None

        self.settings = _load_settings()
        self.mode: str = "auto"  # auto | warp | vless
        self.active_mode: str = "vless" if demo else "warp"
        self.active_tag: str = "node-6720" if demo else ""
        self.use_tun: bool = False
        self.status: str = "connected" if demo else "idle"
        self.attempt: dict[str, int] = {"current": 0, "max": int(self.settings["max_tries"])}
        self.error_message: str = ""
        self.busy: bool = False
        self.started_at: float | None = time.time() - 872 if demo else None
        self.latency_ms: int | None = 114 if demo else None
        self.quota: dict[str, Any] = {
            "status": "ok" if demo else "unknown",
            "detail": "200 OK" if demo else "Не проверялась",
            "checked_at": time.strftime("%H:%M:%S") if demo else "",
            "free_limit_flag": False if demo else core.has_free_limit_banner(),
        }
        self.exit_info: dict[str, str] | None = (
            {
                "ip": "38.17.65.235",
                "block": "38.17.65.235",
                "colo": "IST",
                "loc": "TR",
                "warp": "off",
                "via": "node-6720",
                "label": "US East · Reality Edge",
            }
            if demo
            else None
        )

        self._demo_subs, self._demo_nodes = _seed_demo_data() if demo else ([], [])
        self._demo_hops: list[str] = ["http://20.235.56.94:8080", "http://176.111.37.5:39811"] if demo else []

        self._metrics_history: deque[dict[str, Any]] = deque(maxlen=36)
        self._total_down_bytes: int = 18_420_000 if demo else 0
        self._total_up_bytes: int = 3_910_000 if demo else 0
        self._seed_metrics()

        self.rotator: core.Rotator | None = None
        self._lock = threading.RLock()
        self._op_lock = threading.Lock()
        self._traffic_lock = threading.Lock()
        self._checking_tags: set[str] = set()
        self._subscribers: list[queue.Queue[str | None]] = []
        self._recent_events: list[dict[str, str]] = []
        self._stop_telemetry = threading.Event()
        self._cancel_event = threading.Event()
        self._task_gen = 0
        self._traffic_resp: Any = None

        # Node list cache: rebuilding 1000+ profiles from SQLite on every request
        # is what made the server list feel slow. Entries are cached briefly and
        # invalidated explicitly after subscription / health changes.
        self._entries_cache: list[dict[str, Any]] | None = None
        self._entries_cache_at: float = 0.0
        self._entries_cache_key: tuple[Any, ...] | None = None
        self._entries_cache_lock = threading.Lock()
        self._quota_watch_next_check: float = 0.0
        self._hops_watch_next_check: float = 0.0

        self._orig_log = core.log
        self._hook_logging()
        self._seed_recent_logs()
        threading.Thread(target=self._telemetry_loop, daemon=True).start()
        if not self.demo:
            threading.Thread(target=self._quota_watcher_loop, daemon=True).start()
            threading.Thread(target=self._hops_watcher_loop, daemon=True).start()
            threading.Thread(target=self._tunnel_watch_loop, daemon=True).start()
            self.maybe_auto_connect()

    @staticmethod
    def get_proxy_port() -> int:
        return core.PROXY_PORT

    def _seed_metrics(self) -> None:
        now = time.time()
        for i in range(36):
            if self.demo:
                wave = (math.sin(i * 0.42) + 1.0) * 140 + (math.cos(i * 0.9) + 1.0) * 65
                down = round(80 + wave + random.uniform(0, 45), 1)
                up = round(down * 0.24 + random.uniform(5, 25), 1)
                ping = int(106 + math.sin(i * 0.35) * 16 + random.uniform(-4, 6))
            else:
                down, up, ping = 0.0, 0.0, 0
            self._metrics_history.append({
                "t": int(now - (35 - i)),
                "down_kbps": down,
                "up_kbps": up,
                "ping_ms": ping,
            })

    def _close_traffic_stream(self) -> None:
        with self._traffic_lock:
            resp = self._traffic_resp
            self._traffic_resp = None
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass

    def _poll_core_traffic(self) -> tuple[float, float] | None:
        """Read a single NDJSON line from a persistent sing-box Core API /traffic stream."""
        with self._lock:
            rot = self.rotator
            st = self.status
            running = bool(rot and "sing-box" in rot.pm.procs and st in ("connected", "quota-exhausted"))
        if not running:
            self._close_traffic_stream()
            return None

        try:
            with self._traffic_lock:
                resp = self._traffic_resp
            if resp is None:
                req = urllib.request.Request(f"{core.CORE_API}/traffic")
                opened = urllib.request.urlopen(req, timeout=1.5)
                sock = getattr(getattr(opened, "fp", None), "raw", None)
                sock = getattr(sock, "_sock", None)
                if sock is not None and hasattr(sock, "settimeout"):
                    sock.settimeout(1.5)
                with self._traffic_lock:
                    with self._lock:
                        still_ok = bool(
                            self.rotator
                            and "sing-box" in self.rotator.pm.procs
                            and self.status in ("connected", "quota-exhausted")
                        )
                    if not still_ok:
                        try:
                            opened.close()
                        except Exception:
                            pass
                        return None
                    if self._traffic_resp is not None:
                        try:
                            self._traffic_resp.close()
                        except Exception:
                            pass
                    self._traffic_resp = opened
                    resp = opened
            raw_line = resp.readline()
            if not raw_line:
                self._close_traffic_stream()
                return None
            line = raw_line.decode("utf-8", errors="ignore").strip()
            if line:
                obj = json.loads(line)
                up_b = float(obj.get("up", 0))
                down_b = float(obj.get("down", 0))
                return round(down_b / 1024.0, 1), round(up_b / 1024.0, 1)
        except Exception:
            self._close_traffic_stream()
        return None

    def _telemetry_loop(self) -> None:
        tick = 0
        last_tick = time.monotonic()
        next_wait = 0.95
        while not self._stop_telemetry.wait(next_wait):
            tick += 1
            now_m = time.monotonic()
            dt = max(0.1, min(5.0, now_m - last_tick))
            last_tick = now_m
            poll_t0 = now_m

            with self._lock:
                st = self.status
                lat_snapshot = self.latency_ms

            if st in ("connected", "quota-exhausted"):
                if self.demo:
                    wave = (math.sin(tick * 0.45) + 1.0) * 150 + (math.cos(tick * 0.85) + 1.0) * 55
                    down = round(65 + wave + random.uniform(0, 50), 1)
                    up = round(down * 0.23 + random.uniform(4, 22), 1)
                    ping = int((lat_snapshot or 114) + random.randint(-9, 11))
                    ping = max(42, min(280, ping))
                else:
                    res = self._poll_core_traffic()
                    down, up = res if res else (0.0, 0.0)
                    ping = int(lat_snapshot or 0)

                point = {
                    "t": int(time.time()),
                    "down_kbps": down,
                    "up_kbps": up,
                    "ping_ms": ping,
                }
                with self._lock:
                    self._total_down_bytes += int(down * 1024 * dt)
                    self._total_up_bytes += int(up * 1024 * dt)
                    self._metrics_history.append(point)
            else:
                self._close_traffic_stream()
                point = {"t": int(time.time()), "down_kbps": 0.0, "up_kbps": 0.0, "ping_ms": 0}
                with self._lock:
                    self._metrics_history.append(point)

            self._broadcast("metrics", self.get_metrics())
            poll_elapsed = time.monotonic() - poll_t0
            next_wait = max(0.05, 0.95 - poll_elapsed)

    def _quota_watcher_loop(self) -> None:
        log_pos = core.OPENCODE_LOG.stat().st_size if core.OPENCODE_LOG.is_file() else 0
        last_trigger = 0.0
        while not self._stop_telemetry.wait(2.5):
            with self._lock:
                st = self.status
                busy = self.busy
                auto_reset = bool(self.settings.get("auto_reset_quota", True))
                auto_launch = bool(self.settings.get("auto_launch_app", False))

            if st != "connected":
                if core.OPENCODE_LOG.is_file():
                    try:
                        log_pos = core.OPENCODE_LOG.stat().st_size
                    except OSError:
                        pass
                continue
            if busy:
                continue
            if time.monotonic() - last_trigger <= 15.0:
                continue

            triggered_reason = ""
            if core.OPENCODE_LOG.is_file():
                try:
                    size = core.OPENCODE_LOG.stat().st_size
                    if size < log_pos:
                        log_pos = 0
                    if size > log_pos:
                        with core.OPENCODE_LOG.open("r", encoding="utf-8", errors="ignore") as fh:
                            fh.seek(log_pos)
                            chunk = fh.read(262144)
                            log_pos = fh.tell()
                        if core.LIMIT_RE.search(chunk):
                            triggered_reason = "Обнаружен лимит квоты в opencode.log"
                except OSError:
                    pass

            if not triggered_reason and core.has_free_limit_banner():
                triggered_reason = "Обнаружен баннер free-limit в drafts.sqlite"

            if triggered_reason:
                last_trigger = time.monotonic()
                block = str((self.exit_info or {}).get("block") or "")
                if block:
                    # Remember the burned exit so rotation does not probe it again soon.
                    core.mark_dead_exit(block, "quota")
                with self._lock:
                    self.quota["free_limit_flag"] = True
                    self.quota["status"] = "quota"
                    self.status = "quota-exhausted"
                self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[limit]", "text": triggered_reason, "tone": "err"})
                self._broadcast("state", self.get_state())
                self.notify("Shluz — Лимит квоты", triggered_reason)
                if auto_reset:
                    core.clear_free_limit_banner()
                    self.action_rotate(with_restart=auto_launch)
                continue

            # Proactive quota re-check: the log banner does not always appear (OpenCode
            # Desktop may be closed), so verify the exit ourselves from time to time.
            with self._lock:
                recheck_min = float(self.settings.get("quota_recheck_minutes", 0) or 0)
                rot = self.rotator
                exit_block = str((self.exit_info or {}).get("block") or "")
                st_now = self.status
                busy_now = self.busy
            if recheck_min <= 0 or st_now != "connected" or busy_now or not exit_block or rot is None:
                continue
            if time.monotonic() < self._quota_watch_next_check:
                continue
            self._quota_watch_next_check = time.monotonic() + recheck_min * 60.0
            kind, detail = core.test_quota(rot.cli_bin, use_tun=rot.use_tun, timeout_sec=45.0)
            rot.last_quota = (kind, detail)
            with self._lock:
                self.quota = {
                    "status": kind,
                    "detail": detail,
                    "checked_at": time.strftime("%H:%M:%S"),
                    "free_limit_flag": core.has_free_limit_banner(),
                }
            self._broadcast("state", self.get_state())
            if kind in ("quota", "abuse", "limit"):
                core.mark_dead_exit(exit_block, kind)
                self._append_event({
                    "ts": time.strftime("%H:%M:%S"),
                    "tag": "[limit]",
                    "text": f"Плановая проверка: лимит на {exit_block} ({detail})",
                    "tone": "err",
                })
                with self._lock:
                    self.status = "quota-exhausted"
                self._broadcast("state", self.get_state())
                self.notify("Shluz — Лимит квоты", f"{exit_block}: {detail}. Меняю выход…")
                if auto_reset:
                    core.clear_free_limit_banner()
                    self.action_rotate(with_restart=auto_launch)

    def _hops_watcher_loop(self) -> None:
        """Refresh the WARP hop list periodically so relay servers rotate over time."""
        next_try = 0.0
        while not self._stop_telemetry.wait(60.0):
            try:
                # A failed refresh leaves hops.txt untouched, which would make
                # the "file is older than N minutes" check true again one minute
                # later and hammer the feeds (and the tunnel) in a tight loop.
                if time.time() < next_try:
                    continue
                with self._lock:
                    enabled = bool(self.settings.get("auto_refresh_hops", True))
                    interval_min = float(self.settings.get("hop_refresh_minutes", 180) or 0)
                    busy = self.busy
                    rot = self.rotator
                    st = self.status
                if not enabled or interval_min <= 0 or busy or rot is None:
                    continue
                if st in ("connecting", "rotating"):
                    continue
                hops_file = paths.build_paths()["HOPS_FILE"]
                if hops_file.is_file():
                    age = time.time() - hops_file.stat().st_mtime
                else:
                    age = 10 ** 9
                if age < interval_min * 60:
                    continue
                self._append_event({
                    "ts": time.strftime("%H:%M:%S"),
                    "tag": "[hops]",
                    "text": "Плановое обновление списка WARP-хопов",
                    "tone": "accent",
                })
                refreshed = rot.refresh_hops()
                # Success -> wait the full interval; failure -> retry in 15 min.
                next_try = time.time() + (interval_min * 60 if refreshed else 900)
                if refreshed:
                    self._broadcast("hops", self.get_hops())
            except Exception as exc:
                core.log(f"[hops] Auto refresh failed: {exc}", "yellow")

    def _tunnel_watch_loop(self) -> None:
        """Reconnect when the tunnel silently stops passing traffic."""
        fails = 0
        last_rotate = 0.0
        while not self._stop_telemetry.wait(45.0):
            try:
                with self._lock:
                    st = self.status
                    busy = self.busy
                    use_tun = self.use_tun
                if st != "connected" or busy:
                    fails = 0
                    continue
                if core.tunnel_probe(timeout=8, use_tun=use_tun):
                    fails = 0
                    continue
                fails += 1
                if fails < 3:
                    continue
                fails = 0
                now_m = time.monotonic()
                if now_m - last_rotate < 600.0:
                    continue
                last_rotate = now_m
                self._append_event({
                    "ts": time.strftime("%H:%M:%S"),
                    "tag": "[watchdog]",
                    "text": "Туннель не отвечает — переподключаю выход",
                    "tone": "warn",
                })
                self.notify("Shluz — туннель не отвечает", "Переподключаю выход с доступной квотой")
                self.action_rotate()
            except Exception as exc:
                core.log(f"[watchdog] {exc}", "yellow")

    def maybe_auto_connect(self) -> None:
        with self._lock:
            if self.demo or not self.settings.get("auto_connect", False):
                return
            last_mode = str(self.settings.get("last_mode") or "auto")
            if last_mode in ("auto", "warp", "vless"):
                self.mode = last_mode
                if last_mode in ("warp", "vless"):
                    self.active_mode = last_mode
            last_tag = str(self.settings.get("last_node_tag") or "").strip() or None
            node_arg = last_tag if (self.mode == "vless" and last_tag) else None
        self.action_rotate(node_tag=node_arg, with_restart=False)

    def get_metrics(self) -> dict[str, Any]:
        with self._lock:
            hist = list(self._metrics_history)
            total_down = self._total_down_bytes
            total_up = self._total_up_bytes
        latest = hist[-1] if hist else {"down_kbps": 0.0, "up_kbps": 0.0, "ping_ms": 0}
        return {
            "current": latest,
            "total_down_bytes": total_down,
            "total_up_bytes": total_up,
            "history": hist,
        }

    def notify(self, title: str, body: str) -> None:
        if self.demo or not self.settings.get("notifications", True):
            return
        if core.IS_WINDOWS:
            return
        icon = str(APP_DIR / "icon.png") if (APP_DIR / "icon.png").is_file() else str(APP_DIR / "icon.svg")
        cmd = shutil.which("notify-send")
        if cmd:
            try:
                subprocess.Popen(
                    [cmd, "-a", "Shluz", "-i", icon, title, body],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                pass

    def _hook_logging(self) -> None:
        orig = self._orig_log

        def _wrapped(msg: str, color: str = "gray") -> None:
            orig(msg, color=color)
            parsed = _parse_log_line(f"[{time.strftime('%H:%M:%S')}] {msg}")
            m = _STEP_RE.search(msg)
            if m:
                with self._lock:
                    self.attempt = {"current": int(m.group(1)), "max": int(m.group(2))}
                self._broadcast("state", self.get_state())
            self._append_event(parsed)

        core.log = _wrapped  # type: ignore[assignment]

    def _seed_recent_logs(self) -> None:
        if self.demo:
            self._recent_events = [
                {"ts": "13:04:52", "tag": "[CHECK OK]", "tone": "ok", "text": "vless 38.17.65.235 (TR / IST) -> 200 OK"},
                {"ts": "13:04:14", "tag": "[probe 1/10]", "tone": "muted", "text": "Checking OpenCode quota via node-6720"},
                {"ts": "13:04:13", "tag": "[vless 1/10]", "tone": "accent", "text": "Switching to node-6720 (US East / Reality Edge)"},
                {"ts": "13:04:13", "tag": "[init]", "tone": "muted", "text": "VLESS + sing-box active (4 LIVE nodes ready)"},
                {"ts": "13:04:00", "tag": "[vless]", "tone": "muted", "text": "Sweeping proxy nodes in parallel for opencode.ai reachability"},
                {"ts": "13:03:55", "tag": "[vless]", "tone": "muted", "text": "Loading subscriptions & local profile store (read-only)"},
            ]
            return
        log_path = _log_streams()["rotator"]
        if log_path.is_file():
            try:
                lines = _tail_lines(log_path, max_lines=12)
                self._recent_events = [_parse_log_line(ln) for ln in reversed(lines) if ln.strip()]
            except OSError:
                pass

    def _append_event(self, entry: dict[str, str]) -> None:
        with self._lock:
            self._recent_events.insert(0, entry)
            self._recent_events = self._recent_events[:60]
        self._broadcast("log", entry)

    def subscribe(self) -> queue.Queue[str | None]:
        q: queue.Queue[str | None] = queue.Queue(maxsize=256)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[str | None]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _broadcast(self, event_name: str, payload: Any) -> None:
        if event_name == "state" and self.tray_update_handler:
            try:
                self.tray_update_handler(payload)
            except Exception:
                pass
        msg = f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(msg)
            except queue.Full:
                # Evict oldest item(s) to keep live subscribers connected under bursts
                pushed = False
                for _ in range(4):
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
                    try:
                        q.put_nowait(msg)
                        pushed = True
                        break
                    except queue.Full:
                        continue
                if not pushed:
                    # Signal subscriber loop to close cleanly so EventSource reconnects
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        q.put_nowait(None)
                    except queue.Full:
                        pass
                    self.unsubscribe(q)

    def _ensure_rotator(self) -> core.Rotator:
        with self._lock:
            if self.rotator is None:
                self.rotator = core.Rotator(
                    mode=self.mode,
                    use_tun=self.use_tun,
                    max_tries=int(self.settings.get("max_tries", 15)),
                    check_quota=True,
                    excluded_countries=self.settings.get("excluded_countries"),
                )
                self.rotator.cancel_event = self._cancel_event
            else:
                self.rotator.cancel_event = self._cancel_event
                self.rotator.set_excluded_countries(self.settings.get("excluded_countries"))
            return self.rotator

    def _paths_status(self) -> dict[str, dict[str, Any]]:
        if self.demo:
            return {
                "opencode_app": {"path": "~/.local/bin/opencode-desktop-linux-x86_64.AppImage", "exists": True},
                "opencode_cli": {"path": "~/.config/ai.opencode.desktop/cli/opencode-cli", "exists": True},
                "local_profiles_db": {"path": "~/.config/shluz/profiles.db", "exists": True},
                "drafts_db": {"path": "~/.config/ai.opencode.desktop/drafts.sqlite", "exists": True},
                "sing_box": {"path": "~/.local/share/shluz/warp/bin/sing-box", "exists": True},
                "usque": {"path": "~/.local/share/shluz/warp/bin/usque", "exists": True},
            }
        app_bin = core.find_opencode_app()
        cli_bin = core.find_opencode_cli()
        db_path, is_legacy = core.get_local_profiles_db()
        db_display = (
            "local-profile-store (read-only)"
            if is_legacy and db_path is not None
            else str(db_path or (_current_paths()["CFGS_DIR"] / "local-profiles.db"))
        )
        sb_display = "warp/bin/sing-box" if re.search(r"opencode[-_ ]warp", str(core.SING_BOX_BIN), re.I) else str(core.SING_BOX_BIN)
        uq_display = "warp/bin/usque" if re.search(r"opencode[-_ ]warp", str(core.USQUE_BIN), re.I) else str(core.USQUE_BIN)
        return {
            "opencode_app": {"path": str(app_bin or core.OPENCODE_APP_CANDIDATES[0]), "exists": bool(app_bin)},
            "opencode_cli": {"path": str(cli_bin or (core.REAL_HOME / ".config" / "ai.opencode.desktop" / "cli")), "exists": bool(cli_bin)},
            "local_profiles_db": {"path": db_display, "exists": bool(db_path and db_path.is_file())},
            "drafts_db": {"path": str(core.DRAFTS_DB), "exists": core.DRAFTS_DB.is_file()},
            "sing_box": {"path": sb_display, "exists": core.SING_BOX_BIN.is_file()},
            "usque": {"path": uq_display, "exists": core.USQUE_BIN.is_file()},
        }

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            uptime = int(time.time() - self.started_at) if self.started_at and self.status != "idle" else 0
            active_tag = self.active_tag or ((self.exit_info or {}).get("via", "") if self.active_mode == "vless" else "")
            return {
                "app_name": "Shluz",
                "version": "2.2.0",
                "demo": self.demo,
                "native_window": self.native_window,
                "mode": self.mode,
                "active_mode": self.active_mode,
                "active_tag": active_tag,
                "use_tun": self.use_tun,
                "is_root": (not core.IS_WINDOWS) and hasattr(os, "geteuid") and os.geteuid() == 0,
                "status": self.status,
                "busy": self.busy,
                "attempt": dict(self.attempt),
                "error": self.error_message,
                "uptime_sec": uptime,
                "latency_ms": self.latency_ms,
                "exit": dict(self.exit_info) if self.exit_info else None,
                "quota": {
                    **self.quota,
                    "free_limit_flag": self.quota["free_limit_flag"] if self.demo else core.has_free_limit_banner(),
                },
                "proxy_port": core.PROXY_PORT,
                "core_api_port": core.CORE_API_PORT,
                "settings": dict(self.settings),
                "paths": self._paths_status(),
                "recent_events": list(self._recent_events[:12]),
            }

    def _invalidate_entries_cache(self) -> None:
        with self._entries_cache_lock:
            self._entries_cache = None
            self._entries_cache_at = 0.0
            self._entries_cache_key = None

    def _load_combined_entries(self, *, include_excluded: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            excluded = [] if include_excluded else list(self.settings.get("excluded_countries", []))
            favs = set(self.settings.get("favorite_tags") or [])
            max_nodes = int(self.settings.get("max_nodes", 2500) or 0)
        cache_key: tuple[Any, ...] = (
            tuple(sorted(str(c).upper() for c in excluded)),
            tuple(sorted(favs)),
            max_nodes,
        )
        now = time.monotonic()
        with self._entries_cache_lock:
            cached = self._entries_cache
            if cached is not None and self._entries_cache_key == cache_key and (now - self._entries_cache_at) <= 15.0:
                return cached
        entries = self._build_combined_entries(excluded=excluded, favs=favs, max_nodes=max_nodes)
        with self._entries_cache_lock:
            self._entries_cache = entries
            self._entries_cache_at = time.monotonic()
            self._entries_cache_key = cache_key
        return entries

    def _build_combined_entries(self, *, excluded: list[str], favs: set[str], max_nodes: int) -> list[dict[str, Any]]:
        # Keep all enabled subscription/manual nodes visible in UI; local DB still filters excluded
        sub_nodes = subscriptions.get_all_nodes(excluded_countries=[], favorite_tags=favs)

        db_path, _ = core.get_local_profiles_db()
        local_nodes: list[dict[str, Any]] = []
        if db_path is not None and db_path.is_file():
            try:
                local_nodes = profile_store.load_local_profiles(
                    db_path,
                    vless_only=False,
                    max_items=max_nodes,
                    shuffle=False,
                    excluded_countries=excluded,
                )
            except Exception:
                local_nodes = []

        # Merge cached health for local nodes if present in nodes_cache
        cached_by_tag = {str(n.get("tag")): n for n in subscriptions.load_nodes_cache() if n.get("tag")}
        if self.rotator and self.rotator.vless_entries:
            for e in self.rotator.vless_entries:
                t = str(e.get("tag") or e.get("outbound", {}).get("tag") or "")
                if t and t not in cached_by_tag and isinstance(e.get("health"), dict):
                    cached_by_tag[t] = e

        seen_eps: set[tuple[str, str, int, str, str]] = set()
        seen_tags: set[str] = set()
        combined: list[dict[str, Any]] = []
        for entry in list(sub_nodes) + list(local_nodes):
            ob = entry.get("outbound")
            if not isinstance(ob, dict):
                continue
            tag = str(entry.get("tag") or ob.get("tag") or "").strip()
            if not tag or tag in seen_tags:
                continue
            ep = profile_store.endpoint_key(ob)
            if ep in seen_eps:
                continue
            seen_eps.add(ep)
            seen_tags.add(tag)

            rec = dict(entry)
            if tag in favs:
                rec["favorite"] = True
            prev = cached_by_tag.get(tag)
            if prev and isinstance(prev.get("health"), dict) and prev["health"].get("status") in ("ok", "timeout", "error"):
                rec["health"] = dict(prev["health"])
                rec["latency"] = int(prev.get("latency", -1))
                rec["live"] = bool(prev.get("live", False))
            combined.append(rec)

        return combined

    def get_nodes(self) -> dict[str, Any]:
        with self._lock:
            favs = set(self.settings.get("favorite_tags") or [])
            checking = set(self._checking_tags)
            if self.demo:
                excluded = {str(c).upper() for c in self.settings.get("excluded_countries", [])}
                enabled_subs = {str(s["id"]) for s in self._demo_subs if s.get("enabled", True)}
                demo_nodes_snap = [dict(raw) for raw in self._demo_nodes]
                subs_count = len(self._demo_subs)
                active_tag = self.active_tag or ((self.exit_info or {}).get("via", "node-6720") if self.active_mode == "vless" else "")
            else:
                excluded = set()
                enabled_subs = set()
                demo_nodes_snap = []
                subs_count = 0
                active_tag = ""

        if self.demo:
            nodes: list[dict[str, Any]] = []
            for raw in demo_nodes_snap:
                if raw.get("source_type") == "subscription" and raw.get("sub_id") not in enabled_subs:
                    continue
                if str(raw.get("country") or "").upper() in excluded:
                    continue
                item = _node_to_api_dict(raw, favs)
                if item["tag"] in checking:
                    item["health"] = {"status": "checking", "latency_ms": None, "checked_at": None, "error": ""}
                    item["latency"] = -1
                    item["live"] = False
                nodes.append(item)
            live_count = sum(1 for n in nodes if n["live"])
            return {
                "source": "subscriptions + local store",
                "available": len(nodes) > 0,
                "total": len(nodes),
                "live_count": live_count,
                "active_tag": active_tag,
                "subscriptions_count": subs_count,
                "nodes": nodes,
            }

        entries = self._load_combined_entries()
        store = subscriptions.load_store()
        db_path, is_legacy = core.get_local_profiles_db()
        src_parts: list[str] = []
        if store["subscriptions"] or store["manual_nodes"]:
            src_parts.append("subscriptions")
        if db_path and db_path.is_file():
            src_parts.append("local-profile-store" if is_legacy else str(db_path))
        source_str = " + ".join(src_parts) if src_parts else str(_current_paths()["SUBSCRIPTIONS_FILE"])

        nodes = []
        for e in entries:
            item = _node_to_api_dict(e, favs)
            if item["tag"] in checking:
                item["health"] = {"status": "checking", "latency_ms": None, "checked_at": None, "error": ""}
                item["latency"] = -1
                item["live"] = False
            nodes.append(item)
        live_count = sum(1 for n in nodes if n["live"])
        with self._lock:
            active_tag = self.active_tag or ((self.exit_info or {}).get("via", "") if self.active_mode == "vless" else "")

        return {
            "source": source_str,
            "available": len(nodes) > 0,
            "total": len(nodes),
            "live_count": live_count,
            "active_tag": active_tag,
            "subscriptions_count": len(store["subscriptions"]),
            "nodes": nodes,
        }

    def get_subscriptions(self) -> dict[str, Any]:
        if self.demo:
            with self._lock:
                demo_subs = [dict(s) for s in self._demo_subs]
                demo_nodes = list(self._demo_nodes)
            subs = []
            for s in demo_subs:
                sid = s["id"]
                snodes = [n for n in demo_nodes if n.get("sub_id") == sid]
                s["node_count"] = len(snodes)
                s["live_count"] = sum(1 for n in snodes if n.get("live"))
                s.pop("raw_snapshot", None)
                subs.append(s)
            manual_cnt = sum(1 for n in demo_nodes if n.get("source_type") == "manual")
            return {
                "subscriptions": subs,
                "manual_count": manual_cnt,
                "total_nodes": len(demo_nodes),
            }

        store = subscriptions.load_store()
        cached = subscriptions.load_nodes_cache()
        subs_out: list[dict[str, Any]] = []
        for s in store["subscriptions"]:
            sid = s.get("id")
            snodes = [n for n in cached if n.get("sub_id") == sid]
            sc = {
                "id": sid,
                "name": s.get("name", sid),
                "url": s.get("url", ""),
                "enabled": bool(s.get("enabled", True)),
                "auto_update_hours": int(s.get("auto_update_hours", 12)),
                "last_updated": s.get("last_updated", ""),
                "last_error": s.get("last_error", ""),
                "node_count": len(snodes) if snodes else int(s.get("node_count", 0)),
                "live_count": sum(1 for n in snodes if n.get("live")) if snodes else int(s.get("live_count", 0)),
                "traffic": s.get("traffic"),
            }
            subs_out.append(sc)
        return {
            "subscriptions": subs_out,
            "manual_count": len(store.get("manual_nodes") or []),
            "total_nodes": len(cached) + len(store.get("manual_nodes") or []),
        }

    def action_add_subscription(
        self,
        *,
        name: str | None = None,
        url: str | None = None,
        raw_content: str | None = None,
        check_health: bool = False,
    ) -> tuple[int, dict[str, Any]]:
        if name is not None and not isinstance(name, str):
            return 400, {"ok": False, "error": "Поле name должно быть строкой"}
        if url is not None and not isinstance(url, str):
            return 400, {"ok": False, "error": "Поле url должно быть строкой"}
        if raw_content is not None and not isinstance(raw_content, str):
            return 400, {"ok": False, "error": "Поле raw_content должно быть строкой"}
        if not isinstance(check_health, bool):
            return 400, {"ok": False, "error": "Поле check_health должно быть bool"}

        clean_url = (url or "").strip()
        clean_raw = (raw_content or "").strip()
        if not clean_url and not clean_raw:
            return 400, {"ok": False, "error": "Необходимо указать URL или содержимое подписки"}

        with self._lock:
            excluded = list(self.settings.get("excluded_countries", []))
        if self.demo:
            parsed_host = ""
            if clean_url:
                try:
                    parsed_u = urllib.parse.urlsplit(clean_url)
                except ValueError:
                    return 400, {"ok": False, "error": "Некорректный URL подписки"}
                parsed_host = parsed_u.hostname or ""
                if not clean_raw:
                    if parsed_u.scheme.lower() not in ("http", "https") or not parsed_u.netloc:
                        return 400, {"ok": False, "error": "Некорректный URL подписки"}
                    if parsed_u.hostname in ("127.0.0.1", "localhost"):
                        try:
                            fetched = subscriptions.fetch_subscription(clean_url)
                            clean_raw = fetched.raw_text
                        except Exception as exc:
                            return 502, {"ok": False, "error": str(exc)}
                    else:
                        clean_raw = (
                            "vless://77777777-7777-7777-7777-777777777777@198.51.100.10:443?security=tls&sni=edge.example.com#FI%20Helsinki%20Demo\n"
                            "trojan://demo-pass@198.51.100.11:443?sni=de.example.com#DE%20Frankfurt%20Demo\n"
                        )
            with self._lock:
                next_idx = len(self._demo_subs) + 1
                sub_id = f"sub_demo_{next_idx}"
                sub_name = (name or "").strip() or (parsed_host or f"Подписка #{next_idx}")
            parsed_nodes = subscriptions.parse_subscription_payload(
                clean_raw, sub_id, excluded_countries=excluded, sub_name=sub_name, source_type="subscription"
            )
            if not parsed_nodes:
                return 400, {"ok": False, "error": "Не найдено ни одного валидного узла"}
            sub_meta = {
                "id": sub_id,
                "name": sub_name,
                "url": clean_url,
                "enabled": True,
                "auto_update_hours": 12,
                "last_updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "last_error": "",
                "node_count": len(parsed_nodes),
                "live_count": 0,
                "traffic": None,
            }
            with self._lock:
                self._demo_subs.append(sub_meta)
                self._demo_nodes.extend(parsed_nodes)
            self._broadcast("subscriptions", self.get_subscriptions())
            self._broadcast("nodes", self.get_nodes())
            if check_health:
                self.action_check_nodes(sub_id=sub_id)
            return 200, {"ok": True, "subscription": sub_meta, "added_nodes": len(parsed_nodes)}

        try:
            sub_meta, parsed_nodes = subscriptions.add_subscription(
                name=name,
                url=clean_url or None,
                raw_content=clean_raw or None,
                excluded_countries=[],
            )
        except ValueError as exc:
            return 400, {"ok": False, "error": str(exc)}
        except Exception as exc:
            self._broadcast("subscriptions", self.get_subscriptions())
            return 502, {"ok": False, "error": str(exc)}

        self._invalidate_entries_cache()
        clean_meta = {k: v for k, v in sub_meta.items() if k != "raw_snapshot"}
        self._append_event({
            "ts": time.strftime("%H:%M:%S"),
            "tag": "[sub]",
            "text": f"Добавлена подписка {clean_meta['name']} ({len(parsed_nodes)} узлов)",
            "tone": "ok",
        })
        self._broadcast("subscriptions", self.get_subscriptions())
        self._broadcast("nodes", self.get_nodes())
        if check_health:
            self.action_check_nodes(sub_id=clean_meta["id"])
        return 200, {"ok": True, "subscription": clean_meta, "added_nodes": len(parsed_nodes)}

    def action_refresh_subscription(self, sub_id: str, *, check_health: bool = False) -> tuple[int, dict[str, Any]]:
        if self.demo:
            with self._lock:
                target = next((s for s in self._demo_subs if s["id"] == sub_id), None)
                if target is None:
                    return 404, {"ok": False, "error": "Подписка не найдена"}
                target["last_updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                target["last_error"] = ""
                cnt = sum(1 for n in self._demo_nodes if n.get("sub_id") == sub_id)
                target_snap = dict(target)
            self._broadcast("subscriptions", self.get_subscriptions())
            self._broadcast("nodes", self.get_nodes())
            if check_health:
                self.action_check_nodes(sub_id=sub_id)
            return 200, {"ok": True, "subscription": target_snap, "added_nodes": cnt}

        try:
            sub_meta, cnt = subscriptions.refresh_subscription(sub_id, excluded_countries=[])
        except KeyError:
            return 404, {"ok": False, "error": "Подписка не найдена"}
        except ValueError as exc:
            self._broadcast("subscriptions", self.get_subscriptions())
            return 400, {"ok": False, "error": str(exc)}
        except Exception as exc:
            self._broadcast("subscriptions", self.get_subscriptions())
            return 502, {"ok": False, "error": str(exc)}

        self._invalidate_entries_cache()
        clean_meta = {k: v for k, v in sub_meta.items() if k != "raw_snapshot"}
        self._broadcast("subscriptions", self.get_subscriptions())
        self._broadcast("nodes", self.get_nodes())
        if check_health:
            self.action_check_nodes(sub_id=sub_id)
        return 200, {"ok": True, "subscription": clean_meta, "added_nodes": cnt}

    def action_refresh_all_subscriptions(self) -> dict[str, Any]:
        if self.demo:
            updated = 0
            now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            with self._lock:
                for s in self._demo_subs:
                    if s.get("enabled", True):
                        s["last_updated"] = now_iso
                        s["last_error"] = ""
                        updated += 1
            self._broadcast("subscriptions", self.get_subscriptions())
            self._broadcast("nodes", self.get_nodes())
            return {"ok": True, "updated": updated, "errors": []}

        updated, errors = subscriptions.refresh_all_subscriptions(excluded_countries=[])
        self._invalidate_entries_cache()
        self._broadcast("subscriptions", self.get_subscriptions())
        self._broadcast("nodes", self.get_nodes())
        return {"ok": len(errors) == 0 or updated > 0, "updated": updated, "errors": errors}

    def action_update_subscription(self, sub_id: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        name = body.get("name")
        url = body.get("url")
        enabled = body.get("enabled")
        hours = body.get("auto_update_hours")

        if name is not None and not isinstance(name, str):
            return 400, {"ok": False, "error": "Поле name должно быть строкой"}
        if url is not None and not isinstance(url, str):
            return 400, {"ok": False, "error": "Поле url должно быть строкой"}
        if enabled is not None and not isinstance(enabled, bool):
            return 400, {"ok": False, "error": "Поле enabled должно быть bool"}
        if hours is not None and (isinstance(hours, bool) or not isinstance(hours, int) or hours < 1):
            return 400, {"ok": False, "error": "Поле auto_update_hours должно быть целым числом >= 1"}

        if self.demo:
            with self._lock:
                target = next((s for s in self._demo_subs if s["id"] == sub_id), None)
                if target is None:
                    return 404, {"ok": False, "error": "Подписка не найдена"}
                if name is not None and name.strip():
                    target["name"] = name.strip()
                    for n in self._demo_nodes:
                        if n.get("sub_id") == sub_id:
                            n["sub_name"] = target["name"]
                if url is not None:
                    target["url"] = url.strip()
                if enabled is not None:
                    target["enabled"] = enabled
                if hours is not None:
                    target["auto_update_hours"] = hours
                target_snap = dict(target)
            self._broadcast("subscriptions", self.get_subscriptions())
            self._broadcast("nodes", self.get_nodes())
            return 200, {"ok": True, "subscription": target_snap}

        try:
            sub_meta = subscriptions.update_subscription(
                sub_id,
                name=name,
                url=url,
                enabled=enabled,
                auto_update_hours=hours,
            )
        except KeyError:
            return 404, {"ok": False, "error": "Подписка не найдена"}
        except ValueError as exc:
            return 400, {"ok": False, "error": str(exc)}

        self._invalidate_entries_cache()
        clean_meta = {k: v for k, v in sub_meta.items() if k != "raw_snapshot"}
        self._broadcast("subscriptions", self.get_subscriptions())
        self._broadcast("nodes", self.get_nodes())
        return 200, {"ok": True, "subscription": clean_meta}

    def action_delete_subscription(self, sub_id: str) -> tuple[int, dict[str, Any]]:
        if self.demo:
            with self._lock:
                before = len(self._demo_subs)
                self._demo_subs = [s for s in self._demo_subs if s["id"] != sub_id]
                if len(self._demo_subs) == before:
                    return 404, {"ok": False, "error": "Подписка не найдена"}
                kept = [n for n in self._demo_nodes if n.get("sub_id") != sub_id]
                deleted_nodes = len(self._demo_nodes) - len(kept)
                self._demo_nodes = kept
                if self.active_tag and not any(n["tag"] == self.active_tag for n in self._demo_nodes):
                    self.active_tag = ""
                    if self.active_mode == "vless":
                        self.status = "idle"
                        self.exit_info = None
                        self.started_at = None
            self._broadcast("subscriptions", self.get_subscriptions())
            self._broadcast("nodes", self.get_nodes())
            self._broadcast("state", self.get_state())
            return 200, {"ok": True, "deleted_nodes": deleted_nodes}

        removed_tags = {
            str(n.get("tag"))
            for n in subscriptions.load_nodes_cache()
            if n.get("sub_id") == sub_id and n.get("tag")
        }
        try:
            deleted_nodes = subscriptions.delete_subscription(sub_id)
        except KeyError:
            return 404, {"ok": False, "error": "Подписка не найдена"}

        if self.active_tag and self.active_tag in removed_tags:
            self.action_stop()
        self._broadcast("subscriptions", self.get_subscriptions())
        self._broadcast("nodes", self.get_nodes())
        self._broadcast("state", self.get_state())
        return 200, {"ok": True, "deleted_nodes": deleted_nodes}

    def action_check_nodes(self, *, sub_id: str | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        tag_filter = set(tags) if tags is not None else None

        def _matches(n: dict[str, Any]) -> bool:
            if sub_id and n.get("sub_id") != sub_id:
                return False
            if tag_filter is not None and n.get("tag") not in tag_filter:
                return False
            return True

        def _task() -> None:
            if self.demo:
                with self._lock:
                    targets = [dict(n) for n in self._demo_nodes if _matches(n)]
                    target_tags = {str(n.get("tag") or "") for n in targets if n.get("tag")}
                    self._checking_tags.update(target_tags)
                try:
                    self._broadcast("node_health", {"checking": True, "count": len(targets)})
                    self._broadcast("nodes", self.get_nodes())

                    if os.environ.get("SHLUZ_MOCK_PROBES") == "1":
                        results = health_check.check_nodes(targets)
                        updated = health_check.apply_health_results(targets, results)
                        by_tag = {u["tag"]: u for u in updated}
                        with self._lock:
                            for n in self._demo_nodes:
                                if n["tag"] in by_tag:
                                    n.update(by_tag[n["tag"]])
                    else:
                        time.sleep(0.25)
                        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                        with self._lock:
                            for n in self._demo_nodes:
                                if n["tag"] not in target_tags:
                                    continue
                                if n["tag"] == "node-5899":
                                    n["health"] = {"status": "timeout", "latency_ms": None, "checked_at": now_iso, "error": "Probe timed out"}
                                    n["latency"] = -1
                                    n["live"] = False
                                else:
                                    lat = n.get("latency") if isinstance(n.get("latency"), int) and n["latency"] > 0 else 95
                                    n["health"] = {"status": "ok", "latency_ms": lat, "checked_at": now_iso, "error": ""}
                                    n["latency"] = lat
                                    n["live"] = True
                finally:
                    with self._lock:
                        self._checking_tags.difference_update(target_tags)
                self._broadcast("node_health", {"checking": False, "checked_count": len(targets)})
                self._broadcast("nodes", self.get_nodes())
                self._broadcast("subscriptions", self.get_subscriptions())
                return

            all_entries = self._load_combined_entries()
            targets = [e for e in all_entries if _matches(e)]
            if not targets:
                return

            target_tags = {str(e.get("tag") or e.get("outbound", {}).get("tag") or "") for e in targets}
            target_tags.discard("")
            with self._lock:
                self._checking_tags.update(target_tags)
            try:
                for e in targets:
                    e["health"] = {"status": "checking", "latency_ms": None, "checked_at": None, "error": ""}
                self._broadcast("node_health", {"checking": True, "count": len(targets)})
                self._broadcast("nodes", self.get_nodes())

                core_api_port: int | None = None
                with self._lock:
                    if self.rotator and "sing-box" in self.rotator.pm.procs and self.rotator.active_mode == "vless":
                        core_api_port = core.CORE_API_PORT

                results = health_check.check_nodes(targets, core_api_port=core_api_port)
                updated = health_check.apply_health_results(targets, results)
                subscriptions.update_cached_nodes_health(updated)
                self._invalidate_entries_cache()

                if self.rotator and self.rotator.vless_entries:
                    by_tag = {str(u.get("tag")): u for u in updated}
                    for entry in self.rotator.vless_entries:
                        t = str(entry.get("tag") or entry.get("outbound", {}).get("tag") or "")
                        if t in by_tag:
                            entry["health"] = by_tag[t]["health"]
                            entry["latency"] = by_tag[t]["latency"]
                            entry["live"] = by_tag[t]["live"]
            finally:
                with self._lock:
                    self._checking_tags.difference_update(target_tags)

            self._broadcast("node_health", {"checking": False, "checked_count": len(updated)})
            self._broadcast("nodes", self.get_nodes())
            self._broadcast("subscriptions", self.get_subscriptions())

        if self.demo:
            with self._lock:
                targets_preview = [n for n in self._demo_nodes if _matches(n)]
        else:
            targets_preview = [e for e in self._load_combined_entries() if _matches(e)]

        if not targets_preview:
            with self._lock:
                is_busy = self.busy
            return {"ok": not is_busy, "busy": is_busy, "checked_count": 0}

        started = self._run_async(_task)
        return {"ok": started, "busy": not started, "checked_count": len(targets_preview)}

    def action_toggle_favorite(self, tag: str, favorite: bool | None = None) -> tuple[int, dict[str, Any]]:
        if favorite is not None and not isinstance(favorite, bool):
            return 400, {"ok": False, "error": "Поле favorite должно быть bool"}

        nodes_info = self.get_nodes()
        target_node = next((n for n in nodes_info["nodes"] if n["tag"] == tag), None)
        if target_node is None:
            return 404, {"ok": False, "error": "Узел не найден"}

        with self._lock:
            favs = list(self.settings.get("favorite_tags") or [])
            currently_fav = tag in favs
            new_fav = (not currently_fav) if favorite is None else bool(favorite)

            if new_fav and tag not in favs:
                favs.append(tag)
            elif not new_fav and tag in favs:
                favs = [t for t in favs if t != tag]
            self.settings["favorite_tags"] = favs
            _save_settings(dict(self.settings))

            if self.demo:
                for n in self._demo_nodes:
                    if n.get("tag") == tag:
                        n["favorite"] = new_fav

        if not self.demo:
            subscriptions.set_node_favorite(tag, new_fav)

        self._broadcast("nodes", self.get_nodes())
        self._broadcast("state", self.get_state())
        return 200, {"ok": True, "tag": tag, "favorite": new_fav}

    def action_connect_fastest(self, *, sub_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            excluded = {str(c).strip().upper() for c in self.settings.get("excluded_countries", []) if str(c).strip()}
        nodes = self.get_nodes()["nodes"]
        candidates = [
            n
            for n in nodes
            if (sub_id is None or n.get("sub_id") == sub_id)
            and not profile_store.is_country_excluded(str(n.get("country") or ""), str(n.get("name") or ""), excluded)
            and n.get("health", {}).get("status") == "ok"
            and isinstance(n.get("health", {}).get("latency_ms"), int)
            and n["health"]["latency_ms"] > 0
        ]
        if not candidates:
            candidates = [
                n
                for n in nodes
                if (sub_id is None or n.get("sub_id") == sub_id)
                and not profile_store.is_country_excluded(str(n.get("country") or ""), str(n.get("name") or ""), excluded)
                and n.get("live")
                and isinstance(n.get("latency"), int)
                and n["latency"] > 0
            ]
        if not candidates:
            return {"ok": False, "error": "Нет доступных живых узлов"}

        candidates.sort(key=lambda n: int(n.get("health", {}).get("latency_ms") or n.get("latency") or 999999))
        best_tag = str(candidates[0]["tag"])
        started = self.action_rotate(node_tag=best_tag, with_restart=False)
        if not started:
            return {"ok": False, "busy": True, "tag": best_tag, "error": "Контроллер занят"}
        return {"ok": True, "tag": best_tag}

    def export_backup(self) -> dict[str, Any]:
        with self._lock:
            settings_snap = dict(self.settings)
            if self.demo:
                return {
                    "version": 1,
                    "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "settings": settings_snap,
                    "subscriptions": [dict(s) for s in self._demo_subs],
                    "manual_nodes": [dict(n) for n in self._demo_nodes if n.get("source_type") == "manual"],
                    "hops": list(self._demo_hops),
                }
        store = subscriptions.load_store()
        hops_text = ""
        hops_file = _current_paths()["HOPS_FILE"]
        if hops_file.is_file():
            try:
                hops_text = hops_file.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                hops_text = ""
        hops_list = [
            ln.strip()
            for ln in hops_text.splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        return {
            "version": 1,
            "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "settings": settings_snap,
            "subscriptions": store["subscriptions"],
            "manual_nodes": store["manual_nodes"],
            "nodes": subscriptions.load_nodes_cache(),
            "hops": hops_list,
        }

    def import_backup(self, bundle: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if not isinstance(bundle, dict) or bundle.get("version") != 1:
            return 400, {"ok": False, "error": "Некорректный формат резервной копии (требуется version=1)"}

        raw_settings = bundle.get("settings")
        raw_subs = bundle.get("subscriptions")
        raw_manual = bundle.get("manual_nodes")
        raw_hops = bundle.get("hops")

        if raw_settings is not None and not isinstance(raw_settings, dict):
            return 400, {"ok": False, "error": "Поле settings должно быть объектом"}
        if raw_subs is not None and not isinstance(raw_subs, list):
            return 400, {"ok": False, "error": "Поле subscriptions должно быть списком"}
        if raw_manual is not None and not isinstance(raw_manual, list):
            return 400, {"ok": False, "error": "Поле manual_nodes должно быть списком"}
        if raw_hops is not None and not isinstance(raw_hops, list):
            return 400, {"ok": False, "error": "Поле hops должно быть списком"}

        restored_counts = {"settings": False, "subscriptions": 0, "manual_nodes": 0, "hops": 0}

        if raw_settings is not None:
            new_settings = _normalize_settings(raw_settings)
            if not core.IS_WINDOWS and isinstance(raw_settings.get("autostart"), bool):
                new_settings["autostart"] = _sync_autostart(raw_settings["autostart"])
            with self._lock:
                self.settings = new_settings
                _save_settings(dict(self.settings))
                if self.rotator is not None:
                    self.rotator.set_excluded_countries(self.settings.get("excluded_countries"))
            restored_counts["settings"] = True

        if self.demo:
            with self._lock:
                if raw_subs is not None:
                    self._demo_subs = [dict(s) for s in raw_subs if isinstance(s, dict)]
                    restored_counts["subscriptions"] = len(self._demo_subs)
                if raw_manual is not None:
                    manual = [dict(m) for m in raw_manual if isinstance(m, dict)]
                    self._demo_nodes = [n for n in self._demo_nodes if n.get("source_type") != "manual"] + manual
                    restored_counts["manual_nodes"] = len(manual)
                if raw_hops is not None:
                    self._demo_hops = [str(h).strip() for h in raw_hops if str(h).strip()]
                    restored_counts["hops"] = len(self._demo_hops)
        else:
            store = subscriptions.load_store()
            raw_nodes = bundle.get("nodes")
            cached_nodes: list[dict[str, Any]] = []
            if isinstance(raw_nodes, list) and raw_nodes:
                cached_nodes = [dict(n) for n in raw_nodes if isinstance(n, dict) and n.get("tag")]
            if raw_subs is not None:
                clean_subs = [dict(s) for s in raw_subs if isinstance(s, dict) and s.get("id")]
                store["subscriptions"] = clean_subs
                restored_counts["subscriptions"] = len(clean_subs)
                if not cached_nodes:
                    for s in clean_subs:
                        snap = str(s.get("raw_snapshot") or "").strip()
                        if snap:
                            cached_nodes.extend(
                                subscriptions.parse_subscription_payload(
                                    snap,
                                    str(s["id"]),
                                    excluded_countries=[],
                                    sub_name=str(s.get("name") or s["id"]),
                                    source_type="subscription",
                                )
                            )
            if raw_manual is not None:
                clean_manual = [dict(m) for m in raw_manual if isinstance(m, dict) and m.get("tag")]
                store["manual_nodes"] = clean_manual
                restored_counts["manual_nodes"] = len(clean_manual)
            subscriptions.save_store(store)
            if raw_subs is not None or isinstance(raw_nodes, list):
                subscriptions.save_nodes_cache(cached_nodes)

            if raw_hops is not None:
                clean_hops = [str(h).strip() for h in raw_hops if str(h).strip()]
                hops_file = _current_paths()["HOPS_FILE"]
                paths.atomic_write_text(hops_file, ("\n".join(clean_hops) + "\n") if clean_hops else "")
                restored_counts["hops"] = len(clean_hops)

        self._broadcast("state", self.get_state())
        self._broadcast("subscriptions", self.get_subscriptions())
        self._broadcast("nodes", self.get_nodes())
        return 200, {"ok": True, "restored": restored_counts}

    def get_hops(self) -> dict[str, Any]:
        if self.demo:
            hops_list = [
                {
                    "url": h,
                    "scheme": h.split("://", 1)[0],
                    "endpoint": h.split("://", 1)[1],
                    "active": bool(self.exit_info and self.exit_info.get("via") == h),
                }
                for h in self._demo_hops
            ]
            return {"path": "hops.txt", "count": len(hops_list), "hops": hops_list}

        hops_file = _current_paths()["HOPS_FILE"]
        hops_list: list[dict[str, Any]] = []
        if hops_file.is_file():
            try:
                for raw in hops_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                    clean = re.sub(r"#.*$", "", raw).strip()
                    if not clean:
                        continue
                    scheme = clean.split("://", 1)[0] if "://" in clean else "http"
                    host = clean.split("://", 1)[1] if "://" in clean else clean
                    hops_list.append({
                        "url": clean,
                        "scheme": scheme.lower(),
                        "endpoint": host,
                        "active": bool(self.exit_info and self.exit_info.get("via") == clean),
                    })
            except OSError:
                pass
        return {"path": str(hops_file), "count": len(hops_list), "hops": hops_list}

    def action_hops_check(self) -> dict[str, Any]:
        """Probe every relay hop: TCP reachability plus a real request through the hop."""
        hops = self.get_hops().get("hops") or []
        if not hops:
            return {"ok": False, "error": "Список хопов пуст", "hops": [], "alive": 0, "total": 0}

        def _recv_exact(sock: socket.socket, size: int) -> bytes:
            buf = b""
            while len(buf) < size:
                chunk = sock.recv(size - len(buf))
                if not chunk:
                    raise OSError("соединение закрыто")
                buf += chunk
            return buf

        def _socks5_open(sock: socket.socket, host: str, port: int) -> None:
            sock.sendall(b"\x05\x01\x00")
            if _recv_exact(sock, 2)[1] != 0:
                raise OSError("SOCKS5: отказ в авторизации")
            name = host.encode("idna")
            sock.sendall(b"\x05\x01\x00\x03" + bytes([len(name)]) + name + int(port).to_bytes(2, "big"))
            head = _recv_exact(sock, 4)
            if head[1] != 0:
                raise OSError(f"SOCKS5: CONNECT отклонён (код {head[1]})")
            atyp = head[3]
            if atyp == 1:
                _recv_exact(sock, 6)
            elif atyp == 4:
                _recv_exact(sock, 18)
            else:
                _recv_exact(sock, _recv_exact(sock, 1)[0] + 2)

        def _probe(hop: dict[str, Any]) -> dict[str, Any]:
            """Chain through the live tunnel: local SOCKS5 -> hop -> http trace.

            Direct dialling to foreign proxies is blocked on this ISP, and curl
            cannot nest SOCKS-in-SOCKS, so the handshake is done by hand.
            """
            endpoint = str(hop.get("endpoint") or "").strip()
            scheme = str(hop.get("scheme") or "http").lower()
            out = dict(hop)
            out.update({"tcp": False, "ok": False, "latency_ms": None,
                        "http_code": "", "error": "", "checking": False})
            host, _, port_s = endpoint.rpartition(":")
            try:
                port = int(port_s)
            except ValueError:
                host, port = endpoint, 0
            if not host or port <= 0:
                out["error"] = "некорректный адрес"
                return out

            started = time.monotonic()
            sock = None
            try:
                sock = socket.create_connection(("127.0.0.1", core.PROXY_PORT), timeout=4.0)
                sock.settimeout(9.0)
                _socks5_open(sock, host, port)
                out["tcp"] = True
                if scheme.startswith("socks"):
                    _socks5_open(sock, "www.cloudflare.com", 80)
                else:
                    sock.sendall(b"CONNECT www.cloudflare.com:80 HTTP/1.1\r\n"
                                 b"Host: www.cloudflare.com:80\r\n\r\n")
                    head = b""
                    while b"\r\n\r\n" not in head:
                        chunk = sock.recv(512)
                        if not chunk:
                            raise OSError("хоп закрыл соединение на CONNECT")
                        head += chunk
                        if len(head) > 2048:
                            raise OSError("слишком длинный ответ на CONNECT")
                    status = head.split(b"\r\n", 1)[0].decode("latin-1", "ignore")
                    if " 200" not in status:
                        raise OSError(f"CONNECT: {status.strip() or 'нет ответа'}")
                sock.sendall(b"GET /cdn-cgi/trace HTTP/1.1\r\n"
                             b"Host: www.cloudflare.com\r\nConnection: close\r\n\r\n")
                data = b""
                while len(data) < 16384:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                text = data.decode("utf-8", "ignore")
                if not text.startswith("HTTP/1.") and "\r\n" not in text:
                    raise OSError("пустой ответ от хопа")
                if " 200" not in text.split("\r\n", 1)[0]:
                    raise OSError("хоп вернул " + (text.split("\r\n", 1)[0] or "неизвестный ответ"))
                if "loc=" not in text:
                    raise OSError("ответ без loc= (вероятно заглушка провайдера)")
                out["ok"] = True
                out["http_code"] = "200"
                out["latency_ms"] = int((time.monotonic() - started) * 1000)
                m = re.search(r"(?:^|\n)loc=([A-Za-z0-9]+)", text)
                if m:
                    out["loc"] = m.group(1).upper()
            except Exception as exc:  # noqa: BLE001 - probe must never raise
                out["error"] = f"через хоп: {exc}"
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
            return out

        try:
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=6) as pool:
                results = list(pool.map(_probe, hops))
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc), "hops": hops, "alive": 0, "total": len(hops)}

        # A hop that currently carries the tunnel cannot be probed *through*
        # the tunnel (it would be chained onto itself and always time out).
        via = str((self.exit_info or {}).get("via") or "")
        via_host = via.split("://", 1)[1] if "://" in via else ""
        if via_host:
            for item in results:
                if str(item.get("endpoint") or "") == via_host:
                    item["ok"] = True
                    item["latency_ms"] = None
                    item["note"] = "используется сейчас"
                    item["error"] = ""

        alive = sum(1 for item in results if item.get("ok"))
        payload = {
            "ok": True,
            "checked_at": time.strftime("%H:%M:%S"),
            "total": len(results),
            "alive": alive,
            "hops": results,
        }
        self._append_event({
            "ts": payload["checked_at"],
            "tag": "[hops]",
            "text": f"Проверка доступности: {alive}/{len(results)} хопов отвечают",
            "tone": "ok" if alive else "err",
        })
        self._broadcast("hops_check", payload)
        return payload

    def action_hops_refresh_all(self) -> bool:
        """Re-fetch the hop list from all sources and probe every hop afterwards."""
        def _task() -> None:
            hops_file = _current_paths()["HOPS_FILE"]
            before = 0
            try:
                before = sum(
                    1 for raw in hops_file.read_text(encoding="utf-8", errors="ignore").splitlines()
                    if re.sub(r"#.*$", "", raw).strip()
                )
            except OSError:
                pass
            self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[hops]",
                                "text": "Полное обновление WARP-хопов...", "tone": "info"})
            rot = self._ensure_rotator()
            refreshed = False
            try:
                refreshed = bool(rot.refresh_hops())
            except Exception as exc:  # noqa: BLE001
                self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[hops]",
                                    "text": f"Не удалось обновить хопы: {exc}", "tone": "err"})
            hops_now = self.get_hops()
            self._broadcast("hops", hops_now)
            after = int(hops_now.get("count") or 0)
            self._append_event({
                "ts": time.strftime("%H:%M:%S"),
                "tag": "[hops]",
                "text": (f"Список хопов обновлён: {after} записей"
                         + (f" (было {before})" if before != after else "")),
                "tone": "ok" if refreshed else "warn",
            })
            self.action_hops_check()

        return self._run_async(_task)

    def get_log_stream(self, stream: str, lines: int = 200) -> dict[str, Any]:
        clamped = max(1, min(1000, int(lines)))
        streams = _log_streams()
        safe_stream = stream if stream in streams else "rotator"
        if self.demo:
            sample = [
                "[13:03:55] === Shluz Desktop Controller v2.0 (mode=vless, net=PROXY) ===",
                "[13:03:55] [vless] Loading subscriptions & local profile store (read-only)...",
                "[13:04:00] [vless] Sweeping proxy nodes in parallel for opencode.ai reachability...",
                "[13:04:13] [init] Proxy pool + sing-box active (4 LIVE nodes ready, PROXY http://127.0.0.1:10808)",
                "[13:04:13] [vless 1/10] Switching to node-6720 (US East / Reality Edge)...",
                "[13:04:14] [probe 1/10] Checking OpenCode quota on 38.17.65.235 (loc=TR, colo=IST)...",
                "[13:04:52] [probe] 38.17.65.235 (loc=TR, colo=IST, via=node-6720) -> ok (200 OK)",
                "[13:04:52] [CHECK OK] Active mode=vless, exit=38.17.65.235 (loc=TR, colo=IST)",
            ]
            return {"stream": safe_stream, "path": f"logs/{safe_stream}.log", "lines": sample[-clamped:]}
        path = streams[safe_stream]
        if not path.is_file():
            return {"stream": safe_stream, "path": str(path), "lines": []}
        try:
            content = _tail_lines(path, max_lines=clamped)
            return {"stream": safe_stream, "path": str(path), "lines": content}
        except OSError as exc:
            return {"stream": safe_stream, "path": str(path), "lines": [f"Ошибка чтения: {exc}"]}

    def _run_async(self, fn: Any) -> bool:
        with self._lock:
            if self.busy:
                return False
            self._task_gen += 1
            my_gen = self._task_gen
            self._cancel_event.clear()
            self.busy = True
            self.error_message = ""
        self._broadcast("state", self.get_state())

        def _worker() -> None:
            with self._op_lock:
                try:
                    if self._cancel_event.is_set():
                        return
                    fn()
                except Exception as exc:
                    if self._cancel_event.is_set():
                        return
                    with self._lock:
                        if self._task_gen != my_gen:
                            return
                        self.status = "error"
                        self.error_message = str(exc)
                    self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[error]", "text": str(exc), "tone": "err"})
                    self.notify("Shluz — Ошибка", str(exc)[:120])
                finally:
                    with self._lock:
                        if self._task_gen == my_gen:
                            self.busy = False
                    self._broadcast("state", self.get_state())

        threading.Thread(target=_worker, daemon=True).start()
        return True

    def _set_exit_from_core(self, info: core.ExitInfo | None, *, label: str = "") -> None:
        with self._lock:
            if not info:
                self.exit_info = None
                return
            self.exit_info = {
                "ip": info.ip,
                "block": info.block,
                "colo": info.colo,
                "loc": info.loc,
                "warp": info.warp,
                "via": info.via,
                "label": label or info.via,
            }

    def action_rotate(self, node_tag: str | None = None, *, with_restart: bool = False) -> bool:
        def _task() -> None:
            if self.demo:
                target = None
                if node_tag:
                    with self._lock:
                        target = next((dict(n) for n in self._demo_nodes if n.get("tag") == node_tag), None)
                    if target is None:
                        with self._lock:
                            self.status = "error"
                            self.error_message = f"Узел {node_tag} не найден"
                        return

                with self._lock:
                    if node_tag:
                        self.mode = "vless"
                        self.active_mode = "vless"
                    elif self.mode == "auto" and self.status in ("idle", "error"):
                        self.active_mode = "warp"
                    self.status = "rotating"
                for i in range(1, 4):
                    with self._lock:
                        self.attempt = {"current": i, "max": 3}
                    self._broadcast("state", self.get_state())
                    time.sleep(0.15)

                if node_tag and target is not None:
                    ip = str(target.get("server") or "38.17.65.235")
                    cc = str(target.get("country") or "NL")
                    lat = int(target.get("latency") if isinstance(target.get("latency"), int) and target["latency"] > 0 else 95)
                    lbl = sanitize_node_name(str(target.get("name") or node_tag))
                    with self._lock:
                        self.exit_info = {
                            "ip": ip,
                            "block": ip,
                            "colo": cc,
                            "loc": cc,
                            "warp": "off",
                            "via": node_tag,
                            "label": lbl,
                        }
                        self.active_tag = node_tag
                        self.latency_ms = lat
                        self.settings["last_node_tag"] = node_tag
                        self.settings["last_mode"] = "vless"
                        _save_settings(dict(self.settings))
                elif self.active_mode == "warp":
                    with self._lock:
                        self.exit_info = {
                            "ip": "2a09:bac5:3fda:7eb::ca:1db",
                            "block": "2a09:bac5:3fda:7eb",
                            "colo": "BOM",
                            "loc": "IN",
                            "warp": "on",
                            "via": "http://20.235.56.94:8080",
                            "label": "WARP hop BOM",
                        }
                        self.active_tag = ""
                        self.latency_ms = 148
                        self.settings["last_mode"] = self.mode
                        _save_settings(dict(self.settings))
                else:
                    with self._lock:
                        demo_snap = list(self._demo_nodes)
                        cur_via = (self.exit_info or {}).get("via")
                    live_nodes = [n for n in demo_snap if n.get("live")] or demo_snap
                    pick_node = next((n for n in live_nodes if n["tag"] != cur_via), live_nodes[0])
                    pick = pick_node["tag"]
                    ip = str(pick_node.get("server") or "91.215.43.114")
                    cc = str(pick_node.get("country") or "NL")
                    lat = int(pick_node.get("latency") if isinstance(pick_node.get("latency"), int) and pick_node["latency"] > 0 else 87)
                    lbl = sanitize_node_name(str(pick_node.get("name") or pick))
                    with self._lock:
                        self.exit_info = {
                            "ip": ip,
                            "block": ip,
                            "colo": cc,
                            "loc": cc,
                            "warp": "off",
                            "via": pick,
                            "label": lbl,
                        }
                        self.active_tag = pick
                        self.latency_ms = lat
                        self.settings["last_node_tag"] = pick
                        self.settings["last_mode"] = self.mode
                        _save_settings(dict(self.settings))

                with self._lock:
                    self.status = "connected"
                    self.started_at = self.started_at or time.time()
                    self.quota = {
                        "status": "ok",
                        "detail": "200 OK",
                        "checked_at": time.strftime("%H:%M:%S"),
                        "free_limit_flag": False,
                    }
                    ev_ip = self.exit_info["ip"]
                    ev_loc = self.exit_info["loc"]
                self._append_event({
                    "ts": time.strftime("%H:%M:%S"),
                    "tag": "[CHECK OK]",
                    "text": f"{ev_ip} ({ev_loc}) -> 200 OK",
                    "tone": "ok",
                })
                return

            rot = self._ensure_rotator()
            with self._lock:
                rot.set_excluded_countries(self.settings.get("excluded_countries"))
                rot.max_tries = int(self.settings.get("max_tries", 15))

            entries: list[dict[str, Any]] = []
            target_entry: dict[str, Any] | None = None
            if node_tag:
                entries = self._load_combined_entries(include_excluded=True)
                target_entry = next(
                    (e for e in entries if (e.get("tag") or e.get("outbound", {}).get("tag")) == node_tag),
                    None,
                )
                if target_entry is None:
                    with self._lock:
                        self.status = "error"
                        self.error_message = f"Узел {node_tag} не найден"
                        err_msg = self.error_message
                    self.notify("Shluz — Узел не найден", err_msg)
                    return

            with self._lock:
                prev_status = self.status
                prev_rot_mode = rot.active_mode
                was_vless = (prev_rot_mode == "vless")
                if node_tag:
                    self.mode = "vless"
                    self.active_mode = "vless"
                    rot.requested_mode = "vless"
                    rot.active_mode = "vless"
                else:
                    rot.requested_mode = self.mode
                    if self.mode == "auto" and ("sing-box" not in rot.pm.procs or prev_status in ("idle", "error")):
                        rot.active_mode = "warp"
                        self.active_mode = "warp"
                    elif self.mode in ("warp", "vless"):
                        rot.active_mode = self.mode
                        self.active_mode = self.mode
                self.status = "rotating" if self.started_at else "connecting"
                self.attempt = {"current": 1, "max": rot.max_tries}
            self._broadcast("state", self.get_state())

            info: core.ExitInfo | None = None
            human_label = ""

            if node_tag and target_entry is not None:
                human_label = sanitize_node_name(str(target_entry.get("name") or node_tag))
                with self._lock:
                    self.active_tag = node_tag

                in_active = (
                    was_vless
                    and "sing-box" in rot.pm.procs
                    and any((e.get("tag") or e.get("outbound", {}).get("tag")) == node_tag for e in rot.vless_entries)
                )
                t0 = time.monotonic()
                if in_active:
                    code, _ = core.core_api_request("PUT", "/proxies/proxy", {"name": node_tag}, timeout=3.0)
                    if code in (200, 204):
                        core.drop_connections()
                        info = core.get_exit_info(require_warp=False, via=node_tag, timeout=8)
                    else:
                        in_active = False

                if not in_active:
                    self._close_traffic_stream()
                    if rot.boot_vless(target_tag=node_tag, skip_sweep=True, entries=entries):
                        code, _ = core.core_api_request("PUT", "/proxies/proxy", {"name": node_tag}, timeout=3.0)
                        if code in (200, 204):
                            core.drop_connections()
                            info = core.get_exit_info(require_warp=False, via=node_tag, timeout=8)
                with self._lock:
                    self.latency_ms = (core.measure_rtt_ms(use_tun=rot.use_tun) or max(1, int((time.monotonic() - t0) * 1000))) if info else None
            elif (
                prev_status in ("idle", "error")
                or rot.active_mode != prev_rot_mode
                or "sing-box" not in rot.pm.procs
            ):
                t0 = time.monotonic()
                info = rot.startup()
                with self._lock:
                    self.latency_ms = (core.measure_rtt_ms(use_tun=rot.use_tun) or max(1, int((time.monotonic() - t0) * 1000))) if info else None
            else:
                old_block = rot.current_exit.block if rot.current_exit else ""
                t0 = time.monotonic()
                info = rot.rotate_until_quota(old_block=old_block)
                with self._lock:
                    self.latency_ms = (core.measure_rtt_ms(use_tun=rot.use_tun) or max(1, int((time.monotonic() - t0) * 1000))) if info else None

            if node_tag and info is None:
                self._append_event({
                    "ts": time.strftime("%H:%M:%S"),
                    "tag": "[node]",
                    "text": f"Узел {node_tag} не ответил — подбираю другой выход",
                    "tone": "warn",
                })
                human_label = ""
                t1 = time.monotonic()
                info = rot.rotate_until_quota()
                with self._lock:
                    self.latency_ms = (core.measure_rtt_ms(use_tun=rot.use_tun)
                                       or max(1, int((time.monotonic() - t1) * 1000))) if info else None

            if info and core.dead_exit_until(info.block):
                self._append_event({
                    "ts": time.strftime("%H:%M:%S"),
                    "tag": "[quota]",
                    "text": f"Выход {info.ip} недавно исчерпал бесплатный лимит — подбираю другой",
                    "tone": "warn",
                })
                human_label = ""
                info = rot.rotate_until_quota(old_block=info.block)
                with self._lock:
                    self.latency_ms = core.measure_rtt_ms(use_tun=rot.use_tun) if info else None

            with self._lock:
                self.active_mode = rot.active_mode
            if self._cancel_event.is_set():
                return
            if info:
                rot.current_exit = info
                if rot.active_mode == "vless" and not human_label and info.via:
                    match = next(
                        (e for e in rot.vless_entries if (e.get("tag") or e.get("outbound", {}).get("tag")) == info.via),
                        None,
                    )
                    if match:
                        human_label = sanitize_node_name(str(match.get("name") or info.via))
                self._set_exit_from_core(info, label=human_label)
                q_kind, q_detail = getattr(rot, "last_quota", ("ok", "200 OK"))
                if q_kind in ("unknown", "cancelled"):
                    q_kind, q_detail = "ok", "200 OK"
                with self._lock:
                    if self._cancel_event.is_set():
                        return
                    self.active_tag = info.via if rot.active_mode == "vless" else ""
                    self.status = "connected"
                    self.started_at = self.started_at or time.time()
                    self.quota = {
                        "status": q_kind,
                        "detail": q_detail,
                        "checked_at": time.strftime("%H:%M:%S"),
                        "free_limit_flag": core.has_free_limit_banner(),
                    }
                    self.settings["last_mode"] = self.mode
                    if rot.active_mode == "vless" and info.via:
                        self.settings["last_node_tag"] = info.via
                    _save_settings(dict(self.settings))
                    auto_launch = bool(self.settings.get("auto_launch_app"))
                self.notify("Shluz подключён", f"{info.ip} ({info.loc} · {info.colo}) — {q_detail}")
                if with_restart or auto_launch:
                    core.clear_free_limit_banner()
                    core.stop_opencode_app(rot.cli_bin)
                    core.start_opencode_app(rot.app_bin, use_tun=rot.use_tun)
            else:
                if self._cancel_event.is_set():
                    return
                with self._lock:
                    self.status = "error"
                    self.error_message = "Не удалось подобрать рабочий выход с доступной квотой"
                    err_msg = self.error_message
                self.notify("Shluz — Нет рабочего выхода", err_msg)

        return self._run_async(_task)

    def action_launch_opencode(self) -> dict[str, Any]:
        if self.demo:
            self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[app]", "text": "Запуск OpenCode Desktop через прокси :10808", "tone": "accent"})
            return {"ok": True}
        rot = self._ensure_rotator()
        if not rot.app_bin:
            return {"ok": False, "error": "OpenCode Desktop не найден"}
        core.start_opencode_app(rot.app_bin, use_tun=self.use_tun)
        self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[app]", "text": f"Запущен {rot.app_bin.name}", "tone": "ok"})
        return {"ok": True}

    def action_check(self) -> bool:
        def _task() -> None:
            if self.demo:
                time.sleep(0.25)
                with self._lock:
                    self.quota["checked_at"] = time.strftime("%H:%M:%S")
                    ip_s = (self.exit_info or {}).get("ip", "")
                    detail_s = self.quota["detail"]
                    tone = "ok" if self.quota["status"] in ("ok", "capacity") else "err"
                self._append_event({"ts": self.quota["checked_at"], "tag": "[probe]", "text": f"{ip_s} -> {detail_s}", "tone": tone})
                return

            rot = self._ensure_rotator()
            t0 = time.monotonic()
            q_state, q_detail = core.test_quota(rot.cli_bin, use_tun=rot.use_tun, timeout_sec=45.0)
            rot.last_quota = (q_state, q_detail)
            with self._lock:
                self.latency_ms = core.measure_rtt_ms(use_tun=rot.use_tun) or max(1, int((time.monotonic() - t0) * 1000))
                self.quota = {
                    "status": q_state,
                    "detail": q_detail,
                    "checked_at": time.strftime("%H:%M:%S"),
                    "free_limit_flag": core.has_free_limit_banner(),
                }
                has_exit = bool(self.exit_info)
                if q_state in ("quota", "abuse", "limit"):
                    self.status = "quota-exhausted"
                elif q_state == "error":
                    self.status = "error"
                    self.error_message = q_detail
                elif q_state in ("ok", "capacity") and has_exit:
                    self.status = "connected"

            if q_state in ("quota", "abuse", "limit"):
                title = "Shluz — IP отклонен шлюзом" if q_state == "abuse" else "Shluz — Лимит квоты"
                self.notify(title, "Нажмите R для смены выходного IP")
            elif q_state == "error":
                self.notify("Shluz — Ошибка проверки", q_detail[:120])
            elif q_state == "capacity":
                self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[probe]", "text": f"Временная нагрузка модели: {q_detail}", "tone": "accent"})

        return self._run_async(_task)

    def action_mode(self, new_mode: str | None = None, tun: bool | None = None) -> dict[str, Any]:
        if tun is not None:
            if tun and not self.demo and not core.IS_WINDOWS and hasattr(os, "geteuid") and os.geteuid() != 0:
                data_dir = shlex.quote(str(_current_paths()["DATA_DIR"]))
                disp = shlex.quote(os.environ.get("DISPLAY", ""))
                wayland = shlex.quote(os.environ.get("WAYLAND_DISPLAY", ""))
                script = shlex.quote(str(ROOT_DIR / "shluz.sh"))
                return {
                    "ok": False,
                    "requires_pkexec": True,
                    "command": f"pkexec env SHLUZ_DATA_DIR={data_dir} DISPLAY={disp} WAYLAND_DISPLAY={wayland} {script} --tun",
                }

        with self._lock:
            running = bool(not self.demo and self.rotator and "sing-box" in self.rotator.pm.procs)
            if running and self.busy:
                return {"ok": False, "busy": True}
            if tun is not None:
                self.use_tun = bool(tun)
            if new_mode in ("auto", "warp", "vless"):
                self.mode = new_mode
                if new_mode in ("warp", "vless"):
                    self.active_mode = new_mode
                elif not self.rotator or "sing-box" not in self.rotator.pm.procs or self.status in ("idle", "error"):
                    self.active_mode = "warp"

        if self.demo:
            with self._lock:
                if self.active_mode == "warp":
                    self.exit_info = {
                        "ip": "2a09:bac5:3fda:7eb::ca:1db",
                        "block": "2a09:bac5:3fda:7eb",
                        "colo": "BOM",
                        "loc": "IN",
                        "warp": "on",
                        "via": "http://20.235.56.94:8080",
                        "label": "WARP hop BOM",
                    }
                    self.active_tag = ""
                    self.latency_ms = 148
                else:
                    self.exit_info = {
                        "ip": "38.17.65.235",
                        "block": "38.17.65.235",
                        "colo": "IST",
                        "loc": "TR",
                        "warp": "off",
                        "via": "node-6720",
                        "label": "US East · Reality Edge",
                    }
                    self.active_tag = "node-6720"
                    self.latency_ms = 114
                mode_lbl = self.mode.upper()
            self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[mode]", "text": f"Режим переключён на {mode_lbl}", "tone": "accent"})
            self._broadcast("state", self.get_state())
            return {"ok": True}

        with self._lock:
            running = bool(self.rotator and "sing-box" in self.rotator.pm.procs)
        if running:
            if not self.action_rotate():
                return {"ok": False, "busy": True}
        else:
            self._broadcast("state", self.get_state())
        return {"ok": True}

    def action_refresh(self, target: str = "auto") -> bool:
        def _task() -> None:
            if self.demo:
                time.sleep(0.25)
                self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[refresh]", "text": "Список узлов обновлён", "tone": "ok"})
                self._broadcast("nodes", self.get_nodes())
                return
            rot = self._ensure_rotator()
            if target == "hops" or (target == "auto" and self.active_mode == "warp"):
                rot.refresh_hops()
            else:
                subscriptions.refresh_all_subscriptions(excluded_countries=[])
                self._invalidate_entries_cache()
                rot.vless_entries = self._load_combined_entries()
                if "sing-box" in rot.pm.procs and rot.active_mode == "vless":
                    rot.vless_entries = rot._sweep_live_vless(rot.vless_entries)
                    subscriptions.update_cached_nodes_health(rot.vless_entries)
                self._broadcast("subscriptions", self.get_subscriptions())
                self._broadcast("nodes", self.get_nodes())

        return self._run_async(_task)

    def action_clear_limit(self) -> dict[str, Any]:
        if self.demo:
            with self._lock:
                self.quota["free_limit_flag"] = False
                if self.status == "quota-exhausted":
                    self.status = "connected"
                    self.quota["status"] = "ok"
                    self.quota["detail"] = "200 OK"
            self._broadcast("state", self.get_state())
            return {"ok": True, "cleared": True}
        cleared = core.clear_free_limit_banner()
        with self._lock:
            self.quota["free_limit_flag"] = core.has_free_limit_banner()
        self._broadcast("state", self.get_state())
        return {"ok": True, "cleared": cleared}

    def action_stop(self) -> None:
        with self._lock:
            was_connecting = self.status in ("connecting", "rotating") or self.busy
            self._task_gen += 1
            self._cancel_event.set()
            self.status = "idle"
            self.busy = False
            self.error_message = ""
            self.started_at = None
            self.exit_info = None
            self.active_tag = ""
            self.latency_ms = None
            rot = self.rotator
            if self.mode == "auto":
                self.active_mode = "warp"
                if rot:
                    rot.active_mode = "warp"
        self._broadcast("state", self.get_state())
        if rot:
            rot.cancel()
        self._close_traffic_stream()
        msg = "Подключение отменено" if was_connecting else "Туннель остановлен"
        self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[fin]", "text": msg, "tone": "muted"})
        self._broadcast("state", self.get_state())

    def shutdown(self) -> None:
        self._stop_telemetry.set()
        self.action_stop()


class ShluzHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, server_address: tuple[str, int], controller: ShluzController, token: str) -> None:
        self.controller = controller
        self.token = token
        super().__init__(server_address, ShluzRequestHandler)


class ShluzRequestHandler(BaseHTTPRequestHandler):
    server: ShluzHTTPServer

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _authorized(self) -> bool:
        auth = self.headers.get("Authorization", "")
        if auth == f"Bearer {self.server.token}":
            return True
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        return qs.get("token", [""])[0] == self.server.token

    def _send_json(self, data: Any, status: int = 200) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self, *, max_bytes: int = MAX_BODY_DEFAULT) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None or raw_len.strip() == "":
            return {}
        try:
            length = int(raw_len.strip())
        except ValueError as exc:
            raise _HttpError(400, "Invalid Content-Length") from exc
        if length < 0:
            raise _HttpError(400, "Invalid Content-Length")
        if length == 0:
            return {}
        if length > max_bytes:
            raise _HttpError(413, "Payload too large")

        raw_bytes = self.rfile.read(length)
        if len(raw_bytes) < length:
            raise _HttpError(400, "Incomplete request body")
        try:
            decoded = raw_bytes.decode("utf-8")
            parsed = json.loads(decoded)
        except Exception as exc:
            raise _HttpError(400, "Invalid JSON body") from exc
        if not isinstance(parsed, dict):
            raise _HttpError(400, "JSON body must be an object")
        return parsed

    def _serve_static(self, rel_path: str) -> None:
        rel = urllib.parse.unquote(rel_path).lstrip("/") or "index.html"
        dist_root = UI_DIST_DIR.resolve()
        target = (dist_root / rel).resolve()
        if not target.is_relative_to(dist_root) or not target.is_file():
            target = dist_root / "index.html"
        if not target.is_file():
            self._send_json({"error": "UI dist not built. Run npm run build in app/ui/"}, status=503)
            return

        if target.name == "index.html":
            html = target.read_text(encoding="utf-8")
            meta = f'<meta name="shluz-token" content="{self.server.token}" />'
            html = html.replace("</head>", f"  {meta}\n</head>", 1)
            raw = html.encode("utf-8")
            ctype = "text/html; charset=utf-8"
        else:
            raw = target.read_bytes()
            ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"

        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-cache" if target.name == "index.html" else "public, max-age=3600")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        try:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if not path.startswith("/api/"):
                self._serve_static(path)
                return
            if not self._authorized():
                self._send_json({"error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
                return

            ctrl = self.server.controller
            if path == "/api/state":
                self._send_json(ctrl.get_state())
            elif path == "/api/metrics":
                self._send_json(ctrl.get_metrics())
            elif path == "/api/nodes":
                self._send_json(ctrl.get_nodes())
            elif path == "/api/subscriptions":
                self._send_json(ctrl.get_subscriptions())
            elif path == "/api/backup/export":
                self._send_json(ctrl.export_backup())
            elif path == "/api/hops":
                self._send_json(ctrl.get_hops())
            elif path == "/api/logs":
                qs = urllib.parse.parse_qs(parsed.query)
                stream = qs.get("stream", ["rotator"])[0]
                if stream not in _log_streams():
                    self._send_json({"ok": False, "error": "Invalid log stream"}, status=400)
                    return
                try:
                    lines = int(qs.get("lines", ["200"])[0])
                except ValueError:
                    lines = 200
                self._send_json(ctrl.get_log_stream(stream, lines=lines))
            elif path == "/api/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                q = ctrl.subscribe()
                try:
                    init_chunks = (
                        "retry: 2000\n\n"
                        f"event: state\ndata: {json.dumps(ctrl.get_state(), ensure_ascii=False)}\n\n"
                        f"event: metrics\ndata: {json.dumps(ctrl.get_metrics(), ensure_ascii=False)}\n\n"
                        f"event: nodes\ndata: {json.dumps(ctrl.get_nodes(), ensure_ascii=False)}\n\n"
                        f"event: subscriptions\ndata: {json.dumps(ctrl.get_subscriptions(), ensure_ascii=False)}\n\n"
                    )
                    self.wfile.write(init_chunks.encode("utf-8"))
                    self.wfile.flush()
                    while True:
                        try:
                            chunk = q.get(timeout=15.0)
                        except queue.Empty:
                            chunk = ": ping\n\n"
                        if chunk is None:
                            break
                        self.wfile.write(chunk.encode("utf-8"))
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    ctrl.unsubscribe(q)
                    self.close_connection = True
                return
            else:
                self._send_json({"error": "Not found"}, status=404)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            try:
                self._send_json({"ok": False, "error": f"Internal server error: {exc}"}, status=500)
            except Exception:
                pass

    def do_POST(self) -> None:
        try:
            parsed = urllib.parse.urlparse(self.path)
            if not self._authorized():
                self._send_json({"error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
                return

            path = parsed.path
            max_b = MAX_BODY_IMPORT if path in ("/api/subscriptions", "/api/backup/import") else MAX_BODY_DEFAULT
            try:
                body = self._read_json_body(max_bytes=max_b)
            except _HttpError as exc:
                self._send_json({"ok": False, "error": exc.message}, status=exc.status)
                return

            ctrl = self.server.controller

            if path == "/api/rotate":
                node_tag = body.get("nodeTag")
                if node_tag is not None and not isinstance(node_tag, str):
                    self._send_json({"ok": False, "error": "Invalid nodeTag"}, status=400)
                    return
                clean_tag = node_tag.strip() if isinstance(node_tag, str) and node_tag.strip() else None
                started = ctrl.action_rotate(node_tag=clean_tag, with_restart=False)
                self._send_json({"ok": started, "busy": not started})
            elif path == "/api/restart":
                started = ctrl.action_rotate(with_restart=True)
                self._send_json({"ok": started, "busy": not started})
            elif path == "/api/launch-opencode":
                self._send_json(ctrl.action_launch_opencode())
            elif path == "/api/check":
                started = ctrl.action_check()
                self._send_json({"ok": started, "busy": not started})
            elif path == "/api/mode":
                req_mode = body.get("mode")
                if "mode" in body and req_mode is not None and req_mode not in ("auto", "warp", "vless"):
                    self._send_json({"ok": False, "error": "Некорректный режим"}, status=400)
                    return
                req_tun = body.get("tun")
                if "tun" in body and req_tun is not None and not isinstance(req_tun, bool):
                    self._send_json({"ok": False, "error": "Поле tun должно быть bool"}, status=400)
                    return
                res = ctrl.action_mode(new_mode=req_mode, tun=req_tun)
                self._send_json(res)
            elif path == "/api/refresh":
                target = body.get("target")
                if target is not None and not isinstance(target, str):
                    self._send_json({"ok": False, "error": "Поле target должно быть строкой"}, status=400)
                    return
                started = ctrl.action_refresh(target=(target or "auto"))
                self._send_json({"ok": started, "busy": not started})
            elif path == "/api/clear-limit":
                self._send_json(ctrl.action_clear_limit())
            elif path == "/api/window":
                act = body.get("action")
                if act is not None and not isinstance(act, str):
                    self._send_json({"ok": False, "error": "Поле action должно быть строкой"}, status=400)
                    return
                if ctrl.window_action_handler and act:
                    ctrl.window_action_handler(act)
                    self._send_json({"ok": True})
                else:
                    self._send_json({"ok": False})
            elif path == "/api/settings":
                status, payload = self._apply_settings(ctrl, body)
                self._send_json(payload, status=status)
            elif path == "/api/stop":
                ctrl.action_stop()
                self._send_json({"ok": True})
            elif path == "/api/subscriptions":
                raw_ch = body.get("check_health", False)
                if "check_health" in body and raw_ch is not None and not isinstance(raw_ch, bool):
                    self._send_json({"ok": False, "error": "Поле check_health должно быть bool"}, status=400)
                    return
                status, payload = ctrl.action_add_subscription(
                    name=body.get("name"),
                    url=body.get("url"),
                    raw_content=body.get("raw_content"),
                    check_health=bool(raw_ch) if raw_ch is not None else False,
                )
                self._send_json(payload, status=status)
            elif path == "/api/subscriptions/refresh-all":
                self._send_json(ctrl.action_refresh_all_subscriptions())
            elif path.startswith("/api/subscriptions/") and path.endswith("/refresh"):
                sub_id = urllib.parse.unquote(path[len("/api/subscriptions/") : -len("/refresh")].strip("/"))
                raw_ch = body.get("check_health", False)
                if "check_health" in body and raw_ch is not None and not isinstance(raw_ch, bool):
                    self._send_json({"ok": False, "error": "Поле check_health должно быть bool"}, status=400)
                    return
                status, payload = ctrl.action_refresh_subscription(
                    sub_id, check_health=bool(raw_ch) if raw_ch is not None else False
                )
                self._send_json(payload, status=status)
            elif path == "/api/hops/check":
                self._send_json(ctrl.action_hops_check())
            elif path == "/api/hops/refresh-all":
                started = ctrl.action_hops_refresh_all()
                self._send_json({"ok": started, "busy": not started})
            elif path == "/api/nodes/check":
                sub_id = body.get("sub_id")
                if sub_id is not None and not isinstance(sub_id, str):
                    self._send_json({"ok": False, "error": "Поле sub_id должно быть строкой"}, status=400)
                    return
                tags = body.get("tags")
                if tags is not None and not isinstance(tags, list):
                    self._send_json({"ok": False, "error": "Поле tags должно быть списком"}, status=400)
                    return
                res = ctrl.action_check_nodes(
                    sub_id=sub_id if isinstance(sub_id, str) and sub_id else None,
                    tags=[str(t) for t in tags] if isinstance(tags, list) else None,
                )
                self._send_json(res)
            elif path == "/api/nodes/connect-fastest":
                sub_id = body.get("sub_id")
                if sub_id is not None and not isinstance(sub_id, str):
                    self._send_json({"ok": False, "error": "Поле sub_id должно быть строкой"}, status=400)
                    return
                res = ctrl.action_connect_fastest(
                    sub_id=sub_id if isinstance(sub_id, str) and sub_id else None
                )
                self._send_json(res)
            elif path.startswith("/api/nodes/") and path.endswith("/favorite"):
                tag = urllib.parse.unquote(path[len("/api/nodes/") : -len("/favorite")].strip("/"))
                fav = body.get("favorite") if "favorite" in body else None
                status, payload = ctrl.action_toggle_favorite(tag, fav)
                self._send_json(payload, status=status)
            elif path == "/api/backup/import":
                status, payload = ctrl.import_backup(body)
                self._send_json(payload, status=status)
            else:
                self._send_json({"error": "Not found"}, status=404)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            try:
                self._send_json({"ok": False, "error": f"Internal server error: {exc}"}, status=500)
            except Exception:
                pass

    def do_PATCH(self) -> None:
        try:
            parsed = urllib.parse.urlparse(self.path)
            if not self._authorized():
                self._send_json({"error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
                return

            try:
                body = self._read_json_body(max_bytes=MAX_BODY_DEFAULT)
            except _HttpError as exc:
                self._send_json({"ok": False, "error": exc.message}, status=exc.status)
                return

            path = parsed.path
            if path.startswith("/api/subscriptions/"):
                sub_id = urllib.parse.unquote(path[len("/api/subscriptions/") :].strip("/"))
                if not sub_id or "/" in sub_id:
                    self._send_json({"error": "Not found"}, status=404)
                    return
                status, payload = self.server.controller.action_update_subscription(sub_id, body)
                self._send_json(payload, status=status)
                return

            self._send_json({"error": "Not found"}, status=404)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            try:
                self._send_json({"ok": False, "error": f"Internal server error: {exc}"}, status=500)
            except Exception:
                pass

    def do_DELETE(self) -> None:
        try:
            parsed = urllib.parse.urlparse(self.path)
            if not self._authorized():
                self._send_json({"error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
                return

            path = parsed.path
            if path.startswith("/api/subscriptions/"):
                sub_id = urllib.parse.unquote(path[len("/api/subscriptions/") :].strip("/"))
                if not sub_id or "/" in sub_id:
                    self._send_json({"error": "Not found"}, status=404)
                    return
                status, payload = self.server.controller.action_delete_subscription(sub_id)
                self._send_json(payload, status=status)
                return

            self._send_json({"error": "Not found"}, status=404)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            try:
                self._send_json({"ok": False, "error": f"Internal server error: {exc}"}, status=500)
            except Exception:
                pass

    @staticmethod
    def _apply_settings(ctrl: ShluzController, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if "max_tries" in body:
            val = body["max_tries"]
            if isinstance(val, bool) or not isinstance(val, int) or not (1 <= val <= 50):
                return 400, {"ok": False, "error": "max_tries должен быть целым числом от 1 до 50"}

        for key in ("auto_launch_app", "minimize_to_tray", "notifications", "auto_connect", "auto_reset_quota", "auto_refresh_hops"):
            if key in body and not isinstance(body[key], bool):
                return 400, {"ok": False, "error": f"{key} должен быть логическим значением"}

        for key, lo, hi in (("max_nodes", 100, 20000), ("hop_refresh_minutes", 10, 1440), ("quota_recheck_minutes", 0, 1440)):
            if key in body:
                val = body[key]
                if isinstance(val, bool) or not isinstance(val, int) or not (lo <= val <= hi):
                    return 400, {"ok": False, "error": f"{key} должен быть целым числом от {lo} до {hi}"}

        if "autostart" in body and not isinstance(body["autostart"], bool):
            return 400, {"ok": False, "error": "autostart должен быть логическим значением"}

        if "last_mode" in body and body["last_mode"] not in ("auto", "warp", "vless"):
            return 400, {"ok": False, "error": "last_mode должен быть auto, warp или vless"}

        if "last_node_tag" in body and not isinstance(body["last_node_tag"], str):
            return 400, {"ok": False, "error": "last_node_tag должен быть строкой"}

        if "excluded_countries" in body and not isinstance(body["excluded_countries"], list):
            return 400, {"ok": False, "error": "excluded_countries должен быть списком"}

        autostart_val = _sync_autostart(body["autostart"]) if "autostart" in body else None

        excluded_changed = False
        with ctrl._lock:
            if "max_tries" in body:
                ctrl.settings["max_tries"] = body["max_tries"]
            for key in ("auto_launch_app", "minimize_to_tray", "notifications", "auto_connect", "auto_reset_quota", "auto_refresh_hops"):
                if key in body:
                    ctrl.settings[key] = body[key]
            for key in ("max_nodes", "hop_refresh_minutes", "quota_recheck_minutes"):
                if key in body:
                    ctrl.settings[key] = body[key]
            if "max_nodes" in body:
                ctrl._invalidate_entries_cache()
            if autostart_val is not None:
                ctrl.settings["autostart"] = autostart_val
            if "last_mode" in body:
                ctrl.settings["last_mode"] = body["last_mode"]
            if "last_node_tag" in body:
                ctrl.settings["last_node_tag"] = body["last_node_tag"].strip()
            if "excluded_countries" in body:
                ctrl.settings["excluded_countries"] = _normalize_countries(body["excluded_countries"])
                if ctrl.rotator is not None:
                    ctrl.rotator.set_excluded_countries(ctrl.settings["excluded_countries"])
                excluded_changed = True

            _save_settings(dict(ctrl.settings))
            settings_snap = dict(ctrl.settings)

        ctrl._broadcast("state", ctrl.get_state())
        if excluded_changed or "max_nodes" in body:
            ctrl._broadcast("nodes", ctrl.get_nodes())
        return 200, {"ok": True, "settings": settings_snap}


def start_server(*, port: int = 0, demo: bool = False, native_window: bool = False) -> tuple[ShluzHTTPServer, str, str]:
    token = secrets.token_urlsafe(24)
    ctrl = ShluzController(demo=demo, native_window=native_window)
    httpd = ShluzHTTPServer(("127.0.0.1", port), ctrl, token)
    bound_port = httpd.server_address[1]
    url = f"http://127.0.0.1:{bound_port}/"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, url, token


def main() -> int:
    ap = argparse.ArgumentParser(description="Shluz local API & UI server")
    ap.add_argument("--port", type=int, default=0, help="Bind port on 127.0.0.1 (0 = ephemeral)")
    ap.add_argument("--demo", action="store_true", help="Run with read-only sample telemetry")
    args = ap.parse_args()

    httpd, url, _ = start_server(port=args.port, demo=args.demo, native_window=False)
    print(f"Shluz server listening on {url}", flush=True)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        httpd.controller.shutdown()
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
