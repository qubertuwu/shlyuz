#!/usr/bin/env python3
"""Шлюз (shlyuz) — Local HTTP + SSE bridge over OpenCode-WARP-Linux (warp/run.py).

Binds strictly to 127.0.0.1 on an ephemeral port with a per-session bearer token,
serves the built React UI from app/ui/dist/, and bridges REST + SSE commands to
Rotator / ProcessManager / throne_vless / refresh_hops without external Python deps.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import queue
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
WARP_DIR = ROOT_DIR / "warp"
UI_DIST_DIR = APP_DIR / "ui" / "dist"
SETTINGS_FILE = WARP_DIR / "configs" / "shlyuz-settings.json"

sys.path.insert(0, str(WARP_DIR))
sys.path.insert(0, str(WARP_DIR / "scripts"))

import run as core  # noqa: E402
import throne_vless  # noqa: E402

# Strip emojis, regional indicator flags, variation selectors, and decorative pictographs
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

LOG_STREAMS: dict[str, Path] = {
    "rotator": core.LOGS_DIR / "rotator.log",
    "sing-box": core.LOGS_DIR / "sing-box.log",
    "usque": core.LOGS_DIR / "usque.log",
    "warp-relay": core.LOGS_DIR / "warp-relay.log",
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "max_tries": 15,
    "auto_launch_app": False,
    "excluded_countries": ["RU", "BY", "CN", "IR", "SY"],
}


def sanitize_node_name(raw: str) -> str:
    cleaned = _EMOJI_RE.sub("", raw or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -|•·")
    return cleaned or "Unnamed node"


def _load_settings() -> dict[str, Any]:
    cfg = dict(DEFAULT_SETTINGS)
    if SETTINGS_FILE.is_file():
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    return cfg


def _save_settings(cfg: dict[str, Any]) -> None:
    try:
        core._write_text_owned(SETTINGS_FILE, json.dumps(cfg, indent=2, ensure_ascii=False))
    except OSError:
        pass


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


class ShlyuzController:
    """Thread-safe controller wrapping core.Rotator with SSE event broadcasting."""

    def __init__(self, *, demo: bool = False) -> None:
        self.demo = demo
        self.settings = _load_settings()
        self.mode: str = "auto"  # auto | warp | vless
        self.active_mode: str = "vless" if demo else "warp"
        self.use_tun: bool = False
        self.status: str = "connected" if demo else "idle"
        self.attempt: dict[str, int] = {"current": 0, "max": int(self.settings["max_tries"])}
        self.error_message: str = ""
        self.busy: bool = False
        self.started_at: float | None = time.time() - 872 if demo else None
        self.latency_ms: int | None = 142 if demo else None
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
                "label": "US East / Reality Edge",
            }
            if demo
            else None
        )

        self.rotator: core.Rotator | None = None
        self._lock = threading.Lock()
        self._op_lock = threading.Lock()
        self._subscribers: list[queue.Queue[str]] = []
        self._recent_events: list[dict[str, str]] = []
        self._orig_log = core.log
        self._hook_logging()
        self._seed_recent_logs()

    def _hook_logging(self) -> None:
        orig = self._orig_log

        def _wrapped(msg: str, color: str = "gray") -> None:
            orig(msg, color=color)
            parsed = _parse_log_line(f"[{time.strftime('%H:%M:%S')}] {msg}")
            m = _STEP_RE.search(msg)
            if m:
                self.attempt = {"current": int(m.group(1)), "max": int(m.group(2))}
                self._broadcast("state", self.get_state())
            self._append_event(parsed)

        core.log = _wrapped  # type: ignore[assignment]

    def _seed_recent_logs(self) -> None:
        if self.demo:
            self._recent_events = [
                {"ts": "11:45:52", "tag": "[CHECK OK]", "tone": "ok", "text": "vless 38.17.65.235 (TR / IST) -> 200 OK"},
                {"ts": "11:45:14", "tag": "[probe 1/10]", "tone": "muted", "text": "Checking OpenCode quota via node-6720"},
                {"ts": "11:45:13", "tag": "[vless 1/10]", "tone": "accent", "text": "Switching to node-6720 (US East / Reality Edge)"},
                {"ts": "11:45:13", "tag": "[init]", "tone": "muted", "text": "VLESS + sing-box active (3 LIVE nodes ready)"},
                {"ts": "11:45:00", "tag": "[vless]", "tone": "muted", "text": "Sweeping 116 nodes in parallel for opencode.ai reachability"},
                {"ts": "11:44:55", "tag": "[vless]", "tone": "muted", "text": "Loading VLESS/Reality profiles from local profile store (read-only)"},
            ]
            return
        log_path = LOG_STREAMS["rotator"]
        if log_path.is_file():
            try:
                lines = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()[-12:]
                self._recent_events = [_parse_log_line(ln) for ln in reversed(lines) if ln.strip()]
            except OSError:
                pass

    def _append_event(self, entry: dict[str, str]) -> None:
        with self._lock:
            self._recent_events.insert(0, entry)
            self._recent_events = self._recent_events[:60]
        self._broadcast("log", entry)

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=128)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _broadcast(self, event_name: str, payload: Any) -> None:
        msg = f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        with self._lock:
            dead: list[queue.Queue[str]] = []
            for q in self._subscribers:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._subscribers.remove(q)

    def _ensure_rotator(self) -> core.Rotator:
        if self.rotator is None:
            self.rotator = core.Rotator(
                mode=self.mode,
                use_tun=self.use_tun,
                max_tries=int(self.settings.get("max_tries", 15)),
                check_quota=True,
            )
        return self.rotator

    def _paths_status(self) -> dict[str, dict[str, Any]]:
        if self.demo:
            return {
                "opencode_app": {"path": "~/.local/bin/opencode-desktop-linux-x86_64.AppImage", "exists": True},
                "opencode_cli": {"path": "~/.config/ai.opencode.desktop/cli/opencode-cli", "exists": True},
                "throne_db": {"path": "~/.config/<client>/config/profiles.db", "exists": True},
                "drafts_db": {"path": "~/.config/ai.opencode.desktop/drafts.sqlite", "exists": True},
                "sing_box": {"path": "~/.local/share/shlyuz/warp/bin/sing-box", "exists": True},
                "usque": {"path": "~/.local/share/shlyuz/warp/bin/usque", "exists": True},
            }
        app_bin = core.find_opencode_app()
        cli_bin = core.find_opencode_cli()
        return {
            "opencode_app": {
                "path": str(app_bin or core.OPENCODE_APP_CANDIDATES[0]),
                "exists": bool(app_bin),
            },
            "opencode_cli": {
                "path": str(cli_bin or (core.REAL_HOME / ".config" / "ai.opencode.desktop" / "cli")),
                "exists": bool(cli_bin),
            },
            "throne_db": {
                "path": str(core.THRONE_DB),
                "exists": core.THRONE_DB.is_file(),
            },
            "drafts_db": {
                "path": str(core.DRAFTS_DB),
                "exists": core.DRAFTS_DB.is_file(),
            },
            "sing_box": {
                "path": str(core.SING_BOX_BIN),
                "exists": core.SING_BOX_BIN.is_file(),
            },
            "usque": {
                "path": str(core.USQUE_BIN),
                "exists": core.USQUE_BIN.is_file(),
            },
        }

    def get_state(self) -> dict[str, Any]:
        uptime = int(time.time() - self.started_at) if self.started_at and self.status != "idle" else 0
        return {
            "demo": self.demo,
            "mode": self.mode,
            "active_mode": self.active_mode,
            "use_tun": self.use_tun,
            "is_root": (not core.IS_WINDOWS) and hasattr(os, "geteuid") and os.geteuid() == 0,
            "status": self.status,
            "busy": self.busy,
            "attempt": self.attempt,
            "error": self.error_message,
            "uptime_sec": uptime,
            "latency_ms": self.latency_ms,
            "exit": self.exit_info,
            "quota": {
                **self.quota,
                "free_limit_flag": self.quota["free_limit_flag"] if self.demo else core.has_free_limit_banner(),
            },
            "proxy_port": core.PROXY_PORT,
            "clash_port": 9091,
            "settings": self.settings,
            "paths": self._paths_status(),
            "recent_events": self._recent_events[:12],
        }

    def get_nodes(self) -> dict[str, Any]:
        if self.demo:
            return {
                "source": "local profile store",
                "available": True,
                "total": 116,
                "live_count": 3,
                "active_tag": (self.exit_info or {}).get("via", "node-6720"),
                "nodes": [
                    {"tag": "node-6720", "name": "US East / Reality Edge", "country": "US", "proto": "vless / reality", "server": "38.17.65.235:443", "latency": 142, "live": True},
                    {"tag": "node-5900", "name": "Netherlands / AMS Edge", "country": "NL", "proto": "vless / reality", "server": "91.215.43.114:443", "latency": 87, "live": True},
                    {"tag": "node-439", "name": "Japan / NRT Transit", "country": "JP", "proto": "vless / tls", "server": "158.101.158.101:443", "latency": 118, "live": True},
                    {"tag": "node-5899", "name": "Netherlands / Standby", "country": "NL", "proto": "vless / ws", "server": "91.215.43.114:443", "latency": -1, "live": False},
                    {"tag": "node-2948", "name": "Poland / WAW #1", "country": "PL", "proto": "vless / reality", "server": "185.203.11.42:443", "latency": -1, "live": False},
                ],
            }

        if not core.THRONE_DB.is_file():
            return {
                "source": str(core.THRONE_DB),
                "available": False,
                "total": 0,
                "live_count": 0,
                "active_tag": "",
                "nodes": [],
            }

        entries: list[dict[str, Any]] = []
        if self.rotator and self.rotator.vless_entries:
            entries = self.rotator.vless_entries
        else:
            try:
                entries = throne_vless.load_throne_outbounds(core.THRONE_DB, limit=120)
            except Exception:
                entries = []

        active_tag = (self.exit_info or {}).get("via", "")
        nodes: list[dict[str, Any]] = []
        live_count = 0
        for e in entries:
            out = e.get("outbound") or {}
            tls = out.get("tls") or {}
            transport = out.get("transport") or {}
            proto_parts = [str(e.get("type") or out.get("type") or "vless")]
            if tls.get("reality"):
                proto_parts.append("reality")
            elif tls.get("enabled"):
                proto_parts.append("tls")
            if transport.get("type"):
                proto_parts.append(str(transport["type"]))
            lat = int(e.get("latency") or -1)
            is_live = lat > 0
            if is_live:
                live_count += 1
            cc = str(e.get("country") or "").upper()
            if not cc:
                m = _ISO_CC_RE.search(sanitize_node_name(str(e.get("name") or "")))
                cc = m.group(1) if m else "--"
            nodes.append({
                "tag": str(e.get("tag") or out.get("tag") or ""),
                "name": sanitize_node_name(str(e.get("name") or "")),
                "country": cc,
                "proto": " / ".join(proto_parts),
                "server": f"{out.get('server', '')}:{out.get('server_port', '')}",
                "latency": lat,
                "live": is_live,
            })

        return {
            "source": str(core.THRONE_DB),
            "available": True,
            "total": len(nodes),
            "live_count": live_count,
            "active_tag": active_tag,
            "nodes": nodes,
        }

    def get_hops(self) -> dict[str, Any]:
        hops_list: list[dict[str, Any]] = []
        if core.HOPS_FILE.is_file():
            try:
                for raw in core.HOPS_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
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
        return {
            "path": str(core.HOPS_FILE),
            "count": len(hops_list),
            "hops": hops_list,
        }

    def get_log_stream(self, stream: str, lines: int = 200) -> dict[str, Any]:
        if self.demo:
            sample = [
                "[11:44:55] === Shlyuz Tunnel Controller (mode=vless, net=PROXY) ===",
                "[11:44:55] [vless] Loading VLESS/Reality profiles from local store (read-only)...",
                "[11:45:00] [vless] Sweeping 116 nodes in parallel for opencode.ai reachability...",
                "[11:45:13] [init] VLESS + sing-box active (3 LIVE nodes ready, PROXY http://127.0.0.1:10808)",
                "[11:45:13] [vless 1/10] Switching to node-6720 (US East / Reality Edge)...",
                "[11:45:14] [probe 1/10] Checking OpenCode quota on 38.17.65.235 (loc=TR, colo=IST, via=node-6720)...",
                "[11:45:52] [probe] 38.17.65.235 (loc=TR, colo=IST, via=node-6720) -> ok (200 OK)",
                "[11:45:52] [CHECK OK] Active mode=vless, exit=38.17.65.235 (loc=TR, colo=IST, via=node-6720)",
                "[11:46:02] === Shlyuz Tunnel Controller (mode=warp, net=PROXY) ===",
                "[11:46:03] [init] WARP + sing-box active (PROXY http://127.0.0.1:10808, hop=http://200.26.170.170:9001)",
                "[11:46:16] [warp 1/6] Trying WARP via http://20.235.56.94:8080...",
                "[11:46:24] [probe 1/6] Checking OpenCode quota on 2a09:bac5:3fda:7eb::ca:1db (loc=IN, colo=BOM, warp=on)...",
                "[11:46:41] [probe] 2a09:bac5:3fda:7eb::ca:1db (loc=IN, colo=BOM, warp=on) -> ok (200 OK)",
                "[11:46:41] [CHECK OK] Active mode=warp, exit=2a09:bac5:3fda:7eb::ca:1db (loc=IN, colo=BOM)",
            ]
            return {"stream": stream, "path": f"warp/logs/{stream}.log", "lines": sample}
        path = LOG_STREAMS.get(stream, LOG_STREAMS["rotator"])
        if not path.is_file():
            return {"stream": stream, "path": str(path), "lines": []}
        try:
            content = path.read_text(encoding="utf-8", errors="ignore").splitlines()[-lines:]
            return {"stream": stream, "path": str(path), "lines": content}
        except OSError as exc:
            return {"stream": stream, "path": str(path), "lines": [f"Ошибка чтения: {exc}"]}

    def _run_async(self, fn: Any) -> bool:
        if self.busy:
            return False
        self.busy = True
        self.error_message = ""
        self._broadcast("state", self.get_state())

        def _worker() -> None:
            with self._op_lock:
                try:
                    fn()
                except Exception as exc:
                    self.status = "error"
                    self.error_message = str(exc)
                    self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[error]", "text": str(exc), "tone": "err"})
                finally:
                    self.busy = False
                    self._broadcast("state", self.get_state())

        threading.Thread(target=_worker, daemon=True).start()
        return True

    def _set_exit_from_core(self, info: core.ExitInfo | None) -> None:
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
            "label": info.via,
        }

    def action_rotate(self, node_tag: str | None = None, *, with_restart: bool = False) -> bool:
        def _task() -> None:
            if self.demo:
                self.status = "rotating"
                for i in range(1, 4):
                    self.attempt = {"current": i, "max": 3}
                    self._broadcast("state", self.get_state())
                    time.sleep(0.35)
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
                    self.latency_ms = 164
                else:
                    self.exit_info = {
                        "ip": "91.215.43.114",
                        "block": "91.215.43.114",
                        "colo": "AMS",
                        "loc": "NL",
                        "warp": "off",
                        "via": node_tag or "node-5900",
                        "label": "Netherlands / AMS Edge",
                    }
                    self.latency_ms = 87
                self.status = "connected"
                self.started_at = self.started_at or time.time()
                self.quota = {"status": "ok", "detail": "200 OK", "checked_at": time.strftime("%H:%M:%S"), "free_limit_flag": False}
                self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[CHECK OK]", "text": f"{self.exit_info['ip']} -> 200 OK", "tone": "ok"})
                return

            rot = self._ensure_rotator()
            rot.requested_mode = self.mode
            rot.max_tries = int(self.settings.get("max_tries", 15))
            self.status = "rotating" if self.started_at else "connecting"
            self.attempt = {"current": 1, "max": rot.max_tries}
            self._broadcast("state", self.get_state())

            if node_tag and rot.active_mode == "vless" and "sing-box" in rot.pm.procs:
                core.clash_api_request("PUT", "/proxies/PROXY", {"name": node_tag})
                core.drop_connections()
                t0 = time.monotonic()
                info = core.get_exit_info(require_warp=False, via=node_tag, timeout=8)
                self.latency_ms = int((time.monotonic() - t0) * 1000) if info else None
            elif self.status == "connecting" or "sing-box" not in rot.pm.procs:
                t0 = time.monotonic()
                info = rot.startup()
                self.latency_ms = int((time.monotonic() - t0) * 1000) if info else None
            else:
                old_block = rot.current_exit.block if rot.current_exit else ""
                t0 = time.monotonic()
                info = rot.rotate_until_quota(old_block=old_block)
                self.latency_ms = int((time.monotonic() - t0) * 1000) if info else None

            self.active_mode = rot.active_mode
            if info:
                rot.current_exit = info
                self._set_exit_from_core(info)
                self.status = "connected"
                self.started_at = self.started_at or time.time()
                self.quota = {
                    "status": "ok",
                    "detail": "200 OK",
                    "checked_at": time.strftime("%H:%M:%S"),
                    "free_limit_flag": core.has_free_limit_banner(),
                }
                if with_restart or self.settings.get("auto_launch_app"):
                    core.clear_free_limit_banner()
                    core.stop_opencode_app(rot.cli_bin)
                    core.start_opencode_app(rot.app_bin, use_tun=rot.use_tun)
            else:
                self.status = "error"
                self.error_message = "Не удалось подобрать рабочий выход с доступной квотой"

        return self._run_async(_task)

    def action_check(self) -> bool:
        def _task() -> None:
            if self.demo:
                time.sleep(0.4)
                self.quota["checked_at"] = time.strftime("%H:%M:%S")
                self._append_event({"ts": self.quota["checked_at"], "tag": "[probe]", "text": f"{(self.exit_info or {}).get('ip', '')} -> {self.quota['detail']}", "tone": "ok" if self.quota["status"] == "ok" else "err"})
                return
            rot = self._ensure_rotator()
            t0 = time.monotonic()
            q_state, q_detail = core.test_quota(rot.cli_bin, use_tun=rot.use_tun)
            self.latency_ms = int((time.monotonic() - t0) * 1000)
            self.quota = {
                "status": q_state,
                "detail": q_detail,
                "checked_at": time.strftime("%H:%M:%S"),
                "free_limit_flag": core.has_free_limit_banner(),
            }
            if q_state == "limit":
                self.status = "quota-exhausted"
            elif q_state == "ok" and self.exit_info:
                self.status = "connected"

        return self._run_async(_task)

    def action_mode(self, new_mode: str | None = None, tun: bool | None = None) -> dict[str, Any]:
        if tun is not None:
            if tun and not self.demo and not core.IS_WINDOWS and hasattr(os, "geteuid") and os.geteuid() != 0:
                return {"ok": False, "requires_pkexec": True, "command": f"pkexec env DISPLAY={os.environ.get('DISPLAY', '')} WAYLAND_DISPLAY={os.environ.get('WAYLAND_DISPLAY', '')} {ROOT_DIR / 'shlyuz.sh'} --tun"}
            self.use_tun = bool(tun)

        if new_mode in ("auto", "warp", "vless"):
            self.mode = new_mode
            if new_mode in ("warp", "vless"):
                self.active_mode = new_mode

        if self.demo:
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
                self.latency_ms = 164
            else:
                self.exit_info = {
                    "ip": "38.17.65.235",
                    "block": "38.17.65.235",
                    "colo": "IST",
                    "loc": "TR",
                    "warp": "off",
                    "via": "node-6720",
                    "label": "US East / Reality Edge",
                }
                self.latency_ms = 142
            self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[mode]", "text": f"Switched mode to {self.mode.upper()}", "tone": "accent"})
            self._broadcast("state", self.get_state())
            return {"ok": True}

        if self.rotator and "sing-box" in self.rotator.pm.procs:
            self.action_rotate()
        else:
            self._broadcast("state", self.get_state())
        return {"ok": True}

    def action_refresh(self, target: str = "auto") -> bool:
        def _task() -> None:
            if self.demo:
                time.sleep(0.5)
                self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[refresh]", "text": "Обновление завершено (демо)", "tone": "ok"})
                return
            rot = self._ensure_rotator()
            if target == "hops" or (target == "auto" and self.active_mode == "warp"):
                rot.refresh_hops()
            else:
                rot.vless_entries = throne_vless.load_throne_outbounds(core.THRONE_DB, limit=120)
                if "sing-box" in rot.pm.procs and rot.active_mode == "vless":
                    rot.vless_entries = rot._sweep_live_vless(rot.vless_entries)

        return self._run_async(_task)

    def action_clear_limit(self) -> dict[str, Any]:
        if self.demo:
            self.quota["free_limit_flag"] = False
            if self.status == "quota-exhausted":
                self.status = "connected"
                self.quota["status"] = "ok"
                self.quota["detail"] = "200 OK"
            self._broadcast("state", self.get_state())
            return {"ok": True, "cleared": True}
        cleared = core.clear_free_limit_banner()
        self.quota["free_limit_flag"] = core.has_free_limit_banner()
        self._broadcast("state", self.get_state())
        return {"ok": True, "cleared": cleared}

    def action_stop(self) -> None:
        if self.rotator:
            self.rotator.pm.stop_all()
        self.status = "idle"
        self.started_at = None
        self.exit_info = None
        self.latency_ms = None
        self._append_event({"ts": time.strftime("%H:%M:%S"), "tag": "[fin]", "text": "Компоненты Шлюза остановлены", "tone": "muted"})
        self._broadcast("state", self.get_state())


class ShlyuzHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], controller: ShlyuzController, token: str) -> None:
        self.controller = controller
        self.token = token
        super().__init__(server_address, ShlyuzRequestHandler)


class ShlyuzRequestHandler(BaseHTTPRequestHandler):
    server: ShlyuzHTTPServer

    def log_message(self, fmt: str, *args: Any) -> None:
        return  # Silence stdout HTTP access spam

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

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0 or length > 65536:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def _serve_static(self, rel_path: str) -> None:
        rel = rel_path.lstrip("/") or "index.html"
        target = (UI_DIST_DIR / rel).resolve()
        if not str(target).startswith(str(UI_DIST_DIR.resolve())) or not target.is_file():
            target = UI_DIST_DIR / "index.html"
        if not target.is_file():
            self._send_json({"error": "UI dist not built. Run npm run build in app/ui/"}, status=503)
            return

        if target.name == "index.html":
            html = target.read_text(encoding="utf-8")
            meta = f'<meta name="shlyuz-token" content="{self.server.token}" />'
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
        elif path == "/api/nodes":
            self._send_json(ctrl.get_nodes())
        elif path == "/api/hops":
            self._send_json(ctrl.get_hops())
        elif path == "/api/logs":
            qs = urllib.parse.parse_qs(parsed.query)
            stream = qs.get("stream", ["rotator"])[0]
            self._send_json(ctrl.get_log_stream(stream))
        elif path == "/api/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q = ctrl.subscribe()
            try:
                init_msg = f"event: state\ndata: {json.dumps(ctrl.get_state(), ensure_ascii=False)}\n\n"
                self.wfile.write(init_msg.encode("utf-8"))
                self.wfile.flush()
                while True:
                    try:
                        chunk = q.get(timeout=15.0)
                    except queue.Empty:
                        chunk = ": ping\n\n"
                    self.wfile.write(chunk.encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                ctrl.unsubscribe(q)
        else:
            self._send_json({"error": "Not found"}, status=404)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if not self._authorized():
            self._send_json({"error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
            return

        body = self._read_json_body()
        ctrl = self.server.controller
        path = parsed.path

        if path == "/api/rotate":
            started = ctrl.action_rotate(node_tag=body.get("nodeTag"), with_restart=False)
            self._send_json({"ok": started, "busy": not started})
        elif path == "/api/restart":
            started = ctrl.action_rotate(with_restart=True)
            self._send_json({"ok": started, "busy": not started})
        elif path == "/api/check":
            started = ctrl.action_check()
            self._send_json({"ok": started, "busy": not started})
        elif path == "/api/mode":
            res = ctrl.action_mode(new_mode=body.get("mode"), tun=body.get("tun"))
            self._send_json(res)
        elif path == "/api/refresh":
            started = ctrl.action_refresh(target=str(body.get("target") or "auto"))
            self._send_json({"ok": started, "busy": not started})
        elif path == "/api/clear-limit":
            self._send_json(ctrl.action_clear_limit())
        elif path == "/api/settings":
            if isinstance(body.get("max_tries"), int) and 1 <= body["max_tries"] <= 50:
                ctrl.settings["max_tries"] = body["max_tries"]
            if isinstance(body.get("auto_launch_app"), bool):
                ctrl.settings["auto_launch_app"] = body["auto_launch_app"]
            if isinstance(body.get("excluded_countries"), list):
                ctrl.settings["excluded_countries"] = [
                    str(c).upper()[:2] for c in body["excluded_countries"] if str(c).strip()
                ]
            _save_settings(ctrl.settings)
            ctrl._broadcast("state", ctrl.get_state())
            self._send_json({"ok": True, "settings": ctrl.settings})
        elif path == "/api/stop":
            ctrl.action_stop()
            self._send_json({"ok": True})
        else:
            self._send_json({"error": "Not found"}, status=404)


def start_server(*, port: int = 0, demo: bool = False) -> tuple[ShlyuzHTTPServer, str, str]:
    token = secrets.token_urlsafe(24)
    ctrl = ShlyuzController(demo=demo)
    httpd = ShlyuzHTTPServer(("127.0.0.1", port), ctrl, token)
    bound_port = httpd.server_address[1]
    url = f"http://127.0.0.1:{bound_port}/"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, url, token


def main() -> int:
    ap = argparse.ArgumentParser(description="Шлюз local API & UI server")
    ap.add_argument("--port", type=int, default=0, help="Bind port on 127.0.0.1 (0 = ephemeral)")
    ap.add_argument("--demo", action="store_true", help="Run with read-only sample state (no network mutation)")
    args = ap.parse_args()

    httpd, url, _ = start_server(port=args.port, demo=args.demo)
    print(f"Shlyuz server listening on {url}", flush=True)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        httpd.controller.action_stop()
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
