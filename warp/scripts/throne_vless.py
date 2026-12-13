#!/usr/bin/env python3
"""throne_vless.py - Read-only extractor of VLESS/sing-box outbounds from Throne's throne.db.

Reads ~/.config/Throne/config/throne.db in SQLite read-only mode (never modifies Throne DB),
extracts native sing-box outbounds (vless, trojan, hysteria2, hysteria, shadowsocks, vmess)
AND converts compatible Xray-format xrayvless profiles (raw/tcp/ws/grpc + tls/reality)
into native sing-box vless outbounds for sing-box 1.14+.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

DEFAULT_THRONE_DB = Path.home() / ".config" / "Throne" / "config" / "throne.db"
EXCLUDED_COUNTRIES = {"RU", "BY", "CN", "IR", "SY", "T1"}
EXCLUDED_NAME_RE = re.compile(
    r"(?:🇷🇺|🇧🇾|🇨🇳|🇮🇷|🇸🇾|\b(?:russia|moscow|spb|belarus|china|iran|syria)\b|россия|москва|спб|беларусь)",
    re.IGNORECASE,
)
NATIVE_TYPES = ("vless", "trojan", "hysteria2", "hysteria", "shadowsocks", "vmess")
VLESS_DB_TYPES = ("vless", "xrayvless")
ALL_DB_TYPES = ("vless", "xrayvless", "trojan", "hysteria2", "hysteria", "shadowsocks", "vmess")


def _convert_xray_vless(obj: dict[str, Any], pid: int) -> dict[str, Any] | None:
    """Convert Xray-core VLESS JSON outbound to native sing-box 1.14 VLESS outbound."""
    if str(obj.get("protocol", "")).lower() != "vless":
        return None
    settings = obj.get("settings")
    if not isinstance(settings, dict):
        return None

    server = str(settings.get("address", "")).strip()
    port = settings.get("port")
    uuid = str(settings.get("id", "")).strip()
    if not server or not isinstance(port, int) or port < 1 or port > 65535 or not uuid:
        return None

    stream = obj.get("streamSettings")
    if not isinstance(stream, dict):
        stream = {}

    network = str(stream.get("network", "raw")).lower().strip()
    # sing-box does not support xray's xhttp/splithttp/kcp transports
    if network not in ("", "raw", "tcp", "ws", "grpc", "httpupgrade"):
        return None

    out: dict[str, Any] = {
        "type": "vless",
        "tag": f"throne-{pid}",
        "server": server,
        "server_port": port,
        "uuid": uuid,
        "packet_encoding": "xudp",
    }

    flow = str(settings.get("flow", "")).strip()
    if flow and network in ("", "raw", "tcp"):
        out["flow"] = flow

    # TLS / Reality
    security = str(stream.get("security", "")).lower().strip()
    if security == "reality":
        rs = stream.get("realitySettings")
        if not isinstance(rs, dict):
            return None
        pubkey = str(rs.get("publicKey") or rs.get("password") or "").strip()
        sni = str(rs.get("serverName") or "").strip()
        if not pubkey or not sni:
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

    # Transport
    if network == "ws":
        ws = stream.get("wsSettings") or {}
        tr: dict[str, Any] = {"type": "ws"}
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
        if gs.get("serviceName"):
            tr["service_name"] = str(gs["serviceName"])
        out["transport"] = tr
    elif network == "httpupgrade":
        hs = stream.get("httpupgradeSettings") or {}
        tr = {"type": "httpupgrade"}
        if hs.get("path"):
            tr["path"] = str(hs["path"])
        if hs.get("host"):
            tr["host"] = str(hs["host"])
        out["transport"] = tr

    return out


def _clean_outbound(raw_json: str, pid: int, ptype: str) -> dict[str, Any] | None:
    try:
        obj = json.loads(raw_json)
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None

    if ptype == "xrayvless" or ("protocol" in obj and "settings" in obj):
        return _convert_xray_vless(obj, pid)

    otype = str(obj.get("type", "")).lower().strip()
    if otype not in NATIVE_TYPES:
        return None

    server = str(obj.get("server", "")).strip()
    port = obj.get("server_port")
    if not server or not isinstance(port, int) or port < 1 or port > 65535:
        return None

    # Validate required fields per type
    if otype in ("vless", "vmess") and not obj.get("uuid"):
        return None
    if otype == "trojan" and not obj.get("password"):
        return None

    # Normalize transport/tls quirks for sing-box 1.14+
    out = dict(obj)
    out["tag"] = f"throne-{pid}"

    # Drop legacy/non-standard fields that sing-box 1.14 may reject
    for bad_key in ("domain_strategy",):
        out.pop(bad_key, None)

    tls = out.get("tls")
    if isinstance(tls, dict):
        reality = tls.get("reality")
        if isinstance(reality, dict) and reality.get("enabled") and not reality.get("public_key"):
            return None

    return out


def _endpoint_key(out: dict[str, Any]) -> tuple[str, str, int, str, str]:
    tls = out.get("tls") if isinstance(out.get("tls"), dict) else {}
    sni = str(tls.get("server_name") or "").lower().strip()
    tr = out.get("transport") if isinstance(out.get("transport"), dict) else {}
    path = str(tr.get("path") or tr.get("service_name") or "").strip()
    return (out["type"], str(out["server"]).lower(), int(out["server_port"]), sni, path)


def _is_excluded(country: str, name: str) -> bool:
    cc = (country or "").strip().upper()
    if cc in EXCLUDED_COUNTRIES:
        return True
    if not cc and name and EXCLUDED_NAME_RE.search(name):
        return True
    return False


def load_throne_outbounds(
    db_path: Path | str = DEFAULT_THRONE_DB,
    *,
    vless_only: bool = True,
    max_items: int = 80,
    shuffle: bool = True,
) -> list[dict[str, Any]]:
    """Return a list of dicts: {id, name, type, latency, country, outbound}.

    Prioritizes latency > 0 BEFORE deduplication so dead rows never shadow working rows.
    """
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
    # Order by latency tier in SQL so working profiles (latency > 0, fastest first)
    # are ALWAYS processed before untested (0) and previously-failed (< 0) rows.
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
        name_s = str(name or f"throne-{pid}")
        if _is_excluded(str(country or ""), name_s):
            continue
        if not raw_json:
            continue
        out = _clean_outbound(raw_json, int(pid), str(ptype or "").lower())
        if not out:
            continue
        ep = _endpoint_key(out)
        if ep in seen_endpoints:
            continue
        seen_endpoints.add(ep)

        lat = int(latency or 0)
        entry = {
            "id": int(pid),
            "name": name_s,
            "type": out["type"],
            "latency": lat,
            "country": str(country or "").strip().upper(),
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
    parser = argparse.ArgumentParser(description="Inspect/export Throne VLESS outbounds")
    parser.add_argument("--db", type=Path, default=DEFAULT_THRONE_DB)
    parser.add_argument("--all-types", action="store_true", help="Include trojan/hysteria/ss/vmess too")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--no-shuffle", action="store_true")
    parser.add_argument("--json", action="store_true", help="Print full sanitized outbound list as JSON")
    args = parser.parse_args()

    items = load_throne_outbounds(
        args.db,
        vless_only=not args.all_types,
        max_items=args.limit,
        shuffle=not args.no_shuffle,
    )
    if args.json:
        print(json.dumps([it["outbound"] for it in items], ensure_ascii=False, indent=2))
        return 0

    print(f"Found {len(items)} usable profiles from {args.db}")
    for it in items[:20]:
        print(
            f"  [{it['outbound']['tag']}] type={it['type']} lat={it['latency']}ms "
            f"cc={it['country'] or '?'} name={it['name'][:50]}"
        )
    return 0 if items else 1


if __name__ == "__main__":
    sys.exit(main())
