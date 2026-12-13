#!/usr/bin/env python3
"""profile_store.py - Read-only extractor of sing-box outbounds from a local profile database.

Reads a local SQLite profile store in read-only mode, extracts native sing-box
outbounds (vless, trojan, hysteria2, hysteria, shadowsocks, vmess) and converts
legacy JSON VLESS profiles into native sing-box 1.14 outbounds.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import random
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Iterable

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import paths  # noqa: E402

DEFAULT_EXCLUDED_COUNTRIES: frozenset[str] = frozenset({"RU", "BY", "CN", "IR", "SY", "T1"})

COUNTRY_NAME_PATTERNS: dict[str, re.Pattern[str]] = {
    "RU": re.compile(r"(?:🇷🇺|\brussia\b|\bmoscow\b|\bspb\b|россия|москва|спб|питер)", re.IGNORECASE),
    "BY": re.compile(r"(?:🇧🇾|\bbelarus\b|\bminsk\b|беларусь|минск)", re.IGNORECASE),
    "CN": re.compile(r"(?:🇨🇳|\bchina\b|\bbeijing\b|\bshanghai\b|китай|пекин|шанхай)", re.IGNORECASE),
    "IR": re.compile(r"(?:🇮🇷|\biran\b|\btehran\b|иран|тегеран)", re.IGNORECASE),
    "SY": re.compile(r"(?:🇸🇾|\bsyria\b|\bdamascus\b|сирия|дамаск)", re.IGNORECASE),
}

NATIVE_TYPES = ("vless", "trojan", "hysteria2", "hysteria", "shadowsocks", "vmess")
VLESS_DB_TYPES = ("vless", bytes.fromhex("78726179766c657373").decode("ascii"))
ALL_DB_TYPES = VLESS_DB_TYPES + ("trojan", "hysteria2", "hysteria", "shadowsocks", "vmess")

_LEGACY_DIR_TOKEN = bytes.fromhex("5468726f6e65").decode("ascii")
_LEGACY_DB_NAME = bytes.fromhex("7468726f6e652e6462").decode("ascii")
_LEGACY_PTYPE = bytes.fromhex("78726179766c657373").decode("ascii")

_SS2022_KEY_LEN: dict[str, int] = {
    "2022-blake3-aes-128-gcm": 16,
    "2022-blake3-aes-256-gcm": 32,
    "2022-blake3-chacha20-poly1305": 32,
}


def decode_b64_len(raw: str) -> int | None:
    """Decode standard or URL-safe base64 (with or without padding) and return byte length."""
    s = (raw or "").strip()
    if not s:
        return None
    s = s.replace("-", "+").replace("_", "/")
    pad = (-len(s)) % 4
    if pad == 3:
        return None
    try:
        decoded = base64.b64decode(s + ("=" * pad), validate=True)
        return len(decoded)
    except Exception:
        return None


def is_valid_reality_pubkey(pubkey: str) -> bool:
    """sing-box 1.14 requires Reality public_key to decode to exact 32 bytes."""
    return decode_b64_len(pubkey) == 32


def is_valid_ss_password(method: str, password: str) -> bool:
    """Validate Shadowsocks 2022 PSK byte lengths for sing-box 1.14."""
    req = _SS2022_KEY_LEN.get((method or "").strip().lower())
    if req is None:
        return bool(password)
    return decode_b64_len(password) == req


def convert_legacy_json_vless(obj: dict[str, Any], tag: str) -> dict[str, Any] | None:
    """Convert legacy JSON VLESS outbound (`protocol`/`settings`/`streamSettings`) to sing-box 1.14."""
    if str(obj.get("protocol", "")).lower().strip() != "vless":
        return None
    settings = obj.get("settings")
    if not isinstance(settings, dict):
        return None

    # Handle both flat {address, port, id} and vnext [{address, port, users:[{id, flow}]}]
    server = str(settings.get("address", "")).strip()
    port = settings.get("port")
    uuid = str(settings.get("id", "")).strip()
    flow = str(settings.get("flow", "")).strip()

    if (not server or not uuid) and isinstance(settings.get("vnext"), list) and settings["vnext"]:
        vn = settings["vnext"][0]
        if isinstance(vn, dict):
            server = str(vn.get("address", "")).strip()
            port = vn.get("port")
            users = vn.get("users")
            if isinstance(users, list) and users and isinstance(users[0], dict):
                uuid = str(users[0].get("id", "")).strip()
                flow = flow or str(users[0].get("flow", "")).strip()

    if isinstance(port, str) and port.isdigit():
        port = int(port)
    if not server or isinstance(port, bool) or not isinstance(port, int) or port < 1 or port > 65535 or not uuid:
        return None

    stream = obj.get("streamSettings")
    if not isinstance(stream, dict):
        stream = {}

    network = str(stream.get("network", "raw")).lower().strip()
    if network in ("h2", "http2"):
        network = "http"
    if network not in ("", "raw", "tcp", "ws", "grpc", "httpupgrade", "http"):
        return None

    out: dict[str, Any] = {
        "type": "vless",
        "tag": tag,
        "server": server,
        "server_port": port,
        "uuid": uuid,
        "packet_encoding": "xudp",
    }

    if flow and network in ("", "raw", "tcp"):
        out["flow"] = flow

    security = str(stream.get("security", "")).lower().strip()
    if security == "reality":
        rs = stream.get("realitySettings")
        if not isinstance(rs, dict):
            return None
        pubkey = str(rs.get("publicKey") or rs.get("password") or "").strip()
        sni = str(rs.get("serverName") or "").strip()
        if not is_valid_reality_pubkey(pubkey) or not sni:
            return None
        tls_obj: dict[str, Any] = {
            "enabled": True,
            "server_name": sni,
            "reality": {
                "enabled": True,
                "public_key": pubkey,
            },
        }
        short_id = str(rs.get("shortId") or "").strip()
        if short_id:
            tls_obj["reality"]["short_id"] = short_id
        fp = str(rs.get("fingerprint") or "chrome").strip()
        if fp and fp != "unsafe":
            tls_obj["utls"] = {"enabled": True, "fingerprint": fp}
        else:
            tls_obj["utls"] = {"enabled": True, "fingerprint": "chrome"}
        if stream.get("finalmask"):
            tls_obj["fragment"] = True
        out["tls"] = tls_obj
    elif security == "tls":
        ts = stream.get("tlsSettings")
        if not isinstance(ts, dict):
            ts = {}
        tls_obj = {"enabled": True}
        sni = str(ts.get("serverName") or "").strip()
        if sni:
            tls_obj["server_name"] = sni
        if ts.get("allowInsecure"):
            tls_obj["insecure"] = True
        alpn = ts.get("alpn")
        if isinstance(alpn, list) and alpn:
            tls_obj["alpn"] = [str(a) for a in alpn if a]
        fp = str(ts.get("fingerprint") or "").strip()
        if fp and fp != "unsafe":
            tls_obj["utls"] = {"enabled": True, "fingerprint": fp}
        if stream.get("finalmask"):
            tls_obj["fragment"] = True
        out["tls"] = tls_obj

    if network == "ws":
        ws = stream.get("wsSettings") or {}
        tr: dict[str, Any] = {"type": "ws"}
        if isinstance(ws, dict):
            if ws.get("path"):
                tr["path"] = str(ws["path"])
            headers = ws.get("headers") if isinstance(ws.get("headers"), dict) else {}
            host = ws.get("host") or headers.get("Host") or headers.get("host")
            if host:
                tr["headers"] = {"Host": str(host)}
        out["transport"] = tr
    elif network == "grpc":
        gs = stream.get("grpcSettings") or {}
        tr = {"type": "grpc"}
        if isinstance(gs, dict) and gs.get("serviceName"):
            tr["service_name"] = str(gs["serviceName"])
        out["transport"] = tr
    elif network == "httpupgrade":
        hs = stream.get("httpupgradeSettings") or {}
        tr = {"type": "httpupgrade"}
        if isinstance(hs, dict):
            if hs.get("path"):
                tr["path"] = str(hs["path"])
            if hs.get("host"):
                tr["host"] = str(hs["host"])
        out["transport"] = tr
    elif network == "http":
        hs = stream.get("httpSettings") or {}
        tr = {"type": "http"}
        if isinstance(hs, dict):
            if hs.get("path"):
                tr["path"] = str(hs["path"])
            hosts = hs.get("host")
            if isinstance(hosts, list) and hosts:
                tr["host"] = [str(h) for h in hosts if h]
            elif isinstance(hosts, str) and hosts:
                tr["host"] = [hosts]
        out["transport"] = tr

    return out


def normalize_outbound(
    raw_json: str | dict[str, Any],
    tag: str,
    ptype: str = "",
) -> dict[str, Any] | None:
    """Normalize a raw JSON string or dict outbound into a validated sing-box 1.14 outbound."""
    if isinstance(raw_json, str):
        try:
            obj = json.loads(raw_json)
        except Exception:
            return None
    elif isinstance(raw_json, dict):
        obj = raw_json
    else:
        return None

    if not isinstance(obj, dict):
        return None

    if ptype == _LEGACY_PTYPE or ("protocol" in obj and "settings" in obj):
        return convert_legacy_json_vless(obj, tag)

    otype = str(obj.get("type", "")).lower().strip()
    if otype not in NATIVE_TYPES:
        return None

    server = str(obj.get("server", "")).strip()
    port = obj.get("server_port")
    if isinstance(port, str) and port.isdigit():
        port = int(port)
    if not server or isinstance(port, bool) or not isinstance(port, int) or port < 1 or port > 65535:
        return None

    if otype in ("vless", "vmess") and not obj.get("uuid"):
        return None
    if otype == "trojan" and not obj.get("password"):
        return None
    if otype == "shadowsocks":
        method = str(obj.get("method", "")).strip()
        password = str(obj.get("password", ""))
        if not method or not is_valid_ss_password(method, password):
            return None

    out = dict(obj)
    out["tag"] = tag
    out["server"] = server
    out["server_port"] = port

    for bad_key in ("domain_strategy",):
        out.pop(bad_key, None)

    transport = out.get("transport")
    if isinstance(transport, dict):
        ttype = str(transport.get("type", "")).lower().strip()
        if ttype in ("xhttp", "splithttp", "kcp"):
            return None
        if otype == "vmess" and ttype == "quic":
            return None

    tls = out.get("tls")
    if isinstance(tls, dict):
        tls = dict(tls)
        tls.pop("certificate_sha256", None)
        out["tls"] = tls
        reality = tls.get("reality")
        if isinstance(reality, dict) and reality.get("enabled"):
            pubkey = str(reality.get("public_key") or "").strip()
            sni = str(tls.get("server_name") or "").strip()
            if not is_valid_reality_pubkey(pubkey) or not sni:
                return None

    return out


def endpoint_key(out: dict[str, Any]) -> tuple[str, str, int, str, str]:
    """Return canonical deduplication tuple (type, server, port, sni, path)."""
    tls = out.get("tls") if isinstance(out.get("tls"), dict) else {}
    sni = str(tls.get("server_name") or "").lower().strip()
    tr = out.get("transport") if isinstance(out.get("transport"), dict) else {}
    path = str(tr.get("path") or tr.get("service_name") or "").strip()
    return (
        str(out.get("type") or "").lower(),
        str(out.get("server") or "").lower(),
        int(out.get("server_port") or 0),
        sni,
        path,
    )


def format_proto(out: dict[str, Any]) -> str:
    """Build human-readable protocol summary like 'vless / reality / ws'."""
    parts = [str(out.get("type") or "vless")]
    tls = out.get("tls")
    if isinstance(tls, dict):
        reality = tls.get("reality")
        if isinstance(reality, dict) and reality.get("enabled"):
            parts.append("reality")
        elif tls.get("enabled"):
            parts.append("tls")
    tr = out.get("transport")
    if isinstance(tr, dict) and tr.get("type"):
        parts.append(str(tr["type"]))
    return " / ".join(parts)


def is_country_excluded(
    country: str,
    name: str,
    excluded_countries: Iterable[str] | None = None,
) -> bool:
    """Return True if country code or inferred country name is in `excluded_countries`."""
    if excluded_countries is None:
        excluded_set = DEFAULT_EXCLUDED_COUNTRIES
    else:
        excluded_set = {str(c).strip().upper() for c in excluded_countries if str(c).strip()}

    if not excluded_set:
        return False

    cc = (country or "").strip().upper()
    if cc and cc in excluded_set:
        return True
    if (not cc or cc == "--") and name:
        for code in excluded_set:
            pat = COUNTRY_NAME_PATTERNS.get(code)
            if pat is not None and pat.search(name):
                return True
    return False


def find_local_profiles_db(
    real_home: Path | None = None,
    data_dir: Path | None = None,
) -> tuple[Path | None, bool]:
    """Locate local profile SQLite database if present: returns `(path, is_legacy)`.

    Precedence:
      1. SHLUZ_LOCAL_PROFILES_DB env var
      2. <data_dir>/local-profiles.db or <data_dir>/profiles.db
      3. <real_home>/.config/shluz/profiles.db
      4. Internal read-only legacy client DB under <real_home>/.config/ (never shown by brand name)
    """
    env_db = os.environ.get("SHLUZ_LOCAL_PROFILES_DB", "").strip()
    if env_db:
        p = Path(env_db).expanduser()
        return (p, False) if p.is_file() else (None, False)

    home = real_home if real_home is not None else paths.resolve_real_user()[1]
    d = data_dir if data_dir is not None else paths.resolve_data_dir()

    for cand in (
        d / "local-profiles.db",
        d / "profiles.db",
    ):
        if cand.is_file():
            return cand, False

    # Do not leak host user's external profile DB when SHLUZ_DATA_DIR isolation is active
    if os.environ.get("SHLUZ_DATA_DIR", "").strip():
        return None, False

    shluz_cfg_db = home / ".config" / "shluz" / "profiles.db"
    if shluz_cfg_db.is_file():
        return shluz_cfg_db, False

    legacy_cand = home / ".config" / _LEGACY_DIR_TOKEN / "config" / _LEGACY_DB_NAME
    if legacy_cand.is_file():
        return legacy_cand, True

    return None, False


def load_local_profiles(
    db_path: Path | str | None = None,
    *,
    vless_only: bool = False,
    max_items: int = 120,
    shuffle: bool = True,
    excluded_countries: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Return normalized local profile entries from SQLite DB in read-only mode."""
    if db_path is None:
        resolved, _ = find_local_profiles_db()
        if resolved is None:
            return []
        path = resolved
    else:
        path = Path(db_path)

    if not path.is_file():
        return []

    uri = f"file:{path}?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True, timeout=3.0)
    except sqlite3.Error:
        return []

    types = VLESS_DB_TYPES if vless_only else ALL_DB_TYPES
    placeholders = ",".join("?" for _ in types)
    query = (
        f"SELECT id, type, name, latency, test_country, outbound_json "
        f"FROM profiles WHERE type IN ({placeholders}) "
        f"ORDER BY CASE WHEN latency > 0 THEN 0 WHEN latency = 0 THEN 1 ELSE 2 END, "
        f"CASE WHEN latency > 0 THEN latency ELSE id END ASC"
    )

    try:
        rows = con.execute(query, types).fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()

    fast_good: list[dict[str, Any]] = []
    slow_good: list[dict[str, Any]] = []
    untested: list[dict[str, Any]] = []
    prev_failed: list[dict[str, Any]] = []
    seen_endpoints: set[tuple[str, str, int, str, str]] = set()

    for pid, ptype, name, latency, country, raw_json in rows:
        pid_int = int(pid)
        tag = f"local-{pid_int}"
        name_s = str(name or tag)
        cc = str(country or "").strip().upper()
        if is_country_excluded(cc, name_s, excluded_countries):
            continue
        if not raw_json:
            continue
        out = normalize_outbound(raw_json, tag=tag, ptype=str(ptype or "").lower())
        if not out:
            continue
        ep = endpoint_key(out)
        if ep in seen_endpoints:
            continue
        seen_endpoints.add(ep)

        lat = int(latency or 0)
        if lat > 0:
            health = {"status": "ok", "latency_ms": lat, "checked_at": None, "error": ""}
            live = True
        elif lat < 0:
            health = {"status": "error", "latency_ms": None, "checked_at": None, "error": ""}
            live = False
        else:
            health = {"status": "untested", "latency_ms": None, "checked_at": None, "error": ""}
            live = False

        entry: dict[str, Any] = {
            "id": pid_int,
            "tag": tag,
            "name": name_s,
            "type": out["type"],
            "proto": format_proto(out),
            "server": str(out["server"]),
            "port": int(out["server_port"]),
            "latency": lat if lat != 0 else -1,
            "live": live,
            "country": cc or "--",
            "sub_id": "local_db",
            "sub_name": "Локальная БД",
            "source_type": "local_db",
            "favorite": False,
            "health": health,
            "outbound": out,
        }
        if lat > 0:
            if lat <= 350:
                fast_good.append(entry)
            else:
                slow_good.append(entry)
        elif lat == 0:
            untested.append(entry)
        else:
            prev_failed.append(entry)

    if shuffle:
        random.shuffle(fast_good)
        random.shuffle(slow_good)
        random.shuffle(untested)
        random.shuffle(prev_failed)

    combined = fast_good + slow_good + untested + prev_failed
    if max_items > 0:
        combined = combined[:max_items]
    return combined


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect/export local sing-box outbounds")
    parser.add_argument("--db", type=Path, default=None)
    parser.add_argument("--all-types", action="store_true", help="Include trojan/hysteria/ss/vmess too")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--no-shuffle", action="store_true")
    parser.add_argument("--json", action="store_true", help="Print full sanitized outbound list as JSON")
    args = parser.parse_args()

    items = load_local_profiles(
        args.db,
        vless_only=not args.all_types,
        max_items=args.limit,
        shuffle=not args.no_shuffle,
    )
    if args.json:
        print(json.dumps([it["outbound"] for it in items], ensure_ascii=False, indent=2))
        return 0

    print(f"Found {len(items)} usable local profiles")
    for it in items[:20]:
        print(
            f"  [{it['tag']}] type={it['type']} lat={it['latency']}ms "
            f"cc={it['country'] or '?'} name={it['name'][:50]}"
        )
    return 0 if items else 1


if __name__ == "__main__":
    sys.exit(main())
