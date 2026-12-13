#!/usr/bin/env python3
"""OpenCode WARP / Throne VLESS — Linux launcher, IP rotator & quota auto-resetter.

Linux port of OpenCode-WARP-Portable (warp/run.ps1) tailored for Arch/CachyOS:
- Supports WARP (usque MASQUE + warp_relay foreign hops + IPv6 /64 rotation)
- Supports Throne VLESS (read-only extraction from ~/.config/Throne/config/throne.db
  with instant Clash API outbound switching)
- Auto-fallback from WARP -> Throne VLESS when --mode auto (default)
- Supports both TUN mode (--tun, requires root) and zero-root proxy mode (default when non-root)
- Pre-launch real OpenCode quota verification via opencode-cli --standalone
- Live monitoring of opencode.log and drafts.sqlite (free-limit banner auto-clear)
- Tracks only its own PIDs so existing agvpn / Throne / xray processes are never disturbed.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import select
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

IS_WINDOWS = sys.platform == "win32"
if not IS_WINDOWS:
    import pwd
    import termios
    import tty
else:
    pwd = None  # type: ignore[assignment]
    termios = None  # type: ignore[assignment]
    tty = None  # type: ignore[assignment]

# --------------------------------------------------------------------------- paths & env

WARP_DIR = Path(__file__).resolve().parent
BIN_DIR = WARP_DIR / "bin"
SCRIPTS_DIR = WARP_DIR / "scripts"
CFGS_DIR = WARP_DIR / "configs"
LOGS_DIR = WARP_DIR / "logs"
CERTS_DIR = WARP_DIR / "certs"

LOGS_DIR.mkdir(parents=True, exist_ok=True)
CFGS_DIR.mkdir(parents=True, exist_ok=True)

_EXE = ".exe" if IS_WINDOWS else ""
SING_BOX_BIN = BIN_DIR / f"sing-box{_EXE}"
USQUE_BIN = BIN_DIR / f"usque{_EXE}"
USQUE_CFG = CFGS_DIR / "usque-config.json"
ACTIVE_SB_CFG = CFGS_DIR / "sing-box-active.json"
HOPS_FILE = CFGS_DIR / "hops.txt"
PID_FILE = LOGS_DIR / "pids.json"
LOG_FILE = LOGS_DIR / "rotator.log"

CLASH_API = "http://127.0.0.1:9091"
PROXY_PORT = 10808
PROXY_URL = f"http://127.0.0.1:{PROXY_PORT}"
USQUE_PORT = 40000
RELAY_PORT = 4443

sys.path.insert(0, str(SCRIPTS_DIR))
import throne_vless  # noqa: E402


def _resolve_real_user() -> tuple[str, Path, int, int]:
    if IS_WINDOWS or pwd is None:
        return os.environ.get("USERNAME", "user"), Path.home(), 0, 0
    sudo_user = os.environ.get("SUDO_USER")
    if os.geteuid() == 0 and sudo_user:
        try:
            pw = pwd.getpwnam(sudo_user)
            return pw.pw_name, Path(pw.pw_dir), pw.pw_uid, pw.pw_gid
        except KeyError:
            pass
    pw = pwd.getpwuid(os.getuid())
    return pw.pw_name, Path(pw.pw_dir), pw.pw_uid, pw.pw_gid


REAL_USER, REAL_HOME, REAL_UID, REAL_GID = _resolve_real_user()


def _chown_to_real_user(path: Path) -> None:
    """Ensure files/dirs created under sudo remain writable by the desktop user."""
    if IS_WINDOWS or os.geteuid() != 0 or REAL_UID == 0:
        return
    try:
        os.chown(path, REAL_UID, REAL_GID)
    except OSError:
        pass


def _write_text_owned(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    _chown_to_real_user(path)

OPENCODE_APP_CANDIDATES = [
    REAL_HOME / ".local" / "bin" / "opencode-desktop-linux-x86_64.AppImage",
    Path("/usr/bin/opencode-desktop"),
    Path("/opt/OpenCode/ai.opencode"),
]
OPENCODE_LOG = REAL_HOME / ".local" / "share" / "opencode" / "log" / "opencode.log"
DRAFTS_DB = REAL_HOME / ".config" / "ai.opencode.desktop" / "drafts.sqlite"
THRONE_DB = REAL_HOME / ".config" / "Throne" / "config" / "throne.db"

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
    try:
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        _chown_to_real_user(LOG_FILE)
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

class ProcessManager:
    """Tracks ONLY processes spawned by this tool so other system VPNs remain untouched."""

    def __init__(self) -> None:
        self.procs: dict[str, subprocess.Popen[Any]] = {}

    def _save_pids(self) -> None:
        data: dict[str, int] = {}
        for name, proc in list(self.procs.items()):
            if proc.poll() is None:
                data[name] = proc.pid
        try:
            _write_text_owned(PID_FILE, json.dumps(data, indent=2))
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
        stdout_f = open(log_path, "ab") if log_path else subprocess.DEVNULL
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=env,
            stdout=stdout_f,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        if stdout_f is not subprocess.DEVNULL:
            stdout_f.close()
            if log_path is not None:
                _chown_to_real_user(log_path)
        self.procs[name] = proc
        self._save_pids()
        return proc

    def stop(self, name: str) -> None:
        proc = self.procs.pop(name, None)
        if proc is not None and proc.poll() is None:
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
        self._save_pids()

    def stop_all(self) -> None:
        for name in list(self.procs.keys()):
            self.stop(name)
        if PID_FILE.exists():
            try:
                PID_FILE.unlink()
            except OSError:
                pass


# --------------------------------------------------------------------------- network helpers

def wait_tcp_port(port: int, seconds: float = 8.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.4)
        try:
            s.connect(("127.0.0.1", port))
            return True
        except OSError:
            time.sleep(0.15)
        finally:
            s.close()
    return False


def clash_api_request(method: str, path: str, payload: dict[str, Any] | None = None, timeout: float = 3.0) -> tuple[int, str]:
    url = f"{CLASH_API}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="ignore")
    except Exception as exc:
        return 0, str(exc)


def drop_connections() -> None:
    clash_api_request("DELETE", "/connections", timeout=2.0)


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
) -> dict[str, Any]:
    """Generate sing-box 1.14 config for WARP or Throne VLESS, with or without TUN."""
    opencode_strategy = "ipv6_only" if mode == "warp" else "prefer_ipv4"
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
        tags = [e["outbound"]["tag"] for e in entries]
        target_outbound = "proxy"
        outbounds.append(
            {
                "type": "selector",
                "tag": "proxy",
                "outbounds": tags if tags else ["direct"],
                "default": tags[0] if tags else "direct",
            }
        )
        for e in entries:
            outbounds.append(e["outbound"])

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
            "process_name": ["usque", "python3", "python", "sing-box", "xray"],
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
        "log": {"level": "warn", "output": "logs/sing-box.log", "timestamp": True},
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
            "auto_detect_interface": True,
            "default_domain_resolver": {"server": "local"},
            "rules": rules,
            "final": "direct",
        },
        "experimental": {
            "clash_api": {
                "external_controller": "127.0.0.1:9091",
                "default_mode": "rule",
            }
        },
    }


def validate_vless_entries(entries: list[dict[str, Any]], use_tun: bool) -> list[dict[str, Any]]:
    """Filter out any malformed Throne outbound that sing-box check rejects."""
    if not entries:
        return []
    # Fast path: check entire batch at once
    cfg = build_singbox_config(mode="vless", use_tun=use_tun, vless_entries=entries)
    _write_text_owned(ACTIVE_SB_CFG, json.dumps(cfg, ensure_ascii=False, indent=2))
    res = subprocess.run(
        [str(SING_BOX_BIN), "check", "-c", str(ACTIVE_SB_CFG)],
        cwd=str(WARP_DIR),
        capture_output=True,
        text=True,
    )
    if res.returncode == 0:
        return entries

    # Fallback: check individually to isolate valid outbounds
    valid: list[dict[str, Any]] = []
    for entry in entries:
        c = build_singbox_config(mode="vless", use_tun=use_tun, vless_entries=[entry])
        _write_text_owned(ACTIVE_SB_CFG, json.dumps(c, ensure_ascii=False))
        r = subprocess.run(
            [str(SING_BOX_BIN), "check", "-c", str(ACTIVE_SB_CFG)],
            cwd=str(WARP_DIR),
            capture_output=True,
            text=True,
        )
        if r.returncode == 0:
            valid.append(entry)
    return valid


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
    env = os.environ.copy()
    env["HOME"] = str(REAL_HOME)
    env["USER"] = REAL_USER
    env["LOGNAME"] = REAL_USER
    # Recover desktop session variables if sudo stripped them
    runtime_dir = Path(f"/run/user/{REAL_UID}")
    if runtime_dir.is_dir():
        env.setdefault("XDG_RUNTIME_DIR", str(runtime_dir))
        if not env.get("WAYLAND_DISPLAY"):
            for sock in sorted(runtime_dir.glob("wayland-*")):
                if not sock.name.endswith(".lock"):
                    env["WAYLAND_DISPLAY"] = sock.name
                    break
        bus = runtime_dir / "bus"
        if bus.exists() and not env.get("DBUS_SESSION_BUS_ADDRESS"):
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
    if not env.get("DISPLAY") and Path("/tmp/.X11-unix/X0").exists():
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
    if cli_bin and cli_bin.is_file():
        try:
            cmd = [str(cli_bin), "service", "stop"]
            if os.geteuid() == 0 and REAL_UID != 0:
                cmd = ["sudo", "-u", REAL_USER] + cmd
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8)
        except Exception:
            pass
    # Target only REAL_USER's exact OpenCode binaries (never unrelated scripts/VPNs)
    for exact in ("ai.opencode", "opencode-cli"):
        subprocess.run(["pkill", "-u", REAL_USER, "-x", exact], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(
        ["pkill", "-u", REAL_USER, "-f", "opencode-desktop-linux-x86_64.AppImage"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(0.8)


def start_opencode_app(app_bin: Path | None, *, use_tun: bool) -> subprocess.Popen[Any] | None:
    if not app_bin or not app_bin.is_file():
        log("[err] OpenCode Desktop binary not found.", "red")
        return None
    clear_free_limit_banner()
    cmd = [str(app_bin), "--no-sandbox"]
    if not use_tun:
        cmd.append(f"--proxy-server={PROXY_URL}")
    env = _user_env_for_app(use_tun=use_tun)
    if os.geteuid() == 0 and REAL_UID != 0:
        # Drop privileges to desktop user when launcher runs under sudo
        cmd = ["sudo", "-u", REAL_USER, "-E"] + cmd
    proc = subprocess.Popen(
        cmd,
        cwd=str(REAL_HOME),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    log(f"[app] OpenCode Desktop started (pid={proc.pid}, mode={'TUN' if use_tun else 'PROXY'})", "green")
    return proc


def test_quota(cli_bin: Path | None, *, use_tun: bool) -> tuple[str, str]:
    """Return (kind, detail) where kind in {'ok', 'capacity', 'quota', 'abuse', 'error'}."""
    # Step 1: HTTP reachability check to opencode.ai/zen/v1/models
    try:
        res = subprocess.run(
            [
                "curl",
                "-s",
                "-o",
                "/dev/null",
                "-w",
                "%{http_code}",
                "--max-time",
                "8",
                "-x",
                PROXY_URL,
                "https://opencode.ai/zen/v1/models",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        zen_code = (res.stdout or "").strip()
    except Exception:
        zen_code = "000"
    if zen_code != "200":
        return "error", f"opencode.ai unreachable (HTTP {zen_code})"

    if not cli_bin or not cli_bin.is_file():
        return "ok", "no CLI (HTTP 200 reachability OK)"

    # Step 2: Real standalone probe through opencode-cli
    probe_dir = Path("/tmp/opencode-ip-rotator/probe")
    probe_dir.mkdir(parents=True, exist_ok=True)
    _chown_to_real_user(probe_dir.parent)
    _chown_to_real_user(probe_dir)
    env = _user_env_for_app(use_tun=use_tun)
    cmd = [str(cli_bin), "--standalone", "run", "--archived", "--title", "ip-rotator-probe", "OK"]
    if os.geteuid() == 0 and REAL_UID != 0:
        cmd = ["sudo", "-u", REAL_USER, "-E"] + cmd

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(probe_dir),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=65,
        )
    except subprocess.TimeoutExpired:
        return "error", "probe timed out after 65s"
    except Exception as exc:
        return "error", f"probe exec error: {exc}"

    text = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    if ABUSE_RE.search(text):
        return "abuse", "IP flagged by gateway"
    if LIMIT_RE.search(text):
        return "quota", "free allowance spent on this IP"
    if CAPACITY_RE.search(text):
        return "capacity", "model capacity busy, not IP quota"
    if proc.returncode == 0:
        return "ok", "200 OK"
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "no output")
    return "error", f"probe exit={proc.returncode}: {first_line[:120]}"


# --------------------------------------------------------------------------- Rotator Controller

class Rotator:
    def __init__(self, *, mode: str, use_tun: bool, max_tries: int, check_quota: bool) -> None:
        self.requested_mode = mode  # auto | warp | vless
        self.active_mode = "vless" if mode == "vless" else "warp"
        self.use_tun = use_tun
        self.max_tries = max_tries
        self.check_quota = check_quota
        self.pm = ProcessManager()
        self.cli_bin = find_opencode_cli()
        self.app_bin = find_opencode_app()
        self.relay_hops: list[str] = []
        self.relay_idx = -1
        self.last_hop_refresh = 0.0
        self.vless_entries: list[dict[str, Any]] = []
        self.vless_idx = -1
        self.current_exit: ExitInfo | None = None

    # ---- hops & WARP helpers

    def load_relay_hops(self) -> list[str]:
        hops: list[str] = []
        seen: set[str] = set()
        if HOPS_FILE.is_file():
            try:
                for raw in HOPS_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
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
        script = SCRIPTS_DIR / "refresh_hops.py"
        if not script.is_file():
            log("[warn] refresh_hops.py not found.", "yellow")
            return False
        log("[hops] Fetching and testing fresh foreign WARP hops (~15-35s)...", "cyan")
        res = subprocess.run(
            [sys.executable, str(script), "--out", str(HOPS_FILE), "--target", "30"],
            capture_output=True,
            text=True,
        )
        self.last_hop_refresh = time.monotonic()
        for line in (res.stdout + "\n" + res.stderr).splitlines():
            s = line.strip()
            if s:
                log(f"[hops] {s}", "green" if res.returncode == 0 else "yellow")
        if res.returncode == 0:
            self.load_relay_hops()
            return True
        log("[warn] Could not refresh foreign hops; keeping existing list.", "yellow")
        return False

    def ensure_hops_fresh(self) -> None:
        needs = False
        if not HOPS_FILE.is_file():
            needs = True
        else:
            age_h = (time.time() - HOPS_FILE.stat().st_mtime) / 3600.0
            if age_h > 48:
                needs = True
            else:
                valid = sum(
                    1
                    for raw in HOPS_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()
                    if re.match(r"^(?:http|socks5)://\S+$", re.sub(r"#.*$", "", raw).strip(), re.I)
                )
                if valid < 3:
                    needs = True
        if needs:
            log("[init] Foreign hops list missing or older than 48h; refreshing...", "yellow")
            self.refresh_hops()
        self.load_relay_hops()

    def register_warp_account(self) -> Path | None:
        """Register a fresh WARP device via usque (direct first, no root needed)."""
        if not USQUE_BIN.is_file():
            log(f"[err] usque binary not found at {USQUE_BIN}", "red")
            return None
        for attempt in (1, 2):
            name = f"oc-{random.randint(100000, 999999)}"
            cand = CFGS_DIR / f"rot-{time.strftime('%Y%m%d-%H%M%S')}-{attempt}.json"
            log("[warp] Registering fresh WARP device via usque...", "yellow")
            res = subprocess.run(
                [str(USQUE_BIN), "register", "-a", "-n", name, "-c", str(cand)],
                cwd=str(CFGS_DIR),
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
                _write_text_owned(USQUE_CFG, json.dumps(data, indent=2))
                try:
                    cand.unlink()
                except OSError:
                    pass
                return USQUE_CFG
            time.sleep(1.5)
        return None

    def start_warp_relay(self, hop_spec: str) -> None:
        self.pm.start(
            "warp_relay",
            [sys.executable, str(SCRIPTS_DIR / "warp_relay.py"), str(RELAY_PORT), hop_spec, "162.159.198.2", "443"],
            cwd=SCRIPTS_DIR,
        )
        wait_tcp_port(RELAY_PORT, seconds=3.0)

    def start_usque(self) -> None:
        self.pm.start(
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
                str(USQUE_CFG),
            ],
            cwd=CFGS_DIR,
            log_path=LOGS_DIR / "usque.log",
        )

    def _check_port_free(self, port: int, label: str) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.3)
        try:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError(
                    f"Port 127.0.0.1:{port} ({label}) is already in use by another process. "
                    f"Run stop-opencode-warp or free port {port}."
                )
        finally:
            s.close()

    def start_singbox(self, *, mode: str, vless_entries: list[dict[str, Any]] | None = None) -> None:
        self._check_port_free(PROXY_PORT, "mixed proxy")
        self._check_port_free(9091, "Clash API")
        cfg = build_singbox_config(mode=mode, use_tun=self.use_tun, vless_entries=vless_entries)
        _write_text_owned(ACTIVE_SB_CFG, json.dumps(cfg, ensure_ascii=False, indent=2))
        chk = subprocess.run(
            [str(SING_BOX_BIN), "check", "-c", str(ACTIVE_SB_CFG)],
            cwd=str(WARP_DIR),
            capture_output=True,
            text=True,
        )
        if chk.returncode != 0:
            raise RuntimeError(f"sing-box check failed: {chk.stderr or chk.stdout}")

        self.pm.start(
            "sing-box",
            [str(SING_BOX_BIN), "run", "-c", str(ACTIVE_SB_CFG)],
            cwd=WARP_DIR,
            log_path=LOGS_DIR / "sing-box-stdout.log",
        )
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            code, _ = clash_api_request("GET", "/proxies", timeout=1.5)
            if code == 200:
                _chown_to_real_user(LOGS_DIR / "sing-box.log")
                return
            time.sleep(0.25)
        raise RuntimeError(
            "sing-box Clash API did not become ready within 10s"
            + (" (TUN requires sudo/root)" if self.use_tun else "")
        )

    # ---- Mode boot

    def boot_warp(self) -> bool:
        self.active_mode = "warp"
        self.pm.stop("sing-box")
        self.pm.stop("usque")
        self.pm.stop("warp_relay")
        self.ensure_hops_fresh()
        if not USQUE_CFG.is_file():
            if not self.register_warp_account():
                log("[warn] Failed to register initial WARP account.", "yellow")
                return False
        self.relay_idx = 0
        self.start_warp_relay(self.relay_hops[0])
        self.start_usque()
        try:
            self.start_singbox(mode="warp")
        except RuntimeError as exc:
            log(f"[warn] WARP sing-box startup failed: {exc}", "yellow")
            self.pm.stop("usque")
            self.pm.stop("warp_relay")
            return False
        log(
            f"[init] WARP + sing-box active ({'TUN' if self.use_tun else f'PROXY {PROXY_URL}'}, hop={self.relay_hops[0]})",
            "green",
        )
        return True

    def _sweep_live_vless(self, entries: list[dict[str, Any]], timeout_ms: int = 4000) -> list[dict[str, Any]]:
        """Concurrently probe all loaded Throne nodes via Clash API delay endpoint."""
        if not entries:
            return []
        q = urllib.parse.urlencode({"url": "https://opencode.ai/zen/v1/models", "timeout": str(timeout_ms)})

        def _probe(entry: dict[str, Any]) -> tuple[int, dict[str, Any]] | None:
            tag = entry["outbound"]["tag"]
            code, body = clash_api_request(
                "GET",
                f"/proxies/{urllib.parse.quote(tag, safe='')}/delay?{q}",
                timeout=(timeout_ms / 1000.0) + 1.5,
            )
            if code == 200:
                try:
                    delay = int(json.loads(body).get("delay", 9999))
                except Exception:
                    delay = 9999
                return (delay, entry)
            return None

        alive: list[tuple[int, dict[str, Any]]] = []
        with ThreadPoolExecutor(max_workers=min(32, len(entries))) as pool:
            for res in pool.map(_probe, entries):
                if res is not None:
                    alive.append(res)
        alive.sort(key=lambda x: x[0])
        return [e for _, e in alive]

    def boot_vless(self) -> bool:
        self.active_mode = "vless"
        self.pm.stop("sing-box")
        self.pm.stop("usque")
        self.pm.stop("warp_relay")
        log(f"[vless] Loading VLESS/Reality & working profiles from {THRONE_DB} (read-only)...", "cyan")
        raw_entries = throne_vless.load_throne_outbounds(THRONE_DB, vless_only=False, max_items=120, shuffle=True)
        if not raw_entries:
            log("[err] No usable profiles found in Throne database.", "red")
            return False
        valid = validate_vless_entries(raw_entries, use_tun=self.use_tun)
        if not valid:
            log("[err] No Throne profiles passed sing-box check.", "red")
            return False
        self.vless_entries = valid
        self.vless_idx = -1
        try:
            self.start_singbox(mode="vless", vless_entries=self.vless_entries)
        except RuntimeError as exc:
            log(f"[err] Throne VLESS sing-box startup failed: {exc}", "red")
            return False
        log(f"[vless] Sweeping {len(self.vless_entries)} nodes in parallel for live opencode.ai reachability...", "cyan")
        live = self._sweep_live_vless(self.vless_entries, timeout_ms=4000)
        if live:
            self.vless_entries = live
            log(
                f"[init] Throne VLESS + sing-box active ({len(live)} LIVE nodes ready, {'TUN' if self.use_tun else f'PROXY {PROXY_URL}'})",
                "green",
            )
        else:
            log(
                f"[warn] Parallel sweep found 0 instant replies; keeping {len(self.vless_entries)} loaded nodes for sequential try.",
                "yellow",
            )
        return True

    # ---- Rotation

    def wait_warp_tunnel(self, seconds: float = 14.0, via: str = "") -> ExitInfo | None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            info = get_exit_info(require_warp=True, via=via, timeout=6)
            if info:
                return info
            time.sleep(0.7)
        return None

    def rotate_warp(self, old_block: str = "", max_tries: int | None = None, check_quota: bool | None = None) -> ExitInfo | None:
        tries = max_tries if max_tries is not None else self.max_tries
        do_quota = self.check_quota if check_quota is None else check_quota
        tried = {old_block} if old_block else set()
        same_count = 0
        quota_fails = 0
        timeout_streak = 0
        ru_skips = 0
        hops_tried = 0
        foreign_count = sum(1 for h in self.relay_hops if h != "direct")

        for attempt in range(1, tries + 1):
            if same_count >= 3 or quota_fails >= 4:
                if self.register_warp_account():
                    same_count = 0
                    quota_fails = 0

            if (
                (timeout_streak >= 5 or (foreign_count > 0 and hops_tried >= foreign_count))
                and (time.monotonic() - self.last_hop_refresh >= 600 or self.last_hop_refresh == 0)
            ):
                log("[rot] Foreign hops exhausted/timed out; fetching fresh hops...", "yellow")
                if self.refresh_hops():
                    timeout_streak = 0
                    hops_tried = 0
                    ru_skips = 0
                    foreign_count = sum(1 for h in self.relay_hops if h != "direct")

            if self.relay_hops:
                self.relay_idx = (self.relay_idx + 1) % len(self.relay_hops)
                hop = self.relay_hops[self.relay_idx]
                if hop != "direct":
                    hops_tried += 1
                log(f"[warp {attempt}/{tries}] Trying WARP via {hop}...", "cyan")
                self.start_warp_relay(hop)
            else:
                hop = "direct"

            self.pm.stop("usque")
            time.sleep(0.4)
            self.start_usque()
            info = self.wait_warp_tunnel(seconds=14.0, via=hop)
            if not info:
                log(f"[warp {attempt}/{tries}] Tunnel connect timed out, trying next hop...", "yellow")
                timeout_streak += 1
                continue
            timeout_streak = 0
            drop_connections()

            if info.loc == "RU" and ru_skips < foreign_count:
                ru_skips += 1
                log(f"[warp {attempt}/{tries}] Landed on RU ({info.format()}), trying next hop...", "yellow")
                continue

            if info.block in tried:
                log(f"[warp {attempt}/{tries}] Same /64 block ({info.block}), trying next hop...", "yellow")
                same_count += 1
                continue
            tried.add(info.block)
            same_count = 0

            if not do_quota:
                log(f"[warp] Switched to {info.format()}", "green")
                return info

            log(f"[probe {attempt}/{tries}] Checking OpenCode quota on {info.format()}...", "cyan")
            kind, detail = test_quota(self.cli_bin, use_tun=self.use_tun)
            log(f"[probe] {info.format()} -> {kind} ({detail})", "green" if kind == "ok" else "yellow")
            if kind in ("ok", "capacity"):
                return info
            quota_fails += 1

        return None

    def rotate_vless(self, old_block: str = "", max_tries: int | None = None, check_quota: bool | None = None) -> ExitInfo | None:
        tries = max_tries if max_tries is not None else self.max_tries
        do_quota = self.check_quota if check_quota is None else check_quota
        if not self.vless_entries:
            if not self.boot_vless():
                return None

        tried = {old_block} if old_block else set()
        for attempt in range(1, tries + 1):
            self.vless_idx = (self.vless_idx + 1) % len(self.vless_entries)
            entry = self.vless_entries[self.vless_idx]
            tag = entry["outbound"]["tag"]
            label = f"{tag} ({entry['name'][:36]})"
            log(f"[vless {attempt}/{tries}] Switching to {label}...", "cyan")

            code, body = clash_api_request("PUT", "/proxies/proxy", {"name": tag}, timeout=3.0)
            if code not in (200, 204):
                log(f"[vless {attempt}/{tries}] Clash API select failed ({code}): {body[:80]}", "yellow")
                continue
            drop_connections()
            time.sleep(0.3)

            info = get_exit_info(require_warp=False, via=tag, timeout=7)
            if not info:
                log(f"[vless {attempt}/{tries}] Node {tag} timed out / dead, trying next...", "yellow")
                continue

            if info.loc in ("RU", "BY", "CN", "IR", "SY"):
                log(f"[vless {attempt}/{tries}] Excluded loc={info.loc} ({info.format()}), skipping...", "yellow")
                continue

            if info.block in tried:
                log(f"[vless {attempt}/{tries}] Duplicate IP/block ({info.block}), trying next...", "yellow")
                continue
            tried.add(info.block)

            if not do_quota:
                log(f"[vless] Switched to {info.format()}", "green")
                return info

            log(f"[probe {attempt}/{tries}] Checking OpenCode quota on {info.format()}...", "cyan")
            kind, detail = test_quota(self.cli_bin, use_tun=self.use_tun)
            log(f"[probe] {info.format()} -> {kind} ({detail})", "green" if kind == "ok" else "yellow")
            if kind in ("ok", "capacity"):
                return info

        return None

    def rotate_until_quota(self, old_block: str = "", max_tries: int | None = None, check_quota: bool | None = None) -> ExitInfo | None:
        if self.active_mode == "warp":
            res = self.rotate_warp(old_block=old_block, max_tries=max_tries, check_quota=check_quota)
            if res:
                return res
            if self.requested_mode == "auto" and THRONE_DB.is_file():
                log("[auto] WARP rotation did not yield clean quota; falling back to Throne VLESS!", "yellow")
                if self.boot_vless():
                    return self.rotate_vless(old_block=old_block, max_tries=max_tries, check_quota=check_quota)
            return None
        return self.rotate_vless(old_block=old_block, max_tries=max_tries, check_quota=check_quota)

    def startup(self) -> ExitInfo | None:
        if self.active_mode == "warp":
            if self.boot_warp():
                info = self.wait_warp_tunnel(seconds=10.0, via=self.relay_hops[0] if self.relay_hops else "direct")
                if info and info.loc != "RU":
                    if not self.check_quota:
                        return info
                    log(f"[probe] Checking OpenCode quota on {info.format()}...", "cyan")
                    kind, detail = test_quota(self.cli_bin, use_tun=self.use_tun)
                    log(f"[probe] {info.format()} -> {kind} ({detail})", "green" if kind == "ok" else "yellow")
                    if kind in ("ok", "capacity"):
                        return info
                    log("[probe] Quota spent on initial IP; searching clean /64...", "yellow")
                    return self.rotate_until_quota(old_block=info.block)
                log("[warn] Initial WARP hop timed out or landed on RU; rotating...", "yellow")
                return self.rotate_until_quota()
            elif self.requested_mode == "auto" and THRONE_DB.is_file():
                log("[auto] WARP boot failed; switching to Throne VLESS!", "yellow")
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
        if self.fd >= 0:
            self.old = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)
        return self

    def __exit__(self, *args: Any) -> None:
        if self.fd >= 0 and self.old is not None:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)

    def read_key(self, timeout: float = 0.0) -> str | None:
        if self.fd < 0:
            if timeout > 0:
                time.sleep(timeout)
            return None
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r:
            return None
        try:
            ch = sys.stdin.read(1)
        except Exception:
            return None
        return KEY_MAP.get(ch.lower())


# --------------------------------------------------------------------------- Main

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="OpenCode WARP / Throne VLESS Linux Launcher & Rotator")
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
    args = parse_args()

    if args.tun and os.geteuid() != 0:
        log("[err] --tun requires root privileges. Run with sudo or omit --tun for zero-root proxy mode.", "red")
        return 1
    use_tun = True if args.tun else (False if args.no_tun else (os.geteuid() == 0))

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
            f"=== OpenCode WARP/VLESS Linux (mode={args.mode}, net={'TUN' if use_tun else 'PROXY'}, user={REAL_USER}) ===",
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
            print(f"  OPENCODE LINUX ROTATOR [{rot.active_mode.upper()} | {'TUN' if use_tun else f'PROXY {PROXY_URL}'}]", flush=True)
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
                        log("[mode] Switching WARP -> Throne VLESS...", "cyan")
                        if rot.boot_vless():
                            new_e = rot.rotate_vless()
                            if new_e:
                                rot.current_exit = new_e
                                clear_free_limit_banner()
                                log(f"[OK] Switched to VLESS: {new_e.format()}", "green")
                    else:
                        log("[mode] Switching Throne VLESS -> WARP...", "cyan")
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
                            log(f"[vless] Reloaded {len(rot.vless_entries)} Throne VLESS nodes; ready for [R]/[X].", "green")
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

                # Watch opencode.log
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

                # Watch drafts.sqlite every 3 seconds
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
        log("[fin] Stopping OpenCode-WARP components...", "yellow")
        rot.pm.stop_all()
        log("[fin] Stopped.", "gray")

    return 0


if __name__ == "__main__":
    sys.exit(main())
