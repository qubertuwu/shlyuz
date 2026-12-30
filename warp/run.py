#!/usr/bin/env python3
"""Shluz — Linux launcher, IP rotator & quota auto-resetter.

Supports:
- WARP (usque MASQUE + warp_relay foreign hops + IPv6 /64 rotation)
- Proxy pools (subscriptions, manual nodes, and read-only local profile store
  with instant Core API outbound switching)
- Auto-fallback from WARP -> Proxy pool when --mode auto (default)
- Both TUN mode (--tun, requires root) and zero-root proxy mode (default when non-root)
- Pre-launch quota verification via opencode-cli --standalone
- Live monitoring of opencode.log and drafts.sqlite (free-limit banner auto-clear)
- Tracks only its own PIDs so other system VPN processes are never disturbed.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

IS_WINDOWS = sys.platform == "win32"
if not IS_WINDOWS:
    import termios
    import tty
else:
    termios = None  # type: ignore[assignment]
    tty = None  # type: ignore[assignment]

# --------------------------------------------------------------------------- paths & env

WARP_DIR = Path(__file__).resolve().parent
BIN_DIR = WARP_DIR / "bin"
SCRIPTS_DIR = WARP_DIR / "scripts"
CERTS_DIR = WARP_DIR / "certs"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import health_check  # noqa: E402
import paths  # noqa: E402
import profile_store  # noqa: E402
import subscriptions  # noqa: E402

_EXE = ".exe" if IS_WINDOWS else ""
SING_BOX_BIN = BIN_DIR / f"sing-box{_EXE}"
USQUE_BIN = BIN_DIR / f"usque{_EXE}"

REAL_USER = paths.REAL_USER
REAL_HOME = paths.REAL_HOME
REAL_UID = paths.REAL_UID
REAL_GID = paths.REAL_GID

DATA_DIR = paths.DATA_DIR
CFGS_DIR = paths.CFGS_DIR
LOGS_DIR = paths.LOGS_DIR
USQUE_CFG = paths.USQUE_CFG
ACTIVE_SB_CFG = paths.ACTIVE_SB_CFG
HOPS_FILE = paths.HOPS_FILE
PID_FILE = paths.PID_FILE
LOG_FILE = paths.LOG_FILE
PROBE_DIR = paths.PROBE_DIR

CORE_API_PORT = 9091
CORE_API = f"http://127.0.0.1:{CORE_API_PORT}"
PROXY_PORT = 10808
PROXY_URL = f"http://127.0.0.1:{PROXY_PORT}"
USQUE_PORT = 40000
RELAY_PORT = 4443

resolve_data_dir = paths.resolve_data_dir
_chown_to_real_user = paths._chown_to_real_user
rotate_log_if_needed = paths.rotate_log_if_needed


def refresh_paths() -> dict[str, Path]:
    """Recompute module-level path globals from the current environment."""
    global REAL_USER, REAL_HOME, REAL_UID, REAL_GID
    global DATA_DIR, CFGS_DIR, LOGS_DIR, USQUE_CFG, ACTIVE_SB_CFG, HOPS_FILE, PID_FILE, LOG_FILE, PROBE_DIR
    global OPENCODE_APP_CANDIDATES, OPENCODE_LOG, DRAFTS_DB, LOCAL_PROFILES_DB

    p = paths.refresh_paths()
    REAL_USER = paths.REAL_USER
    REAL_HOME = paths.REAL_HOME
    REAL_UID = paths.REAL_UID
    REAL_GID = paths.REAL_GID
    DATA_DIR = p["DATA_DIR"]
    CFGS_DIR = p["CFGS_DIR"]
    LOGS_DIR = p["LOGS_DIR"]
    USQUE_CFG = p["USQUE_CFG"]
    ACTIVE_SB_CFG = p["ACTIVE_SB_CFG"]
    HOPS_FILE = p["HOPS_FILE"]
    PID_FILE = p["PID_FILE"]
    LOG_FILE = p["LOG_FILE"]
    PROBE_DIR = p["PROBE_DIR"]

    OPENCODE_APP_CANDIDATES = [
        REAL_HOME / ".local" / "bin" / "opencode-desktop-linux-x86_64.AppImage",
        Path("/usr/bin/opencode-desktop"),
        Path("/opt/OpenCode/ai.opencode"),
    ]
    OPENCODE_LOG = REAL_HOME / ".local" / "share" / "opencode" / "log" / "opencode.log"
    DRAFTS_DB = REAL_HOME / ".config" / "ai.opencode.desktop" / "drafts.sqlite"
    LOCAL_PROFILES_DB = get_local_profiles_db()[0] or (REAL_HOME / ".config" / "shluz" / "profiles.db")
    return p


def _write_text_owned(path: Path, content: str) -> None:
    paths.atomic_write_text(path, content)


def get_local_profiles_db() -> tuple[Path | None, bool]:
    return profile_store.find_local_profiles_db(
        real_home=paths.resolve_real_user()[1],
        data_dir=paths.resolve_data_dir(),
    )


OPENCODE_APP_CANDIDATES = [
    REAL_HOME / ".local" / "bin" / "opencode-desktop-linux-x86_64.AppImage",
    Path("/usr/bin/opencode-desktop"),
    Path("/opt/OpenCode/ai.opencode"),
]
OPENCODE_LOG = REAL_HOME / ".local" / "share" / "opencode" / "log" / "opencode.log"
DRAFTS_DB = REAL_HOME / ".config" / "ai.opencode.desktop" / "drafts.sqlite"
LOCAL_PROFILES_DB: Path = get_local_profiles_db()[0] or (REAL_HOME / ".config" / "shluz" / "profiles.db")

LIMIT_RE = re.compile(r"Free usage limit reached|FreeUsageLimitError", re.IGNORECASE)
ABUSE_RE = re.compile(r"abusive traffic|Detect Abuse Traffic", re.IGNORECASE)
CAPACITY_RE = re.compile(r"Rate limit|RateLimit|BUSY", re.IGNORECASE)

# --------------------------------------------------------------------------- logging & colors

COLORS = {
    "gray": "\033[90m",
    "red": "\033[91m",
    "green": "\033[92m",
    "yellow": "\033[93m",
    "cyan": "\033[96m",
    "white": "\033[97m",
    "reset": "\033[0m",
}


def log(msg: str, color: str = "gray") -> None:
    stamp = time.strftime("%H:%M:%S")
    line = f"[{stamp}] {msg}"
    log_path = paths.build_paths()["LOG_FILE"]
    try:
        paths.ensure_dir(log_path.parent)
        paths.rotate_log_if_needed(log_path)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        paths._chown_to_real_user(log_path)
    except OSError:
        pass
    c = COLORS.get(color, "")
    r = COLORS["reset"] if c else ""
    print(f"{c}{line}{r}", flush=True)


# --------------------------------------------------------------------------- data types

@dataclass
class ExitInfo:
    ip: str
    block: str
    colo: str
    loc: str
    warp: str
    via: str = ""

    def format(self) -> str:
        extra = f", via={self.via}" if self.via else ""
        return f"{self.ip} (loc={self.loc}, colo={self.colo}, warp={self.warp}{extra})"


def get_ip_block(ip: str) -> str:
    if not ip:
        return ""
    if ":" in ip:
        parts = ip.split(":")
        if len(parts) >= 4:
            return ":".join(parts[:4])
    return ip


# --------------------------------------------------------------------------- burned-exit memory
#
# OpenCode's free allowance is bound to the exit IP (and to the WARP /64 block).
# Once a probe reports "quota"/"abuse" there is no point re-probing the same exit
# during the next few hours, so remember it and skip it cheaply during rotation.

DEAD_EXIT_TTL = 6 * 3600
_DEAD_LOCK = threading.Lock()


def _dead_exits_path() -> Path:
    return CFGS_DIR / "dead-exits.json"


def _load_dead_exits() -> dict[str, dict[str, Any]]:
    path = _dead_exits_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    now = time.time()
    out: dict[str, dict[str, Any]] = {}
    if isinstance(raw, dict):
        for key, val in raw.items():
            if not isinstance(val, dict):
                continue
            until = float(val.get("until") or 0)
            if until > now:
                out[str(key)] = {"until": until, "reason": str(val.get("reason") or "")}
    return out


def _save_dead_exits(data: dict[str, dict[str, Any]]) -> None:
    path = _dead_exits_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        log(f"[cache] Could not persist burned exits: {exc}", "yellow")


def dead_exit_until(block: str) -> float:
    """Epoch until which this exit block is considered quota-burned (0 = usable)."""
    key = str(block or "").strip()
    if not key:
        return 0.0
    with _DEAD_LOCK:
        data = _load_dead_exits()
    item = data.get(key)
    return float(item["until"]) if item else 0.0


def mark_dead_exit(block: str, reason: str = "quota", ttl: float = DEAD_EXIT_TTL) -> None:
    key = str(block or "").strip()
    if not key:
        return
    until = time.time() + max(60.0, float(ttl))
    with _DEAD_LOCK:
        data = _load_dead_exits()
        data[key] = {"until": until, "reason": reason}
        _save_dead_exits(data)


def clear_dead_exits() -> int:
    with _DEAD_LOCK:
        data = _load_dead_exits()
        _save_dead_exits({})
    return len(data)


def dead_exits_summary() -> dict[str, Any]:
    with _DEAD_LOCK:
        data = _load_dead_exits()
    return {
        "count": len(data),
        "items": {k: {"until": v["until"], "reason": v["reason"]} for k, v in data.items()},
    }


# --------------------------------------------------------------------------- discovery

def find_opencode_app() -> Path | None:
    for p in OPENCODE_APP_CANDIDATES:
        if p.is_file() and os.access(p, os.X_OK):
            return p
    return None


def find_opencode_cli() -> Path | None:
    cli_dir = REAL_HOME / ".config" / "ai.opencode.desktop" / "cli"
    if cli_dir.is_dir():
        found = sorted(
            cli_dir.rglob("opencode-cli"),
            key=lambda p: p.stat().st_mtime if p.exists() else 0,
            reverse=True,
        )
        for p in found:
            if p.is_file() and os.access(p, os.X_OK):
                return p
    for cand in [REAL_HOME / ".local" / "bin" / "opencode", shutil.which("opencode")]:
        if cand:
            p = Path(cand)
            if p.is_file() and os.access(p, os.X_OK):
                return p
    return None


# --------------------------------------------------------------------------- PID tracking

_OWN_PROC_TOKENS = ("sing-box", "usque", "warp_relay.py", "api_relay.py")


class ProcessManager:
    """Tracks ONLY processes spawned by this tool so other system VPNs remain untouched."""

    def __init__(self, pid_file: Path | None = None) -> None:
        self.procs: dict[str, subprocess.Popen[Any]] = {}
        self._pid_file_override = pid_file
        self.cleanup_stale_pids()

    def _pid_file(self) -> Path:
        if self._pid_file_override is not None:
            return self._pid_file_override
        return paths.build_paths()["PID_FILE"]

    @staticmethod
    def _is_own_pid(pid: int) -> bool:
        if pid <= 1:
            return False
        if not IS_WINDOWS:
            cmdline_path = Path(f"/proc/{pid}/cmdline")
            if cmdline_path.is_file():
                try:
                    raw = cmdline_path.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
                    return any(tok in raw for tok in _OWN_PROC_TOKENS)
                except OSError:
                    return False
            # /proc unavailable or process already gone
            return False
        return False

    def cleanup_stale_pids(self) -> None:
        pid_file = self._pid_file()
        if not pid_file.is_file():
            return
        try:
            raw = json.loads(pid_file.read_text(encoding="utf-8"))
        except Exception:
            raw = None

        if isinstance(raw, dict):
            active_pids = {p.pid for p in self.procs.values() if p.poll() is None}
            for _name, pid_val in raw.items():
                try:
                    pid = int(pid_val)
                except (TypeError, ValueError):
                    continue
                if pid in active_pids:
                    continue
                if self._is_own_pid(pid):
                    try:
                        os.kill(pid, signal.SIGTERM)
                        deadline = time.monotonic() + 2.0
                        while time.monotonic() < deadline and self._is_own_pid(pid):
                            time.sleep(0.1)
                        if self._is_own_pid(pid) and hasattr(signal, "SIGKILL"):
                            os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass
        try:
            pid_file.unlink(missing_ok=True)
        except OSError:
            pass

    def _save_pids(self) -> None:
        data: dict[str, int] = {}
        for name, proc in list(self.procs.items()):
            if proc.poll() is None:
                data[name] = proc.pid
        pid_file = self._pid_file()
        try:
            if data:
                paths.atomic_write_json(pid_file, data)
            elif pid_file.exists():
                pid_file.unlink(missing_ok=True)
        except OSError:
            pass

    def start(
        self,
        name: str,
        cmd: list[str],
        *,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        log_path: Path | None = None,
    ) -> subprocess.Popen[Any]:
        self.stop(name)
        paths.ensure_data_dirs()
        stdout_f: Any = subprocess.DEVNULL
        if log_path is not None:
            paths.ensure_dir(log_path.parent)
            paths.rotate_log_if_needed(log_path)
            stdout_f = open(log_path, "ab")
        try:
            popen_kwargs: dict[str, Any] = {
                "cwd": str(cwd) if cwd else None,
                "env": env,
                "stdout": stdout_f,
                "stderr": subprocess.STDOUT,
            }
            if IS_WINDOWS:
                popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            else:
                popen_kwargs["start_new_session"] = True
            proc = subprocess.Popen(cmd, **popen_kwargs)
        finally:
            if stdout_f is not subprocess.DEVNULL:
                try:
                    stdout_f.close()
                except OSError:
                    pass
                if log_path is not None:
                    paths._chown_to_real_user(log_path)
        self.procs[name] = proc
        self._save_pids()
        return proc

    def stop(self, name: str) -> None:
        proc = self.procs.pop(name, None)
        if proc is not None and proc.poll() is None:
            if not IS_WINDOWS and hasattr(os, "killpg"):
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except OSError:
                    try:
                        proc.terminate()
                    except OSError:
                        pass
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError:
                        try:
                            proc.kill()
                        except OSError:
                            pass
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
            else:
                try:
                    proc.terminate()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
        self._save_pids()

    def stop_all(self) -> None:
        for name in list(self.procs.keys()):
            self.stop(name)
        pid_file = self._pid_file()
        if pid_file.exists():
            try:
                pid_file.unlink()
            except OSError:
                pass


# --------------------------------------------------------------------------- network helpers

def wait_tcp_port(
    port: int,
    seconds: float = 8.0,
    proc: subprocess.Popen[Any] | None = None,
) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.4)
        try:
            s.connect(("127.0.0.1", port))
            return True
        except OSError:
            time.sleep(0.12)
        finally:
            s.close()
    return False


def core_api_request(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 3.0,
) -> tuple[int, str]:
    url = f"{CORE_API}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.read().decode("utf-8", errors="ignore")
        finally:
            exc.close()
    except Exception as exc:
        return 0, str(exc)


def drop_connections() -> None:
    core_api_request("DELETE", "/connections", timeout=2.0)


def get_exit_info(*, require_warp: bool, via: str = "", timeout: int = 8) -> ExitInfo | None:
    cmd = [
        "curl",
        "-s",
        "--max-time",
        str(timeout),
        "-x",
        PROXY_URL,
        "https://www.cloudflare.com/cdn-cgi/trace",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 2)
    except Exception:
        return None
    out = res.stdout or ""
    ip_m = re.search(r"^ip=(.+)$", out, re.MULTILINE)
    if not ip_m:
        return None
    ip = ip_m.group(1).strip()
    warp_m = re.search(r"^warp=(.+)$", out, re.MULTILINE)
    warp_val = warp_m.group(1).strip() if warp_m else "off"
    if require_warp and warp_val != "on":
        return None
    colo_m = re.search(r"^colo=(.+)$", out, re.MULTILINE)
    loc_m = re.search(r"^loc=(.+)$", out, re.MULTILINE)
    colo = colo_m.group(1).strip() if colo_m else ""
    loc = loc_m.group(1).strip().upper() if loc_m else ""
    return ExitInfo(ip=ip, block=get_ip_block(ip), colo=colo, loc=loc, warp=warp_val, via=via)


# --------------------------------------------------------------------------- sing-box config builder

def build_singbox_config(
    *,
    mode: str,
    use_tun: bool,
    vless_entries: list[dict[str, Any]] | None = None,
    default_tag: str | None = None,
) -> dict[str, Any]:
    """Generate sing-box 1.14 config for WARP or proxy pool, with or without TUN."""
    opencode_strategy = "ipv6_only" if mode == "warp" else "prefer_ipv4"
    logs_dir = paths.build_paths()["LOGS_DIR"]
    inbounds: list[dict[str, Any]] = [
        {
            "type": "mixed",
            "tag": "mixed-in",
            "listen": "127.0.0.1",
            "listen_port": PROXY_PORT,
        }
    ]
    if use_tun:
        inbounds.append(
            {
                "type": "tun",
                "tag": "tun-in",
                "interface_name": "sb-ocwarp",
                "address": ["172.19.0.1/30", "fdfe:dcba:9876::1/126"],
                "mtu": 1500,
                "auto_route": True,
                "strict_route": False,
                "stack": "mixed",
            }
        )

    outbounds: list[dict[str, Any]] = []
    target_outbound = "warp"
    if mode == "warp":
        outbounds.append(
            {
                "type": "socks",
                "tag": "warp",
                "server": "127.0.0.1",
                "server_port": USQUE_PORT,
                "version": "5",
            }
        )
    else:
        entries = vless_entries or []
        seen_tags: set[str] = set()
        dedup_outs: list[dict[str, Any]] = []
        tags: list[str] = []
        for e in entries:
            ob = e.get("outbound")
            if not isinstance(ob, dict):
                continue
            t = str(ob.get("tag") or e.get("tag") or "").strip()
            if not t or t in seen_tags or t in ("proxy", "direct", "warp"):
                continue
            seen_tags.add(t)
            ob_copy = dict(ob)
            ob_copy["tag"] = t
            dedup_outs.append(ob_copy)
            tags.append(t)

        target_outbound = "proxy"
        selected_default = default_tag if (default_tag and default_tag in seen_tags) else (tags[0] if tags else "direct")
        outbounds.append(
            {
                "type": "selector",
                "tag": "proxy",
                "outbounds": tags if tags else ["direct"],
                "default": selected_default,
            }
        )
        outbounds.extend(dedup_outs)

    outbounds.append({"type": "direct", "tag": "direct"})

    rules: list[dict[str, Any]] = [
        {"action": "sniff"},
        {"protocol": "dns", "action": "hijack-dns"},
        {
            "ip_cidr": [
                "127.0.0.0/8",
                "10.0.0.0/8",
                "172.16.0.0/12",
                "192.168.0.0/16",
                "169.254.0.0/16",
                "::1/128",
                "fc00::/7",
                "fe80::/10",
            ],
            "action": "route",
            "outbound": "direct",
        },
        {
            "process_name": ["usque", "python3", "python", "sing-box"],
            "action": "route",
            "outbound": "direct",
        },
        {
            "inbound": ["mixed-in"],
            "domain_suffix": ["opencode.ai", "models.dev", "cloudflare.com"],
            "action": "resolve",
            "server": "doh-direct",
            "strategy": opencode_strategy,
        },
        {
            "inbound": ["mixed-in"],
            "action": "route",
            "outbound": target_outbound,
        },
    ]

    if use_tun:
        oc_procs = [
            "ai.opencode",
            "opencode-cli",
            "opencode",
            "opencode-desktop-linux-x86_64.AppImage",
        ]
        rules.extend(
            [
                {
                    "inbound": ["tun-in"],
                    "process_name": oc_procs,
                    "network": ["udp"],
                    "port": [443],
                    "action": "reject",
                },
                {
                    "inbound": ["tun-in"],
                    "process_name": oc_procs,
                    "network": ["tcp"],
                    "action": "route",
                    "outbound": target_outbound,
                },
            ]
        )

    return {
        "log": {"level": "warn", "output": str(logs_dir / "sing-box.log"), "timestamp": True},
        "dns": {
            "servers": [
                {"tag": "local", "type": "local"},
                {
                    "tag": "doh-direct",
                    "type": "https",
                    "server": "1.1.1.1",
                    "server_port": 443,
                    "path": "/dns-query",
                },
            ],
            "rules": [
                {
                    "domain_suffix": ["opencode.ai", "models.dev"],
                    "server": "doh-direct",
                    "strategy": opencode_strategy,
                },
                {
                    "domain_suffix": ["opencode.dev", "opencode.com"],
                    "server": "doh-direct",
                    "strategy": "ipv4_only",
                },
            ],
            "final": "local",
            "strategy": "ipv4_only",
        },
        "inbounds": inbounds,
        "outbounds": outbounds,
        "route": {
            "find_process": use_tun,
            "auto_detect_interface": bool(use_tun),
            "default_domain_resolver": {"server": "local"},
            "rules": rules,
            "final": "direct",
        },
        "experimental": {
            "clash_api": {
                "external_controller": f"127.0.0.1:{CORE_API_PORT}",
                "default_mode": "rule",
            }
        },
    }


def validate_vless_entries(entries: list[dict[str, Any]], use_tun: bool) -> list[dict[str, Any]]:
    """Filter out any malformed proxy outbound that sing-box check rejects."""
    if not entries:
        return []
    if not SING_BOX_BIN.is_file():
        return entries

    p = paths.ensure_data_dirs()
    data_dir = p["DATA_DIR"]
    tmp_cfg = data_dir / f"sing-box-validate-{os.getpid()}.tmp.json"

    def _check_batch(batch: list[dict[str, Any]]) -> bool:
        cfg = build_singbox_config(mode="vless", use_tun=use_tun, vless_entries=batch)
        paths.atomic_write_text(tmp_cfg, json.dumps(cfg, ensure_ascii=False))
        res = subprocess.run(
            [str(SING_BOX_BIN), "check", "-c", str(tmp_cfg)],
            cwd=str(data_dir),
            capture_output=True,
            text=True,
        )
        return res.returncode == 0

    try:
        if _check_batch(entries):
            return entries

        valid: list[dict[str, Any]] = []

        def _split(batch: list[dict[str, Any]]) -> None:
            if not batch:
                return
            if _check_batch(batch):
                valid.extend(batch)
                return
            if len(batch) == 1:
                return
            mid = len(batch) // 2
            _split(batch[:mid])
            _split(batch[mid:])

        _split(entries)
        return valid
    finally:
        try:
            tmp_cfg.unlink(missing_ok=True)
        except OSError:
            pass


# --------------------------------------------------------------------------- OpenCode app / DB / quota

def clear_free_limit_banner() -> bool:
    if not DRAFTS_DB.is_file():
        return False
    try:
        con = sqlite3.connect(str(DRAFTS_DB), timeout=5.0)
        cur = con.execute("DELETE FROM state WHERE key=?", ("free-limit",))
        con.commit()
        deleted = cur.rowcount
        con.close()
        if deleted > 0:
            log("[app] Cleared cached free-limit banner from drafts.sqlite", "gray")
            return True
    except sqlite3.Error as exc:
        log(f"[warn] Could not clear drafts.sqlite: {exc}", "yellow")
    return False


def has_free_limit_banner() -> bool:
    if not DRAFTS_DB.is_file():
        return False
    try:
        con = sqlite3.connect(f"file:{DRAFTS_DB}?mode=ro", uri=True, timeout=2.0)
        row = con.execute("SELECT COUNT(1) FROM state WHERE key=?", ("free-limit",)).fetchone()
        con.close()
        return bool(row and int(row[0]) > 0)
    except sqlite3.Error:
        return False


def _user_env_for_app(*, use_tun: bool) -> dict[str, str]:
    real_user, real_home, real_uid, _ = paths.resolve_real_user()
    env = os.environ.copy()
    env["HOME"] = str(real_home)
    env["USER"] = real_user
    env["LOGNAME"] = real_user
    runtime_dir = Path(f"/run/user/{real_uid}")
    if not IS_WINDOWS and runtime_dir.is_dir():
        env.setdefault("XDG_RUNTIME_DIR", str(runtime_dir))
        if not env.get("WAYLAND_DISPLAY"):
            for sock in sorted(runtime_dir.glob("wayland-*")):
                if not sock.name.endswith(".lock"):
                    env["WAYLAND_DISPLAY"] = sock.name
                    break
        bus = runtime_dir / "bus"
        if bus.exists() and not env.get("DBUS_SESSION_BUS_ADDRESS"):
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
    if not IS_WINDOWS and not env.get("DISPLAY") and Path("/tmp/.X11-unix/X0").exists():
        env["DISPLAY"] = ":0"

    if use_tun:
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            env.pop(k, None)
        env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    else:
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            env[k] = PROXY_URL
        env["NO_PROXY"] = "localhost,127.0.0.1,::1"
        env["no_proxy"] = "localhost,127.0.0.1,::1"
    return env


def stop_opencode_app(cli_bin: Path | None) -> None:
    real_user, _, real_uid, _ = paths.resolve_real_user()
    if cli_bin and cli_bin.is_file():
        try:
            cmd = [str(cli_bin), "service", "stop"]
            if not IS_WINDOWS and os.geteuid() == 0 and real_uid != 0:
                cmd = ["sudo", "-u", real_user] + cmd
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8)
        except Exception:
            pass
    if not IS_WINDOWS:
        for exact in ("ai.opencode", "opencode-cli"):
            subprocess.run(["pkill", "-u", real_user, "-x", exact], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(
            ["pkill", "-u", real_user, "-f", "opencode-desktop-linux-x86_64.AppImage"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    time.sleep(0.8)


def start_opencode_app(app_bin: Path | None, *, use_tun: bool) -> subprocess.Popen[Any] | None:
    if not app_bin or not app_bin.is_file():
        log("[err] OpenCode Desktop binary not found.", "red")
        return None
    real_user, real_home, real_uid, _ = paths.resolve_real_user()
    clear_free_limit_banner()
    cmd = [str(app_bin), "--no-sandbox"]
    if not use_tun:
        cmd.append(f"--proxy-server={PROXY_URL}")
    env = _user_env_for_app(use_tun=use_tun)
    if not IS_WINDOWS and os.geteuid() == 0 and real_uid != 0:
        cmd = ["sudo", "-u", real_user, "-E"] + cmd
    proc = subprocess.Popen(
        cmd,
        cwd=str(real_home),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=not IS_WINDOWS,
    )
    log(f"[app] OpenCode Desktop started (pid={proc.pid}, mode={'TUN' if use_tun else 'PROXY'})", "green")
    return proc


def _terminate_popen(proc: subprocess.Popen[Any]) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
    except OSError:
        return
    try:
        proc.wait(timeout=1.5)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
            proc.wait(timeout=1.0)
        except OSError:
            pass


def tunnel_probe(timeout: int = 8, use_tun: bool = False) -> bool:
    """Quick liveness check of the active exit (HTTP 200 from opencode.ai)."""
    if IS_WINDOWS:
        return True
    curl = shutil.which("curl")
    if not curl:
        return True
    cmd = [curl, "-s", "-o", os.devnull, "-w", "%{http_code}", "--max-time", str(timeout)]
    if not use_tun:
        cmd += ["-x", PROXY_URL]
    cmd.append("https://opencode.ai/zen/v1/models")
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 4)
        return (res.stdout or "").strip() in ("200", "204")
    except (OSError, subprocess.SubprocessError):
        return False


def measure_rtt_ms(timeout: int = 6, use_tun: bool = False) -> int | None:
    """Real round-trip time through the active exit, in milliseconds."""
    if IS_WINDOWS:
        return None
    curl = shutil.which("curl")
    if not curl:
        return None
    cmd = [curl, "-s", "-o", os.devnull, "-w", "%{time_total}", "--max-time", str(timeout)]
    if not use_tun:
        cmd += ["-x", PROXY_URL]
    cmd.append("https://www.gstatic.com/generate_204")
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 4)
        val = float((res.stdout or "").strip() or 0)
        return int(val * 1000) if val > 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def test_quota(
    cli_bin: Path | None,
    *,
    use_tun: bool,
    cancel_event: threading.Event | None = None,
    timeout_sec: float = 8.0,
) -> tuple[str, str]:
    """Return (kind, detail) where kind in {'ok', 'capacity', 'quota', 'abuse', 'cancelled', 'error'}."""
    if cancel_event is not None and cancel_event.is_set():
        return "cancelled", "cancelled"
    # A single target can be blocked/slow on an otherwise healthy exit, so try
    # several before declaring the tunnel dead (this used to mark good exits as
    # unreachable and made the quota watcher spin).
    targets = (
        "https://www.gstatic.com/generate_204",
        "https://cp.cloudflare.com/generate_204",
        "https://api.ipify.org",
    )
    zen_code = "000"
    for url in targets:
        if cancel_event is not None and cancel_event.is_set():
            return "cancelled", "cancelled"
        try:
            curl_proc = subprocess.Popen(
                [
                    "curl",
                    "-s",
                    "-o",
                    os.devnull,
                    "-w",
                    "%{http_code}",
                    "--max-time",
                    "8",
                    "-x",
                    PROXY_URL,
                    url,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            c_deadline = time.monotonic() + 10.0
            while curl_proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    _terminate_popen(curl_proc)
                    return "cancelled", "cancelled"
                if time.monotonic() >= c_deadline:
                    _terminate_popen(curl_proc)
                    break
                time.sleep(0.1)
            c_out, _ = curl_proc.communicate(timeout=1.0) if curl_proc.poll() is not None else ("", "")
            zen_code = (c_out or "").strip() or "000"
        except Exception:
            zen_code = "000"
        if zen_code in ("200", "204"):
            break
    if cancel_event is not None and cancel_event.is_set():
        return "cancelled", "cancelled"
    if zen_code not in ("200", "204"):
        return "error", f"tunnel unreachable (last HTTP {zen_code})"

    if not cli_bin or not cli_bin.is_file():
        # The desktop app upgrades itself and removes the old cli/<version> dir,
        # so a cached path can go stale after an update. Discover it again.
        cli_bin = find_opencode_cli()
    if not cli_bin or not cli_bin.is_file():
        return "ok", "no CLI (HTTP 200 reachability OK)"

    real_user, _, real_uid, _ = paths.resolve_real_user()
    probe_dir = paths.build_paths()["PROBE_DIR"]
    paths.ensure_dir(probe_dir)
    env = _user_env_for_app(use_tun=use_tun)
    cmd = [str(cli_bin), "--standalone", "run", "-m", "opencode/deepseek-v4.1-flash-free", "--archived", "--title", "shluz-probe", "OK"]
    if not IS_WINDOWS and os.geteuid() == 0 and real_uid != 0:
        cmd = ["sudo", "-u", real_user, "-E"] + cmd

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(probe_dir),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except Exception as exc:
        return "unknown", f"tunnel OK; probe exec error: {exc}"

    deadline = time.monotonic() + max(5.0, float(timeout_sec))
    while proc.poll() is None:
        if cancel_event is not None and cancel_event.is_set():
            _terminate_popen(proc)
            return "cancelled", "cancelled"
        if time.monotonic() >= deadline:
            _terminate_popen(proc)
            return "unknown", f"tunnel OK; probe timed out after {int(timeout_sec)}s"
        time.sleep(0.15)

    try:
        out_s, err_s = proc.communicate(timeout=1.5)
    except Exception:
        out_s, err_s = "", ""

    text = f"{out_s or ''}\n{err_s or ''}"
    if ABUSE_RE.search(text):
        return "abuse", "IP flagged by gateway"
    if LIMIT_RE.search(text):
        return "quota", "free allowance spent on this IP"
    if CAPACITY_RE.search(text):
        return "capacity", "model capacity busy, not IP quota"
    if proc.returncode == 0:
        return "ok", "200 OK"
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "no output")
    return "unknown", f"tunnel OK; probe exit={proc.returncode}: {first_line[:120]}"


# --------------------------------------------------------------------------- Rotator Controller

class Rotator:
    def __init__(
        self,
        *,
        mode: str,
        use_tun: bool,
        max_tries: int,
        check_quota: bool,
        excluded_countries: Iterable[str] | None = None,
    ) -> None:
        paths.ensure_data_dirs()
        self.requested_mode = mode  # auto | warp | vless
        self.active_mode = "vless" if mode == "vless" else "warp"
        self.use_tun = use_tun
        self.max_tries = max_tries
        self.check_quota = check_quota
        self.excluded_countries: set[str] = set()
        self.set_excluded_countries(excluded_countries)
        self.pm = ProcessManager()
        self.cli_bin = find_opencode_cli()
        self.app_bin = find_opencode_app()
        self.relay_hops: list[str] = []
        self.relay_idx = -1
        self.last_hop_refresh = 0.0
        self.vless_entries: list[dict[str, Any]] = []
        self.vless_idx = -1
        self.current_exit: ExitInfo | None = None
        self.last_quota: tuple[str, str] = ("unknown", "")
        self.cancel_event = threading.Event()
        self._aux_lock = threading.Lock()
        self._aux_procs: set[subprocess.Popen[Any]] = set()

    def reset_cancel(self) -> None:
        self.cancel_event.clear()

    def is_cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def cancel(self) -> None:
        self.cancel_event.set()
        with self._aux_lock:
            procs = list(self._aux_procs)
            self._aux_procs.clear()
        for p in procs:
            _terminate_popen(p)
        self.pm.stop_all()

    def set_excluded_countries(self, countries: Iterable[str] | None) -> None:
        if countries is None:
            self.excluded_countries = {"RU", "BY", "CN", "IR", "SY"}
        else:
            self.excluded_countries = {str(c).strip().upper() for c in countries if str(c).strip()}

    # ---- hops & WARP helpers

    def load_relay_hops(self) -> list[str]:
        hops_file = paths.build_paths()["HOPS_FILE"]
        paths.seed_file_from_legacy(hops_file, "hops.txt")
        hops: list[str] = []
        seen: set[str] = set()
        if hops_file.is_file():
            try:
                for raw in hops_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                    t = re.sub(r"#.*$", "", raw).strip()
                    if t and re.match(r"^(?:http|socks5)://\S+$", t, re.I) and t.lower() not in seen:
                        seen.add(t.lower())
                        hops.append(t)
            except OSError:
                pass
        if not hops:
            hops = [
                "http://176.111.37.5:39811",
                "http://20.98.234.24:8080",
                "http://20.235.56.94:8080",
            ]
        random.shuffle(hops)
        hops.append("direct")
        self.relay_hops = hops
        self.relay_idx = -1
        return hops

    def refresh_hops(self) -> bool:
        if self.is_cancelled():
            return False
        script = SCRIPTS_DIR / "refresh_hops.py"
        if not script.is_file():
            log("[warn] refresh_hops.py not found.", "yellow")
            return False
        hops_file = paths.build_paths()["HOPS_FILE"]
        excl = ",".join(sorted(self.excluded_countries | {"T1"}))
        log("[hops] Fetching and testing fresh foreign WARP hops (~15-35s)...", "cyan")
        env = os.environ.copy()
        env["SHLUZ_DATA_DIR"] = str(paths.build_paths()["DATA_DIR"])
        # Only route refresh_hops.py through the local tunnel if it is actually live;
        # otherwise (e.g. when all WARP hops are dead) fall back to direct network
        # so hop discovery does not deadlock on a broken proxy.
        use_preproxy = "sing-box" in self.pm.procs and tunnel_probe(timeout=4, use_tun=self.use_tun)
        if use_preproxy:
            for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                        "http_proxy", "https_proxy", "all_proxy"):
                env[key] = PROXY_URL
            env["NO_PROXY"] = env["no_proxy"] = "127.0.0.1,localhost,::1"
            env["SHLUZ_PREPROXY"] = PROXY_URL
        else:
            for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                        "http_proxy", "https_proxy", "all_proxy", "SHLUZ_PREPROXY"):
                env.pop(key, None)
        proc = subprocess.Popen(
            [sys.executable, str(script), "--out", str(hops_file), "--target", "30", "--exclude", excl],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        with self._aux_lock:
            self._aux_procs.add(proc)
        try:
            while proc.poll() is None:
                if self.is_cancelled():
                    _terminate_popen(proc)
                    return False
                time.sleep(0.15)
            out_s, err_s = proc.communicate(timeout=2.0)
        finally:
            with self._aux_lock:
                self._aux_procs.discard(proc)
        if self.is_cancelled():
            return False
        paths._chown_to_real_user(hops_file)
        for line in ((out_s or "") + "\n" + (err_s or "")).splitlines():
            s = line.strip()
            if s:
                log(f"[hops] {s}", "green" if proc.returncode == 0 else "yellow")
        if proc.returncode == 0:
            self.last_hop_refresh = time.monotonic()
            self.load_relay_hops()
            return True
        self.last_hop_refresh = time.monotonic() - 540.0
        log("[warn] Could not refresh foreign hops; keeping existing list.", "yellow")
        return False

    def ensure_hops_fresh(self) -> None:
        hops_file = paths.build_paths()["HOPS_FILE"]
        paths.seed_file_from_legacy(hops_file, "hops.txt")
        needs = False
        if not hops_file.is_file():
            needs = True
        else:
            age_h = (time.time() - hops_file.stat().st_mtime) / 3600.0
            if age_h > 6:
                needs = True
            else:
                valid = sum(
                    1
                    for raw in hops_file.read_text(encoding="utf-8", errors="ignore").splitlines()
                    if re.match(r"^(?:http|socks5)://\S+$", re.sub(r"#.*$", "", raw).strip(), re.I)
                )
                if valid < 3:
                    needs = True
        if needs:
            log("[init] Foreign hops list missing or older than 6h; refreshing...", "yellow")
            self.refresh_hops()
        self.load_relay_hops()

    def register_warp_account(self) -> Path | None:
        """Register a fresh WARP device via usque (direct first, no root needed)."""
        if not USQUE_BIN.is_file():
            log(f"[err] usque binary not found at {USQUE_BIN}", "red")
            return None
        p = paths.ensure_data_dirs()
        cfgs_dir = p["CFGS_DIR"]
        usque_cfg = p["USQUE_CFG"]
        for attempt in (1, 2):
            name = f"shluz-{random.randint(100000, 999999)}"
            cand = cfgs_dir / f"rot-{time.strftime('%Y%m%d-%H%M%S')}-{attempt}.json"
            log("[warp] Registering fresh WARP device via usque...", "yellow")
            res = subprocess.run(
                [str(USQUE_BIN), "register", "-a", "-n", name, "-c", str(cand)],
                cwd=str(cfgs_dir),
                capture_output=True,
                text=True,
                timeout=25,
            )
            for line in (res.stdout + "\n" + res.stderr).splitlines()[-3:]:
                if line.strip():
                    log(f"  {line.strip()}", "gray")
            if cand.is_file():
                data = json.loads(cand.read_text(encoding="utf-8"))
                data["endpoint_v4"] = "127.0.0.1"
                data["endpoint_h2_v4"] = "127.0.0.1"
                paths.atomic_write_json(usque_cfg, data)
                try:
                    cand.unlink()
                except OSError:
                    pass
                return usque_cfg
            time.sleep(1.5)
        return None

    def start_warp_relay(self, hop_spec: str) -> bool:
        self.pm.stop("warp_relay")
        self._check_port_free(RELAY_PORT, "WARP relay", wait_sec=2.0)
        p = paths.ensure_data_dirs()
        env = os.environ.copy()
        env["SHLUZ_DATA_DIR"] = str(p["DATA_DIR"])
        relay_log = p["LOGS_DIR"] / "warp-relay.log"
        proc = self.pm.start(
            "warp_relay",
            [
                sys.executable,
                str(SCRIPTS_DIR / "warp_relay.py"),
                str(RELAY_PORT),
                hop_spec,
                "162.159.198.2",
                "443",
                "--log",
                str(relay_log),
            ],
            cwd=SCRIPTS_DIR,
            env=env,
        )
        if not wait_tcp_port(RELAY_PORT, seconds=5.0, proc=proc):
            log(f"[warn] warp_relay did not open port {RELAY_PORT}", "yellow")
            self.pm.stop("warp_relay")
            return False
        return True

    def start_usque(self) -> bool:
        self.pm.stop("usque")
        self._check_port_free(USQUE_PORT, "WARP proxy", wait_sec=2.0)
        p = paths.ensure_data_dirs()
        proc = self.pm.start(
            "usque",
            [
                str(USQUE_BIN),
                "socks",
                "-b",
                "127.0.0.1",
                "-p",
                str(USQUE_PORT),
                "--http2",
                "--always-reconnect",
                "-P",
                str(RELAY_PORT),
                "--insecure",
                "-s",
                "www.microsoft.com",
                "-k",
                "5s",
                "-c",
                str(p["USQUE_CFG"]),
            ],
            cwd=p["CFGS_DIR"],
            log_path=p["LOGS_DIR"] / "usque.log",
        )
        if not wait_tcp_port(USQUE_PORT, seconds=8.0, proc=proc):
            log(f"[warn] usque did not open port {USQUE_PORT}", "yellow")
            self.pm.stop("usque")
            return False
        return True

    def _check_port_free(self, port: int, label: str, *, wait_sec: float = 0.0) -> None:
        self.pm.cleanup_stale_pids()
        deadline = time.monotonic() + max(0.0, wait_sec)
        while True:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.3)
            try:
                in_use = s.connect_ex(("127.0.0.1", port)) == 0
            finally:
                s.close()
            if not in_use:
                return
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"Port 127.0.0.1:{port} ({label}) is already in use by another process. "
                    f"Stop Shluz or free port {port}."
                )
            time.sleep(0.05)

    def start_singbox(
        self,
        *,
        mode: str,
        vless_entries: list[dict[str, Any]] | None = None,
        default_tag: str | None = None,
    ) -> None:
        self.pm.stop("sing-box")
        self._check_port_free(PROXY_PORT, "mixed proxy", wait_sec=2.0)
        self._check_port_free(CORE_API_PORT, "Core API", wait_sec=2.0)
        p = paths.ensure_data_dirs()
        data_dir = p["DATA_DIR"]
        logs_dir = p["LOGS_DIR"]
        active_sb_cfg = p["ACTIVE_SB_CFG"]

        cfg = build_singbox_config(
            mode=mode,
            use_tun=self.use_tun,
            vless_entries=vless_entries,
            default_tag=default_tag,
        )
        paths.atomic_write_json(active_sb_cfg, cfg)
        chk = subprocess.run(
            [str(SING_BOX_BIN), "check", "-c", str(active_sb_cfg)],
            cwd=str(data_dir),
            capture_output=True,
            text=True,
        )
        if chk.returncode != 0:
            raise RuntimeError(f"sing-box check failed: {chk.stderr or chk.stdout}")

        sb_log = logs_dir / "sing-box.log"
        paths.rotate_log_if_needed(sb_log)
        proc = self.pm.start(
            "sing-box",
            [str(SING_BOX_BIN), "run", "-c", str(active_sb_cfg)],
            cwd=data_dir,
            log_path=logs_dir / "sing-box-stdout.log",
        )
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            code, _ = core_api_request("GET", "/proxies", timeout=1.5)
            if code == 200:
                paths._chown_to_real_user(sb_log)
                return
            time.sleep(0.25)
        self.pm.stop("sing-box")
        raise RuntimeError(
            "sing-box Core API did not become ready within 10s"
            + (" (TUN requires sudo/root)" if self.use_tun else "")
        )

    # ---- Proxy pool loading

    def load_proxy_entries(self, *, max_local: int = 120) -> list[dict[str, Any]]:
        """Load combined subscription, manual, and local DB entries filtered by excluded_countries."""
        sub_nodes = subscriptions.get_all_nodes(excluded_countries=self.excluded_countries)
        db_path, _ = get_local_profiles_db()
        local_nodes: list[dict[str, Any]] = []
        if db_path is not None and db_path.is_file():
            local_nodes = profile_store.load_local_profiles(
                db_path,
                vless_only=False,
                max_items=max_local,
                shuffle=False,
                excluded_countries=self.excluded_countries,
            )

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
            combined.append(entry)
        return combined

    def has_proxy_nodes(self) -> bool:
        if subscriptions.get_all_nodes(excluded_countries=self.excluded_countries):
            return True
        db_path, _ = get_local_profiles_db()
        return bool(db_path is not None and db_path.is_file())

    # ---- Mode boot

    def boot_warp(self) -> bool:
        self.active_mode = "warp"
        self.pm.stop("sing-box")
        self.pm.stop("usque")
        self.pm.stop("warp_relay")
        self.ensure_hops_fresh()
        usque_cfg = paths.build_paths()["USQUE_CFG"]
        paths.seed_file_from_legacy(usque_cfg, "usque-config.json")
        if not usque_cfg.is_file():
            if not self.register_warp_account():
                log("[warn] Failed to register initial WARP account.", "yellow")
                return False
        self.relay_idx = 0
        try:
            if not self.start_warp_relay(self.relay_hops[0]):
                return False
            if not self.start_usque():
                self.pm.stop("warp_relay")
                return False
            self.start_singbox(mode="warp")
        except RuntimeError as exc:
            log(f"[warn] WARP startup failed: {exc}", "yellow")
            self.pm.stop("usque")
            self.pm.stop("warp_relay")
            return False
        log(
            f"[init] WARP + sing-box active ({'TUN' if self.use_tun else f'PROXY {PROXY_URL}'}, hop={self.relay_hops[0]})",
            "green",
        )
        return True

    def _sweep_live_vless(self, entries: list[dict[str, Any]], timeout_ms: int = 4000) -> list[dict[str, Any]]:
        """Concurrently probe loaded nodes via Core API, recording latency and keeping offline nodes."""
        if not entries:
            return []
        results = health_check.check_nodes(
            entries,
            url="https://opencode.ai/zen/v1/models",
            timeout_ms=timeout_ms,
            max_workers=min(32, len(entries)),
            core_api_port=CORE_API_PORT,
        )
        updated = health_check.apply_health_results(entries, results)
        alive = [e for e in updated if e.get("live")]
        offline = [e for e in updated if not e.get("live")]
        alive.sort(key=lambda e: int(e.get("latency") or 999999))
        return alive + offline

    def boot_vless(
        self,
        *,
        target_tag: str | None = None,
        skip_sweep: bool = False,
        entries: list[dict[str, Any]] | None = None,
    ) -> bool:
        self.active_mode = "vless"
        self.pm.stop("sing-box")
        self.pm.stop("usque")
        self.pm.stop("warp_relay")
        log("[vless] Loading proxy pool (subscriptions + local store)...", "cyan")
        raw_entries = list(entries) if entries is not None else self.load_proxy_entries()
        if target_tag and not any((e.get("tag") or e.get("outbound", {}).get("tag")) == target_tag for e in raw_entries):
            # Include disabled/excluded target node if user explicitly asked for it
            all_sub = subscriptions.get_all_nodes(excluded_countries=[], include_disabled=True)
            for e in all_sub:
                if (e.get("tag") or e.get("outbound", {}).get("tag")) == target_tag:
                    raw_entries.insert(0, e)
                    break

        if not raw_entries:
            log("[err] No usable proxy profiles found.", "red")
            return False
        valid = validate_vless_entries(raw_entries, use_tun=self.use_tun)
        if not valid:
            log("[err] No proxy profiles passed sing-box check.", "red")
            return False
        self.vless_entries = valid
        self.vless_idx = -1
        try:
            self.start_singbox(mode="vless", vless_entries=self.vless_entries, default_tag=target_tag)
        except RuntimeError as exc:
            log(f"[err] Proxy sing-box startup failed: {exc}", "red")
            return False

        if skip_sweep:
            log(
                f"[init] Proxy pool + sing-box active ({len(self.vless_entries)} nodes loaded, {'TUN' if self.use_tun else f'PROXY {PROXY_URL}'})",
                "green",
            )
            return True

        log(f"[vless] Sweeping {len(self.vless_entries)} nodes in parallel for live opencode.ai reachability...", "cyan")
        if self.is_cancelled():
            return False
        swept = self._sweep_live_vless(self.vless_entries, timeout_ms=3000)
        if self.is_cancelled():
            return False
        self.vless_entries = swept
        live_cnt = sum(1 for e in swept if e.get("live"))
        if live_cnt:
            log(
                f"[init] Proxy pool + sing-box active ({live_cnt} LIVE nodes ready, {'TUN' if self.use_tun else f'PROXY {PROXY_URL}'})",
                "green",
            )
        else:
            log(
                f"[warn] Parallel sweep found 0 instant replies; keeping {len(self.vless_entries)} loaded nodes for sequential try.",
                "yellow",
            )
        return True

    # ---- Rotation

    def wait_warp_tunnel(self, seconds: float = 6.5, via: str = "") -> ExitInfo | None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.is_cancelled():
                return None
            info = get_exit_info(require_warp=True, via=via, timeout=4)
            if self.is_cancelled():
                return None
            if info:
                return info
            time.sleep(0.45)
        return None

    def rotate_warp(self, old_block: str = "", max_tries: int | None = None, check_quota: bool | None = None) -> ExitInfo | None:
        tries = max_tries if max_tries is not None else self.max_tries
        do_quota = self.check_quota if check_quota is None else check_quota
        tried = {old_block} if old_block else set()
        same_count = 0
        quota_fails = 0
        timeout_streak = 0
        excluded_skips = 0
        hops_tried = 0
        foreign_count = sum(1 for h in self.relay_hops if h != "direct")
        auto_has_vless = self.requested_mode == "auto" and self.has_proxy_nodes()
        if auto_has_vless:
            tries = min(tries, 3)

        round_no = 0
        while not self.is_cancelled():
            round_no += 1
            for attempt in range(1, tries + 1):
                if self.is_cancelled():
                    return None
                if same_count >= 3 or quota_fails >= 4:
                    if self.register_warp_account():
                        same_count = 0
                        quota_fails = 0

                if auto_has_vless and timeout_streak >= 2:
                    log("[auto] WARP hops timed out; switching quickly to proxy pool...", "yellow")
                    return None

                if (
                    not auto_has_vless
                    and (timeout_streak >= 5 or (foreign_count > 0 and hops_tried >= foreign_count))
                    and (time.monotonic() - self.last_hop_refresh >= 600 or self.last_hop_refresh == 0)
                ):
                    log("[rot] Foreign hops exhausted/timed out; fetching fresh hops...", "yellow")
                    if self.refresh_hops():
                        timeout_streak = 0
                        hops_tried = 0
                        excluded_skips = 0
                        foreign_count = sum(1 for h in self.relay_hops if h != "direct")

                if self.is_cancelled():
                    return None

                if self.relay_hops:
                    self.relay_idx = (self.relay_idx + 1) % len(self.relay_hops)
                    hop = self.relay_hops[self.relay_idx]
                    if hop != "direct":
                        hops_tried += 1
                    log(f"[warp {attempt}/{tries}] Trying WARP via {hop}...", "cyan")
                    try:
                        if not self.start_warp_relay(hop):
                            timeout_streak += 1
                            continue
                    except RuntimeError as exc:
                        log(f"[warp {attempt}/{tries}] Relay error: {exc}", "yellow")
                        timeout_streak += 1
                        continue
                else:
                    hop = "direct"

                if self.is_cancelled():
                    return None
                self.pm.stop("usque")
                time.sleep(0.25)
                try:
                    if not self.start_usque():
                        timeout_streak += 1
                        continue
                except RuntimeError as exc:
                    log(f"[warp {attempt}/{tries}] usque error: {exc}", "yellow")
                    timeout_streak += 1
                    continue

                info = self.wait_warp_tunnel(seconds=6.5 if auto_has_vless else 10.0, via=hop)
                if self.is_cancelled():
                    return None
                if not info:
                    log(f"[warp {attempt}/{tries}] Tunnel connect timed out, trying next hop...", "yellow")
                    timeout_streak += 1
                    continue
                timeout_streak = 0
                drop_connections()

                if info.loc.upper() in self.excluded_countries and excluded_skips < max(1, foreign_count):
                    excluded_skips += 1
                    log(f"[warp {attempt}/{tries}] Landed on excluded loc={info.loc} ({info.format()}), trying next hop...", "yellow")
                    continue

                if info.block in tried:
                    log(f"[warp {attempt}/{tries}] Same /64 block ({info.block}), trying next hop...", "yellow")
                    same_count += 1
                    continue
                burned_until = dead_exit_until(info.block)
                if burned_until:
                    mins = max(1, int((burned_until - time.time()) // 60))
                    log(f"[warp {attempt}/{tries}] Exit {info.block} spent its free allowance recently, skipping probe (~{mins} min left)...", "yellow")
                    tried.add(info.block)
                    quota_fails += 1
                    continue
                tried.add(info.block)
                same_count = 0

                if not do_quota:
                    self.last_quota = ("unknown", "skipped")
                    log(f"[warp] Switched to {info.format()}", "green")
                    return info

                log(f"[probe {attempt}/{tries}] Checking OpenCode quota on {info.format()}...", "cyan")
                kind, detail = test_quota(self.cli_bin, use_tun=self.use_tun, cancel_event=self.cancel_event)
                if kind == "cancelled" or self.is_cancelled():
                    return None
                self.last_quota = (kind, detail)
                log(f"[probe] {info.format()} -> {kind} ({detail})", "green" if kind == "ok" else "yellow")
                if kind in ("ok", "capacity", "unknown"):
                    return info
                if kind in ("quota", "abuse"):
                    mark_dead_exit(info.block, kind)
                quota_fails += 1

            if auto_has_vless or self.is_cancelled():
                return None

            log(
                f"[rot] No working WARP found after {tries} tries (round {round_no}); "
                "performing full WARP refresh (re-register + refresh hops) and retrying...",
                "yellow",
            )
            self.register_warp_account()
            if self.is_cancelled():
                return None
            refreshed = self.refresh_hops()
            if self.is_cancelled():
                return None
            if not refreshed:
                for _ in range(4):
                    if self.is_cancelled():
                        return None
                    time.sleep(0.5)
            tried = {old_block} if old_block else set()
            same_count = 0
            quota_fails = 0
            timeout_streak = 0
            excluded_skips = 0
            hops_tried = 0
            foreign_count = sum(1 for h in self.relay_hops if h != "direct")

        return None

    def rotate_vless(self, old_block: str = "", max_tries: int | None = None, check_quota: bool | None = None) -> ExitInfo | None:
        if self.is_cancelled():
            return None
        tries = max_tries if max_tries is not None else self.max_tries
        do_quota = self.check_quota if check_quota is None else check_quota
        if not self.vless_entries:
            if not self.boot_vless():
                return None

        tried_blocks = {old_block} if old_block else set()
        tried_tags: set[str] = set()
        swept_once = False
        attempt = 0

        while attempt < tries:
            if self.is_cancelled():
                return None
            live_indices = [
                i for i, e in enumerate(self.vless_entries)
                if e.get("live") and e["outbound"]["tag"] not in tried_tags
            ]
            if not live_indices:
                # If we had a live pool that got exhausted, run one fast re-sweep instead of crawling 100+ dead nodes
                any_live_at_all = any(e.get("live") for e in self.vless_entries)
                if not swept_once and "sing-box" in self.pm.procs:
                    swept_once = True
                    log("[vless] Re-sweeping pool for fresh live nodes...", "cyan")
                    self.vless_entries = self._sweep_live_vless(self.vless_entries, timeout_ms=3000)
                    if self.is_cancelled():
                        return None
                    live_indices = [
                        i for i, e in enumerate(self.vless_entries)
                        if e.get("live") and e["outbound"]["tag"] not in tried_tags
                    ]
                    if not live_indices:
                        # Allow cycling back to still-live nodes even if visited earlier
                        live_indices = [i for i, e in enumerate(self.vless_entries) if e.get("live")]
                        tried_tags.clear()
                        tried_blocks.clear()
                elif any_live_at_all:
                    # Only live nodes exist and we already tried them; stop cleanly
                    break
                else:
                    # No live nodes known from sweep: try up to 5 untried sequentially
                    live_indices = [
                        i for i, e in enumerate(self.vless_entries)
                        if e["outbound"]["tag"] not in tried_tags
                    ][:5]

            if not live_indices:
                break

            # Advance round-robin from current vless_idx within live_indices
            next_idx = next((i for i in live_indices if i > self.vless_idx), live_indices[0])
            self.vless_idx = next_idx
            entry = self.vless_entries[self.vless_idx]
            tag = entry["outbound"]["tag"]
            tried_tags.add(tag)
            attempt += 1

            total_plan = min(tries, max(attempt, len(tried_tags) + len(live_indices) - 1))
            label = f"{tag} ({entry['name'][:36]})"
            log(f"[vless {attempt}/{total_plan}] Switching to {label}...", "cyan")

            code, body = core_api_request("PUT", "/proxies/proxy", {"name": tag}, timeout=3.0)
            if code not in (200, 204):
                log(f"[vless {attempt}/{total_plan}] Core API select failed ({code}): {body[:80]}", "yellow")
                continue
            drop_connections()
            time.sleep(0.2)
            if self.is_cancelled():
                return None

            info = get_exit_info(require_warp=False, via=tag, timeout=5)
            if self.is_cancelled():
                return None
            if not info:
                entry["live"] = False
                log(f"[vless {attempt}/{total_plan}] Node {tag} timed out / dead, trying next...", "yellow")
                continue

            if info.loc.upper() in self.excluded_countries:
                log(f"[vless {attempt}/{total_plan}] Excluded loc={info.loc} ({info.format()}), skipping...", "yellow")
                continue

            if info.block in tried_blocks and len(live_indices) > 1:
                log(f"[vless {attempt}/{total_plan}] Duplicate IP/block ({info.block}), trying next...", "yellow")
                continue
            burned_until = dead_exit_until(info.block)
            if burned_until:
                mins = max(1, int((burned_until - time.time()) // 60))
                tried_blocks.add(info.block)
                log(f"[vless {attempt}/{total_plan}] Exit {info.block} spent its free allowance recently, skipping (~{mins} min left)...", "yellow")
                continue
            tried_blocks.add(info.block)

            if not do_quota:
                self.last_quota = ("unknown", "skipped")
                log(f"[vless] Switched to {info.format()}", "green")
                return info

            log(f"[probe {attempt}/{total_plan}] Checking OpenCode quota on {info.format()}...", "cyan")
            kind, detail = test_quota(self.cli_bin, use_tun=self.use_tun, cancel_event=self.cancel_event)
            if kind == "cancelled" or self.is_cancelled():
                return None
            self.last_quota = (kind, detail)
            log(f"[probe] {info.format()} -> {kind} ({detail})", "green" if kind == "ok" else "yellow")
            if kind in ("ok", "capacity", "unknown"):
                return info
            if kind in ("quota", "abuse"):
                mark_dead_exit(info.block, kind)

        return None

    def rotate_until_quota(self, old_block: str = "", max_tries: int | None = None, check_quota: bool | None = None) -> ExitInfo | None:
        if self.is_cancelled():
            return None
        if self.active_mode == "warp":
            res = self.rotate_warp(old_block=old_block, max_tries=max_tries, check_quota=check_quota)
            if res or self.is_cancelled():
                return res
            if self.requested_mode == "auto" and self.has_proxy_nodes():
                log("[auto] WARP rotation did not yield clean quota; falling back to proxy pool!", "yellow")
                if self.boot_vless():
                    return self.rotate_vless(old_block=old_block, max_tries=max_tries, check_quota=check_quota)
            return None
        res = self.rotate_vless(old_block=old_block, max_tries=max_tries, check_quota=check_quota)
        if res or self.is_cancelled():
            return res
        if self.requested_mode == "auto" and not self.use_tun:
            log("[auto] Proxy pool exhausted; trying WARP rescue!", "yellow")
            prev_mode = self.active_mode
            self.active_mode = "warp"
            if self.boot_warp():
                rescue = self.rotate_warp(old_block=old_block, max_tries=max_tries, check_quota=check_quota)
                if rescue or self.is_cancelled():
                    return rescue
            self.active_mode = prev_mode
        return None

    def startup(self, *, node_tag: str | None = None) -> ExitInfo | None:
        if self.is_cancelled():
            return None
        if node_tag:
            self.active_mode = "vless"
        elif self.requested_mode == "auto":
            self.active_mode = "warp"
        else:
            self.active_mode = self.requested_mode

        if node_tag:
            if not self.boot_vless(target_tag=node_tag, skip_sweep=True):
                return None
            if self.is_cancelled():
                return None
            code, _ = core_api_request("PUT", "/proxies/proxy", {"name": node_tag}, timeout=3.0)
            if code not in (200, 204):
                return None
            drop_connections()
            info = get_exit_info(require_warp=False, via=node_tag, timeout=6)
            if not info or self.is_cancelled():
                return None
            if self.check_quota:
                kind, detail = test_quota(self.cli_bin, use_tun=self.use_tun, cancel_event=self.cancel_event)
                if kind == "cancelled" or self.is_cancelled():
                    return None
                self.last_quota = (kind, detail)
            return info

        if self.active_mode == "warp":
            if self.boot_warp():
                if self.is_cancelled():
                    return None
                info = self.wait_warp_tunnel(seconds=6.0, via=self.relay_hops[0] if self.relay_hops else "direct")
                if self.is_cancelled():
                    return None
                if info and info.loc.upper() not in self.excluded_countries:
                    if not self.check_quota:
                        self.last_quota = ("unknown", "skipped")
                        return info
                    log(f"[probe] Checking OpenCode quota on {info.format()}...", "cyan")
                    kind, detail = test_quota(self.cli_bin, use_tun=self.use_tun, cancel_event=self.cancel_event)
                    if kind == "cancelled" or self.is_cancelled():
                        return None
                    self.last_quota = (kind, detail)
                    log(f"[probe] {info.format()} -> {kind} ({detail})", "green" if kind == "ok" else "yellow")
                    if kind in ("ok", "capacity", "unknown"):
                        return info
                    if kind in ("quota", "abuse"):
                        mark_dead_exit(info.block, kind)
                    log("[probe] Quota spent on initial IP; searching clean /64...", "yellow")
                    return self.rotate_until_quota(old_block=info.block)
                log("[warn] Initial WARP hop timed out or landed in excluded region; rotating...", "yellow")
                return self.rotate_until_quota()
            elif self.requested_mode == "auto" and self.has_proxy_nodes() and not self.is_cancelled():
                log("[auto] WARP boot failed; switching to proxy pool!", "yellow")
                if self.boot_vless():
                    return self.rotate_vless()
            return None
        else:
            if self.boot_vless():
                return self.rotate_vless()
            return None


# --------------------------------------------------------------------------- Non-blocking keyboard helper (EN + RU)

KEY_MAP = {
    "r": "R", "к": "R",
    "c": "C", "с": "C",
    "x": "X", "ч": "X",
    "i": "I", "ш": "I",
    "u": "U", "г": "U",
    "m": "M", "ь": "M",
    "l": "L", "д": "L",
    "q": "Q", "й": "Q",
}


class RawTerminal:
    def __init__(self) -> None:
        self.fd = sys.stdin.fileno() if sys.stdin.isatty() else -1
        self.old = None

    def __enter__(self) -> "RawTerminal":
        if self.fd >= 0 and termios is not None and tty is not None:
            self.old = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)
        return self

    def __exit__(self, *args: Any) -> None:
        if self.fd >= 0 and self.old is not None and termios is not None:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)

    def read_key(self, timeout: float = 0.0) -> str | None:
        if self.fd < 0:
            if timeout > 0:
                time.sleep(timeout)
            return None
        import select as _select
        r, _, _ = _select.select([self.fd], [], [], timeout)
        if not r:
            return None
        try:
            ch = sys.stdin.read(1)
        except Exception:
            return None
        return KEY_MAP.get(ch.lower())


# --------------------------------------------------------------------------- Main

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Shluz Linux Launcher & Rotator")
    p.add_argument("--mode", choices=["auto", "warp", "vless"], default="auto", help="Backend mode (default: auto)")
    tun_grp = p.add_mutually_exclusive_group()
    tun_grp.add_argument("--tun", action="store_true", help="Use sing-box TUN isolation (requires root/sudo)")
    tun_grp.add_argument("--no-tun", action="store_true", help="Use local proxy 127.0.0.1:10808 without TUN/root")
    p.add_argument("--no-app", action="store_true", help="Do not launch OpenCode Desktop GUI")
    p.add_argument("--check-only", action="store_true", help="Verify tunnel + quota once, then clean up and exit")
    p.add_argument("--skip-quota", action="store_true", help="Skip opencode-cli quota probe (exit IP check only)")
    p.add_argument("--max-tries", type=int, default=15, help="Max rotation attempts per pass (default: 15)")
    return p.parse_args()


def main() -> int:
    paths.ensure_data_dirs()
    args = parse_args()

    if args.tun and not IS_WINDOWS and os.geteuid() != 0:
        log("[err] --tun requires root privileges. Run with sudo or omit --tun for zero-root proxy mode.", "red")
        return 1
    use_tun = True if args.tun else (False if args.no_tun else ((not IS_WINDOWS) and os.geteuid() == 0))

    if not SING_BOX_BIN.is_file():
        log(f"[err] sing-box binary not found at {SING_BOX_BIN}", "red")
        return 1

    rot = Rotator(
        mode=args.mode,
        use_tun=use_tun,
        max_tries=args.max_tries,
        check_quota=not args.skip_quota,
    )

    def _sig_handler(signum: int, frame: Any) -> None:
        log(f"[fin] Caught signal {signum}; stopping...", "yellow")
        sys.exit(0)

    signal.signal(signal.SIGINT, _sig_handler)
    signal.signal(signal.SIGTERM, _sig_handler)

    try:
        log(
            f"=== Shluz Linux (mode={args.mode}, net={'TUN' if use_tun else 'PROXY'}, user={REAL_USER}) ===",
            "cyan",
        )
        if not args.check_only and not args.no_app:
            stop_opencode_app(rot.cli_bin)

        current_exit = rot.startup()

        if args.check_only:
            if current_exit:
                log(f"[CHECK OK] Active mode={rot.active_mode}, exit={current_exit.format()}", "green")
                return 0
            log("[CHECK FAILED] Could not establish working exit with quota.", "red")
            return 1

        quit_before_launch = False
        with RawTerminal() as term:
            while not current_exit:
                log("[warn] Could not find an exit IP with free OpenCode quota yet.", "red")
                if term.fd < 0:
                    log("[err] Non-interactive stdin; cannot prompt for retry. Exiting.", "red")
                    return 1
                print(
                    "  Options: [R] Retry  [M] Switch WARP/VLESS  [U] Refresh hops/nodes  [L] Launch anyway  [Q] Quit",
                    flush=True,
                )
                choice = None
                while not choice:
                    choice = term.read_key(timeout=0.5)
                if choice == "Q":
                    quit_before_launch = True
                    break
                if choice == "L":
                    current_exit = get_exit_info(require_warp=(rot.active_mode == "warp"), timeout=6)
                    log(f"[warn] Launching without verified quota on {current_exit.format() if current_exit else 'none'}", "yellow")
                    break
                if choice == "M":
                    if rot.active_mode == "warp":
                        if rot.boot_vless():
                            current_exit = rot.rotate_vless()
                    else:
                        if rot.boot_warp():
                            current_exit = rot.rotate_warp()
                elif choice == "U":
                    if rot.active_mode == "warp":
                        rot.refresh_hops()
                        current_exit = rot.rotate_until_quota()
                    else:
                        if rot.boot_vless():
                            current_exit = rot.rotate_vless()
                elif choice == "R":
                    current_exit = rot.rotate_until_quota()

            if quit_before_launch:
                return 0

            rot.current_exit = current_exit
            log(f"[start] Quota ready [{rot.active_mode.upper()}] on {current_exit.format() if current_exit else 'none'}", "green")
            if not args.no_app:
                start_opencode_app(rot.app_bin, use_tun=use_tun)

            log_pos = OPENCODE_LOG.stat().st_size if OPENCODE_LOG.is_file() else 0
            last_rotate = 0.0
            last_db_check = time.monotonic()

            print("", flush=True)
            print("============================================================", flush=True)
            print(f"  SHLUZ LINUX ROTATOR [{rot.active_mode.upper()} | {'TUN' if use_tun else f'PROXY {PROXY_URL}'}]", flush=True)
            print("  KEYS (EN/RU): [R] Rotate+Quota (no restart)  [C] Check quota", flush=True)
            print("                [X] Rotate+Restart OpenCode    [I] Show IP", flush=True)
            print("                [M] Switch WARP <-> VLESS      [U] Refresh hops/nodes", flush=True)
            print("                [Q] Quit", flush=True)
            print("============================================================", flush=True)
            log("[watch] Monitoring opencode.log & drafts.sqlite for quota limits...", "gray")

            while True:
                key = term.read_key(timeout=0.8)
                if key == "Q":
                    log("[fin] Stopped by user ([Q]).", "yellow")
                    break
                elif key == "I":
                    e = get_exit_info(require_warp=(rot.active_mode == "warp"), timeout=6)
                    log(f"[info] Mode={rot.active_mode.upper()} | Exit: {e.format() if e else 'none'}", "cyan")
                elif key == "M":
                    if rot.active_mode == "warp":
                        log("[mode] Switching WARP -> VLESS proxy pool...", "cyan")
                        if rot.boot_vless():
                            new_e = rot.rotate_vless()
                            if new_e:
                                rot.current_exit = new_e
                                clear_free_limit_banner()
                                log(f"[OK] Switched to VLESS: {new_e.format()}", "green")
                    else:
                        log("[mode] Switching VLESS proxy pool -> WARP...", "cyan")
                        if rot.boot_warp():
                            new_e = rot.rotate_warp()
                            if new_e:
                                rot.current_exit = new_e
                                clear_free_limit_banner()
                                log(f"[OK] Switched to WARP: {new_e.format()}", "green")
                elif key == "U":
                    if rot.active_mode == "warp":
                        if rot.refresh_hops():
                            log(f"[hops] Loaded {len(rot.relay_hops) - 1} foreign hops; ready for [R]/[X].", "green")
                    else:
                        if rot.boot_vless():
                            log(f"[vless] Reloaded {len(rot.vless_entries)} proxy nodes; ready for [R]/[X].", "green")
                elif key == "C":
                    e = get_exit_info(require_warp=(rot.active_mode == "warp"), timeout=6)
                    log(f"[probe] Checking quota on {e.format() if e else 'none'}...", "cyan")
                    kind, detail = test_quota(rot.cli_bin, use_tun=use_tun)
                    log_pos = OPENCODE_LOG.stat().st_size if OPENCODE_LOG.is_file() else 0
                    log(f"[probe] Result: {kind} ({detail})", "green" if kind == "ok" else "yellow")
                elif key == "R":
                    old_blk = rot.current_exit.block if rot.current_exit else ""
                    new_e = rot.rotate_until_quota(old_block=old_blk)
                    log_pos = OPENCODE_LOG.stat().st_size if OPENCODE_LOG.is_file() else 0
                    last_rotate = time.monotonic()
                    if new_e:
                        rot.current_exit = new_e
                        clear_free_limit_banner()
                        log(f"[OK] New exit with quota ready (no restart): {new_e.format()}", "green")
                    else:
                        log("[warn] No clean exit found on this pass; press [R] or [M] to switch mode.", "red")
                elif key == "X":
                    old_blk = rot.current_exit.block if rot.current_exit else ""
                    new_e = rot.rotate_until_quota(old_block=old_blk)
                    last_rotate = time.monotonic()
                    if new_e:
                        rot.current_exit = new_e
                        if not args.no_app:
                            stop_opencode_app(rot.cli_bin)
                            start_opencode_app(rot.app_bin, use_tun=use_tun)
                        log_pos = OPENCODE_LOG.stat().st_size if OPENCODE_LOG.is_file() else 0
                        log(f"[OK] Reopened on {new_e.format()}", "green")
                    else:
                        log_pos = OPENCODE_LOG.stat().st_size if OPENCODE_LOG.is_file() else 0

                if OPENCODE_LOG.is_file():
                    try:
                        size = OPENCODE_LOG.stat().st_size
                        if size < log_pos:
                            log_pos = 0
                        if size > log_pos:
                            with OPENCODE_LOG.open("r", encoding="utf-8", errors="ignore") as fh:
                                fh.seek(log_pos)
                                chunk = fh.read()
                                log_pos = fh.tell()
                            if LIMIT_RE.search(chunk) and (time.monotonic() - last_rotate > 15):
                                last_rotate = time.monotonic()
                                log("[limit] Caught Free usage limit reached -> rotating...", "yellow")
                                if not args.no_app:
                                    stop_opencode_app(rot.cli_bin)
                                clear_free_limit_banner()
                                old_blk = rot.current_exit.block if rot.current_exit else ""
                                new_e = rot.rotate_until_quota(old_block=old_blk)
                                if new_e:
                                    rot.current_exit = new_e
                                    if not args.no_app:
                                        start_opencode_app(rot.app_bin, use_tun=use_tun)
                                    log_pos = OPENCODE_LOG.stat().st_size if OPENCODE_LOG.is_file() else 0
                                    log(f"[OK] Reopened OpenCode on {new_e.format()}", "green")
                                else:
                                    log("[warn] Auto-rotation could not find clean quota; press [R] or [M].", "red")
                    except OSError:
                        pass

                if (time.monotonic() - last_db_check >= 3.0) and (time.monotonic() - last_rotate > 15):
                    last_db_check = time.monotonic()
                    if has_free_limit_banner():
                        last_rotate = time.monotonic()
                        log("[limit] Detected free-limit banner in drafts.sqlite -> clearing, rotating & restarting...", "yellow")
                        if not args.no_app:
                            stop_opencode_app(rot.cli_bin)
                        clear_free_limit_banner()
                        old_blk = rot.current_exit.block if rot.current_exit else ""
                        new_e = rot.rotate_until_quota(old_block=old_blk)
                        if new_e:
                            rot.current_exit = new_e
                            if not args.no_app:
                                start_opencode_app(rot.app_bin, use_tun=use_tun)
                            log_pos = OPENCODE_LOG.stat().st_size if OPENCODE_LOG.is_file() else 0
                            log(f"[OK] Auto-reset complete on {new_e.format()}", "green")
                        else:
                            log("[warn] Auto-reset could not find clean quota; press [R] or [M].", "red")
    except Exception as exc:
        log(f"[err] {exc}", "red")
        return 1
    finally:
        log("[fin] Stopping Shluz components...", "yellow")
        rot.pm.stop_all()
        log("[fin] Stopped.", "gray")

    return 0


if __name__ == "__main__":
    sys.exit(main())
