"""paths.py - Shared writable data directory resolver, atomic I/O, and log rotation.

Separates read-only installation assets (WARP_DIR: bin/, scripts/, certs/, sing-box.json)
from mutable user state (DATA_DIR / CFGS_DIR / LOGS_DIR) so Shluz works cleanly whether
installed system-wide under /usr/lib/shluz or run portably from a user checkout.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

IS_WINDOWS = sys.platform == "win32"
if not IS_WINDOWS:
    import pwd
else:
    pwd = None  # type: ignore[assignment]

SCRIPTS_DIR = Path(__file__).resolve().parent
WARP_DIR = SCRIPTS_DIR.parent
BIN_DIR = WARP_DIR / "bin"
CERTS_DIR = WARP_DIR / "certs"
TEMPLATE_SB_CFG = WARP_DIR / "sing-box.json"

_LEGACY_ALT_SETTINGS = bytes.fromhex("73686c79757a2d73657474696e67732e6a736f6e").decode("ascii")


def resolve_real_user() -> tuple[str, Path, int, int]:
    """Return (username, home_dir, uid, gid) for the desktop user behind sudo/pkexec."""
    if IS_WINDOWS or pwd is None:
        return os.environ.get("USERNAME", "user"), Path.home(), 0, 0

    if os.geteuid() == 0:
        sudo_user = os.environ.get("SUDO_USER", "").strip()
        if sudo_user and sudo_user != "root":
            try:
                pw = pwd.getpwnam(sudo_user)
                return pw.pw_name, Path(pw.pw_dir), pw.pw_uid, pw.pw_gid
            except KeyError:
                pass

        pkexec_uid = os.environ.get("PKEXEC_UID", "").strip()
        if pkexec_uid:
            try:
                uid_val = int(pkexec_uid)
                if uid_val != 0:
                    pw = pwd.getpwuid(uid_val)
                    return pw.pw_name, Path(pw.pw_dir), pw.pw_uid, pw.pw_gid
            except (ValueError, KeyError):
                pass

    pw = pwd.getpwuid(os.getuid())
    return pw.pw_name, Path(pw.pw_dir), pw.pw_uid, pw.pw_gid


REAL_USER, REAL_HOME, REAL_UID, REAL_GID = resolve_real_user()


def _chown_to_real_user(path: Path) -> None:
    """Ensure files/dirs created under sudo or pkexec remain owned by the desktop user."""
    if IS_WINDOWS or os.geteuid() != 0:
        return
    _, _, real_uid, real_gid = resolve_real_user()
    if real_uid == 0:
        return
    try:
        os.chown(path, real_uid, real_gid)
    except OSError:
        pass


def _is_dir_writable_by_real_user(path: Path) -> bool:
    """Check whether `path` is writable by the real desktop user (never fooled by euid==0)."""
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path

    if not IS_WINDOWS and str(resolved).startswith(("/usr/", "/opt/")):
        return False

    probe = path
    while not probe.exists():
        parent = probe.parent
        if parent == probe:
            return False
        probe = parent
    if not probe.is_dir():
        return False

    if IS_WINDOWS:
        return os.access(probe, os.W_OK)

    if os.geteuid() == 0:
        _, _, real_uid, real_gid = resolve_real_user()
        if real_uid != 0:
            try:
                st = probe.stat()
            except OSError:
                return False
            if st.st_uid == real_uid:
                return bool(st.st_mode & 0o200)
            if st.st_gid == real_gid:
                return bool(st.st_mode & 0o020)
            return bool(st.st_mode & 0o002)

    return os.access(probe, os.W_OK)


def resolve_data_dir() -> Path:
    """Resolve the writable Shluz state root according to precedence rules.

    Precedence:
      1. SHLUZ_DATA_DIR environment variable
      2. XDG_DATA_HOME / XDG_STATE_HOME / XDG_CONFIG_HOME (+ '/shluz')
      3. Portable WARP_DIR if writable by real user and not under /usr/ or /opt/
      4. OS user default (~/.local/share/shluz on POSIX, %APPDATA%/Shluz on Windows)
    """
    override = os.environ.get("SHLUZ_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()

    if not IS_WINDOWS:
        for env_key in ("XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME"):
            val = os.environ.get(env_key, "").strip()
            if val:
                return (Path(val).expanduser() / "shluz").resolve()

    if _is_dir_writable_by_real_user(WARP_DIR):
        return WARP_DIR

    _, real_home, _, _ = resolve_real_user()
    if IS_WINDOWS:
        appdata = os.environ.get("APPDATA", "").strip()
        base = Path(appdata).expanduser() if appdata else (real_home / "AppData" / "Roaming")
        return base / "Shluz"
    return real_home / ".local" / "share" / "shluz"


def build_paths(data_dir: Path | None = None) -> dict[str, Path]:
    """Compute the canonical state path dictionary for a given or resolved DATA_DIR."""
    d = data_dir if data_dir is not None else resolve_data_dir()
    portable = d == WARP_DIR
    cfgs = (WARP_DIR / "configs") if portable else d
    logs = d / "logs"
    pid_file = (logs / "pids.json") if portable else (d / "pids.json")
    return {
        "DATA_DIR": d,
        "CFGS_DIR": cfgs,
        "LOGS_DIR": logs,
        "PID_FILE": pid_file,
        "SETTINGS_FILE": cfgs / "settings.json",
        "SUBSCRIPTIONS_FILE": cfgs / "subscriptions.json",
        "NODES_CACHE_FILE": cfgs / "nodes_cache.json",
        "HOPS_FILE": cfgs / "hops.txt",
        "USQUE_CFG": cfgs / "usque-config.json",
        "ACTIVE_SB_CFG": cfgs / "sing-box-active.json",
        "PROBE_DIR": d / "probe",
        "LOG_FILE": logs / "rotator.log",
    }


_INITIAL = build_paths()
DATA_DIR: Path = _INITIAL["DATA_DIR"]
CFGS_DIR: Path = _INITIAL["CFGS_DIR"]
LOGS_DIR: Path = _INITIAL["LOGS_DIR"]
PID_FILE: Path = _INITIAL["PID_FILE"]
SETTINGS_FILE: Path = _INITIAL["SETTINGS_FILE"]
SUBSCRIPTIONS_FILE: Path = _INITIAL["SUBSCRIPTIONS_FILE"]
NODES_CACHE_FILE: Path = _INITIAL["NODES_CACHE_FILE"]
HOPS_FILE: Path = _INITIAL["HOPS_FILE"]
USQUE_CFG: Path = _INITIAL["USQUE_CFG"]
ACTIVE_SB_CFG: Path = _INITIAL["ACTIVE_SB_CFG"]
PROBE_DIR: Path = _INITIAL["PROBE_DIR"]
LOG_FILE: Path = _INITIAL["LOG_FILE"]


def refresh_paths() -> dict[str, Path]:
    """Recompute module-level path globals from the current environment."""
    global REAL_USER, REAL_HOME, REAL_UID, REAL_GID
    global DATA_DIR, CFGS_DIR, LOGS_DIR, PID_FILE
    global SETTINGS_FILE, SUBSCRIPTIONS_FILE, NODES_CACHE_FILE
    global HOPS_FILE, USQUE_CFG, ACTIVE_SB_CFG, PROBE_DIR, LOG_FILE

    REAL_USER, REAL_HOME, REAL_UID, REAL_GID = resolve_real_user()
    p = build_paths()
    DATA_DIR = p["DATA_DIR"]
    CFGS_DIR = p["CFGS_DIR"]
    LOGS_DIR = p["LOGS_DIR"]
    PID_FILE = p["PID_FILE"]
    SETTINGS_FILE = p["SETTINGS_FILE"]
    SUBSCRIPTIONS_FILE = p["SUBSCRIPTIONS_FILE"]
    NODES_CACHE_FILE = p["NODES_CACHE_FILE"]
    HOPS_FILE = p["HOPS_FILE"]
    USQUE_CFG = p["USQUE_CFG"]
    ACTIVE_SB_CFG = p["ACTIVE_SB_CFG"]
    PROBE_DIR = p["PROBE_DIR"]
    LOG_FILE = p["LOG_FILE"]
    return p


def ensure_dir(path: Path) -> Path:
    """Create directory if missing and chown newly created directories to real user."""
    missing: list[Path] = []
    cur = path
    while not cur.exists():
        missing.append(cur)
        if cur.parent == cur:
            break
        cur = cur.parent
    path.mkdir(parents=True, exist_ok=True)
    for created in reversed(missing):
        _chown_to_real_user(created)
    return path


def ensure_data_dirs(data_dir: Path | None = None) -> dict[str, Path]:
    """Ensure DATA_DIR, CFGS_DIR, and LOGS_DIR exist and have desktop-user ownership."""
    p = build_paths(data_dir)
    ensure_dir(p["DATA_DIR"])
    ensure_dir(p["CFGS_DIR"])
    ensure_dir(p["LOGS_DIR"])
    return p


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text via sibling temporary file + os.replace."""
    ensure_dir(path.parent)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
        os.replace(tmp, path)
        _chown_to_real_user(path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, data: Any, *, indent: int | None = 2) -> None:
    """Atomically serialize JSON data to `path`."""
    payload = json.dumps(data, ensure_ascii=False, indent=indent)
    atomic_write_text(path, payload)


def rotate_log_if_needed(path: Path, max_bytes: int = 2 * 1024 * 1024) -> bool:
    """Rotate `path` -> `path.1` when size reaches `max_bytes`."""
    try:
        if path.is_file() and path.stat().st_size >= max_bytes:
            bak = path.with_name(f"{path.name}.1")
            os.replace(path, bak)
            _chown_to_real_user(bak)
            return True
    except OSError:
        pass
    return False


def migrate_legacy_settings(
    settings_file: Path | None = None,
    defaults: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """One-time read-only migration of legacy settings files into `settings_file`.

    Never writes to WARP_DIR when DATA_DIR != WARP_DIR.
    """
    p = build_paths()
    target = settings_file or p["SETTINGS_FILE"]
    if target.is_file():
        return None

    _, real_home, _, _ = resolve_real_user()
    candidates = [
        p["CFGS_DIR"] / "shluz-settings.json",
        p["CFGS_DIR"] / _LEGACY_ALT_SETTINGS,
        WARP_DIR / "configs" / "shluz-settings.json",
        WARP_DIR / "configs" / _LEGACY_ALT_SETTINGS,
        real_home / ".config" / "shluz" / "settings.json",
    ]
    for cand in candidates:
        if not cand.is_file():
            continue
        try:
            raw = json.loads(cand.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(raw, dict):
            merged = dict(defaults or {})
            merged.update(raw)
            try:
                atomic_write_json(target, merged)
            except OSError:
                pass
            return merged
    return None


def seed_file_from_legacy(dst: Path, filename: str | None = None) -> bool:
    """Seed `dst` from WARP_DIR/configs/<filename> if `dst` is missing and source != dst."""
    if dst.is_file():
        return False
    name = filename or dst.name
    src = WARP_DIR / "configs" / name
    try:
        if not src.is_file() or src.resolve() == dst.resolve():
            return False
    except OSError:
        return False
    try:
        ensure_dir(dst.parent)
        tmp = dst.with_name(f".{dst.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
        _chown_to_real_user(dst)
        return True
    except OSError:
        return False
