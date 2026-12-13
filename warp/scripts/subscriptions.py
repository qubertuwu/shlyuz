#!/usr/bin/env python3
"""subscriptions.py - Pure-stdlib VPN subscription fetcher, multi-format parser, and atomic store.

Supports:
- HTTP/HTTPS subscription fetching (User-Agent: Shluz/2.0, 5 MiB limit, 15s timeout)
- Headers: subscription-userinfo, profile-title (plain & base64:), content-disposition, profile-update-interval
- Formats: Base64 (std & URL-safe, unpadded), plain URI lists (vless, trojan, vmess, ss, hy2, hysteria2, hysteria),
  JSON (sing-box outbounds / list / single / legacy protocol+settings), and Clash-style YAML (proxies: block & flow)
- Validation compatible with sing-box 1.14.4 (32-byte Reality public_key, SS-2022 PSK length, transport filtering)
- Deterministic tags, country inference, dynamic excluded_countries, atomic JSON persistence
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import paths  # noqa: E402
import profile_store  # noqa: E402

_STORE_LOCK = threading.RLock()

_URI_SCHEME_RE = re.compile(r"^(vless|trojan|vmess|ss|hy2|hysteria2|hysteria)://", re.IGNORECASE)
_CLASH_YAML_RE = re.compile(r"^(?:proxies|Proxy)\s*:", re.MULTILINE)
_ISO_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z]{2})(?![A-Za-z0-9])")

_NON_COUNTRY_TOKENS = frozenset({
    "TCP", "UDP", "TLS", "WS", "GRPC", "HTTP", "H2", "IP", "V4", "V6",
    "VIP", "CDN", "PRO", "MAX", "NET", "VPN", "HY", "SS", "VM", "VL",
    "OK", "HD", "UI", "IO", "AI", "TV", "GO", "NO", "OR", "ON", "OF",
    "TO", "BY", "IN", "AT", "IS", "IT", "AM", "PM", "MS", "MB", "GB",
    "KB", "S1", "S2", "V1", "V2", "V3", "X1", "X2",
})
# Note: keep real ISO codes like DE, US, NL, GB, JP, SG, FR, FI, PL, TR, CA, AU, HK, TW, KR, CH, SE, NO, UA, KZ, EE, LV, LT, CZ, AT, IT, ES, RO, BG, MD, GE, AM, AE, IN, BR, etc.
# Remove ambiguous common words like "NO", "IT", "AT", "BY", "IN", "AM", "GO", "OR", "ON", "TO", "IS", "OK", "TV" ONLY from generic uppercase token matching;
# explicit flag emoji or city/country keywords still match NO/IT/AT/BY/IN/AM!
_AMBIGUOUS_ISO = frozenset({"NO", "IT", "AT", "BY", "IN", "AM", "GO", "OR", "ON", "TO", "IS", "OK", "TV", "AI", "IO", "ME", "AS", "SO", "DO", "IF", "UP"})

_COUNTRY_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("netherlands", "NL"), ("amsterdam", "NL"), ("holland", "NL"), ("нидерланд", "NL"), ("амстердам", "NL"),
    ("germany", "DE"), ("frankfurt", "DE"), ("berlin", "DE"), ("munich", "DE"), ("герман", "DE"), ("франкфурт", "DE"),
    ("united states", "US"), ("usa", "US"), ("new york", "US"), ("los angeles", "US"), ("ashburn", "US"), ("dallas", "US"), ("seattle", "US"), ("miami", "US"), ("chicago", "US"), ("сша", "US"),
    ("united kingdom", "GB"), ("london", "GB"), ("britain", "GB"), ("uk", "GB"), ("лондон", "GB"), ("великобрит", "GB"),
    ("japan", "JP"), ("tokyo", "JP"), ("osaka", "JP"), ("япон", "JP"), ("токио", "JP"),
    ("singapore", "SG"), ("сингапур", "SG"),
    ("france", "FR"), ("paris", "FR"), ("франц", "FR"), ("париж", "FR"),
    ("finland", "FI"), ("helsinki", "FI"), ("финлянд", "FI"), ("хельсинк", "FI"),
    ("poland", "PL"), ("warsaw", "PL"), ("польш", "PL"), ("варшав", "PL"),
    ("turkey", "TR"), ("istanbul", "TR"), ("турц", "TR"), ("стамбул", "TR"),
    ("switzerland", "CH"), ("zurich", "CH"), ("швейцар", "CH"), ("цюрих", "CH"),
    ("sweden", "SE"), ("stockholm", "SE"), ("швец", "SE"), ("стокгольм", "SE"),
    ("norway", "NO"), ("oslo", "NO"), ("норвег", "NO"),
    ("canada", "CA"), ("toronto", "CA"), ("montreal", "CA"), ("канад", "CA"),
    ("australia", "AU"), ("sydney", "AU"), ("австрал", "AU"),
    ("hong kong", "HK"), ("hongkong", "HK"), ("гонконг", "HK"),
    ("taiwan", "TW"), ("taipei", "TW"), ("тайван", "TW"),
    ("korea", "KR"), ("seoul", "KR"), ("коре", "KR"), ("сеул", "KR"),
    ("austria", "AT"), ("vienna", "AT"), ("австр", "AT"), ("вен", "AT"),
    ("italy", "IT"), ("milan", "IT"), ("rome", "IT"), ("итал", "IT"),
    ("spain", "ES"), ("madrid", "ES"), ("испан", "ES"),
    ("czech", "CZ"), ("prague", "CZ"), ("чех", "CZ"), ("праг", "CZ"),
    ("estonia", "EE"), ("tallinn", "EE"), ("эстон", "EE"),
    ("latvia", "LV"), ("riga", "LV"), ("латв", "LV"),
    ("lithuania", "LT"), ("vilnius", "LT"), ("литв", "LT"),
    ("ukraine", "UA"), ("kyiv", "UA"), ("украин", "UA"),
    ("kazakhstan", "KZ"), ("almaty", "KZ"), ("astana", "KZ"), ("казахстан", "KZ"),
    ("georgia", "GE"), ("tbilisi", "GE"), ("груз", "GE"),
    ("armenia", "AM"), ("yerevan", "AM"), ("армен", "AM"),
    ("india", "IN"), ("mumbai", "IN"), ("инди", "IN"),
    ("brazil", "BR"), ("sao paulo", "BR"), ("бразил", "BR"),
    ("uae", "AE"), ("dubai", "AE"), ("оаэ", "AE"), ("дубай", "AE"),
    ("russia", "RU"), ("moscow", "RU"), ("россия", "RU"), ("москва", "RU"), ("спб", "RU"),
    ("belarus", "BY"), ("minsk", "BY"), ("беларусь", "BY"), ("минск", "BY"),
    ("china", "CN"), ("beijing", "CN"), ("shanghai", "CN"), ("китай", "CN"),
    ("iran", "IR"), ("tehran", "IR"), ("иран", "IR"),
    ("syria", "SY"), ("damascus", "SY"), ("сирия", "SY"),
)


@dataclass
class FetchResult:
    raw_text: str
    title: str | None
    traffic: dict[str, int] | None
    update_interval_hours: int | None
    final_url: str


def _utc_now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _decode_b64_bytes(raw: str) -> bytes | None:
    s = re.sub(r"\s+", "", (raw or "").strip())
    if not s:
        return None
    s = s.replace("-", "+").replace("_", "/")
    pad = (-len(s)) % 4
    if pad == 3:
        return None
    try:
        return base64.b64decode(s + ("=" * pad), validate=True)
    except Exception:
        return None


def _decode_b64_text(raw: str) -> str | None:
    b = _decode_b64_bytes(raw)
    if b is None:
        return None
    try:
        return b.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        text = b.decode("utf-8", errors="replace")
        if _URI_SCHEME_RE.search(text) or '"outbounds"' in text or "proxies:" in text:
            return text
        return None


def _parse_userinfo(header_val: str | None) -> dict[str, int] | None:
    if not header_val:
        return None
    out: dict[str, int] = {}
    for part in header_val.split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        key = k.strip().lower()
        if key not in ("upload", "download", "total", "expire"):
            continue
        try:
            num = int(float(v.strip()))
            out[key] = max(0, num)
        except ValueError:
            continue
    return out if out else None


def _parse_profile_title(header_val: str | None) -> str | None:
    if not header_val:
        return None
    val = header_val.strip()
    if not val:
        return None
    if val.lower().startswith("base64:"):
        decoded = _decode_b64_text(val[7:].strip())
        if decoded:
            return decoded.strip() or None
    return urllib.parse.unquote(val).strip() or None


def _parse_content_disposition(header_val: str | None) -> str | None:
    if not header_val:
        return None
    m_ext = re.search(r"filename\*\s*=\s*UTF-8''([^;\r\n]+)", header_val, re.IGNORECASE)
    raw_name: str | None = None
    if m_ext:
        raw_name = urllib.parse.unquote(m_ext.group(1).strip().strip('"'))
    else:
        m_plain = re.search(r'filename\s*=\s*"([^"]+)"|filename\s*=\s*([^;\r\n]+)', header_val, re.IGNORECASE)
        if m_plain:
            raw_name = (m_plain.group(1) or m_plain.group(2) or "").strip().strip('"')
    if not raw_name:
        return None
    cleaned = re.sub(r"\.(?:yaml|yml|json|txt|conf)$", "", raw_name, flags=re.IGNORECASE).strip()
    return cleaned or None


def fetch_subscription(
    url: str,
    *,
    timeout: float = 15.0,
    max_bytes: int = 5 * 1024 * 1024,
) -> FetchResult:
    """Safely fetch subscription content over HTTP/HTTPS with bounded size and header parsing."""
    raw_url = (url or "").strip()
    try:
        parsed = urllib.parse.urlsplit(raw_url)
    except ValueError as exc:
        raise ValueError(f"Unsupported or invalid subscription URL: {exc}") from exc
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Unsupported or invalid subscription URL scheme: {parsed.scheme or 'empty'}")

    req = urllib.request.Request(
        raw_url,
        headers={
            "User-Agent": "Shluz/2.0",
            "Accept": "*/*",
        },
    )
    buf = bytearray()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > max_bytes:
                raise ValueError(f"Subscription payload exceeds {max_bytes} bytes limit")
        final_url = resp.geturl() or raw_url
        headers = resp.headers

    raw_text = bytes(buf).decode("utf-8", errors="replace")
    title = _parse_profile_title(headers.get("profile-title")) or _parse_content_disposition(
        headers.get("content-disposition")
    )
    traffic = _parse_userinfo(headers.get("subscription-userinfo"))

    interval_hours: int | None = None
    iv_raw = headers.get("profile-update-interval")
    if iv_raw:
        try:
            iv = int(float(iv_raw.strip()))
            if iv >= 1:
                interval_hours = iv
        except ValueError:
            pass

    return FetchResult(
        raw_text=raw_text,
        title=title,
        traffic=traffic,
        update_interval_hours=interval_hours,
        final_url=final_url,
    )


def infer_country(name: str, server: str = "") -> str:
    """Infer 2-letter ISO country code from flag emoji, tokens, or city/country keywords."""
    text = f"{name or ''}"
    # 1. Flag emoji pairs (Regional Indicator Symbols U+1F1E6..U+1F1FF)
    for i in range(len(text) - 1):
        c1, c2 = ord(text[i]), ord(text[i + 1])
        if 0x1F1E6 <= c1 <= 0x1F1FF and 0x1F1E6 <= c2 <= 0x1F1FF:
            return chr(ord("A") + c1 - 0x1F1E6) + chr(ord("A") + c2 - 0x1F1E6)

    # 2. City / country keywords
    low = f"{name or ''} {server or ''}".lower()
    for kw, cc in _COUNTRY_KEYWORDS:
        if kw in low:
            return cc

    # 3. Explicit uppercase ISO tokens (avoiding protocol/common words)
    for m in _ISO_TOKEN_RE.finditer(text):
        tok = m.group(1)
        if tok not in _NON_COUNTRY_TOKENS and tok not in _AMBIGUOUS_ISO:
            return tok

    return "--"


def _clean_display_name(raw: str, fallback: str) -> str:
    s = urllib.parse.unquote((raw or "").strip())
    s = re.sub(r"\s+", " ", s).strip()
    return s or fallback


def _as_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    s = str(val or "").strip().lower()
    return s in ("1", "true", "yes", "on")


def _as_int(val: Any, default: int = 0) -> int:
    if isinstance(val, bool):
        return default
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val)
    s = str(val or "").strip()
    if s.lstrip("-").isdigit():
        return int(s)
    return default


def _split_alpn(val: Any) -> list[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    s = str(val or "").strip()
    if not s:
        return []
    return [p.strip() for p in s.split(",") if p.strip()]


def _parse_host_port(netloc: str) -> tuple[str, int] | None:
    host_part = netloc.rsplit("@", 1)[-1].strip()
    if not host_part:
        return None
    if host_part.startswith("["):
        end = host_part.find("]")
        if end < 0:
            return None
        host = host_part[1:end].strip()
        rest = host_part[end + 1 :].strip()
        if not rest.startswith(":"):
            return None
        port_s = rest[1:]
    else:
        if ":" not in host_part:
            return None
        host, port_s = host_part.rsplit(":", 1)
        host = host.strip()
    port_s = port_s.split(",", 1)[0].split("-", 1)[0].strip()
    if not host or not port_s.isdigit():
        return None
    port = int(port_s)
    if port < 1 or port > 65535:
        return None
    return host, port


def _qs_first(qs: dict[str, list[str]], *keys: str, default: str = "") -> str:
    for k in keys:
        vals = qs.get(k)
        if vals and vals[0] != "":
            return vals[0]
    return default


def _build_uri_transport(
    network: str,
    qs: dict[str, list[str]],
    *,
    default_host: str = "",
) -> dict[str, Any] | None:
    net = (network or "tcp").lower().strip()
    if net in ("", "raw", "tcp"):
        header_type = _qs_first(qs, "headerType", "type").lower()
        if header_type == "http":
            path = _qs_first(qs, "path") or "/"
            host = _qs_first(qs, "host") or default_host
            tr: dict[str, Any] = {"type": "http", "path": path}
            if host:
                tr["host"] = [h.strip() for h in host.split(",") if h.strip()]
            return tr
        return {}
    if net in ("xhttp", "splithttp", "kcp", "quic"):
        return None
    if net == "ws":
        tr = {"type": "ws"}
        path = _qs_first(qs, "path")
        if path:
            tr["path"] = path
        host = _qs_first(qs, "host")
        if host:
            tr["headers"] = {"Host": host}
        return tr
    if net == "grpc":
        tr = {"type": "grpc"}
        sn = _qs_first(qs, "serviceName", "servicename")
        if sn:
            tr["service_name"] = sn
        return tr
    if net == "httpupgrade":
        tr = {"type": "httpupgrade"}
        path = _qs_first(qs, "path")
        if path:
            tr["path"] = path
        host = _qs_first(qs, "host")
        if host:
            tr["host"] = host
        return tr
    if net in ("h2", "http"):
        tr = {"type": "http"}
        path = _qs_first(qs, "path")
        if path:
            tr["path"] = path
        host = _qs_first(qs, "host")
        if host:
            tr["host"] = [h.strip() for h in host.split(",") if h.strip()]
        return tr
    return None


def _safe_urlsplit(uri: str) -> urllib.parse.SplitResult | None:
    try:
        return urllib.parse.urlsplit(uri)
    except ValueError:
        return None


def _parse_vless_uri(uri: str, tag: str) -> tuple[dict[str, Any], str] | None:
    p = _safe_urlsplit(uri)
    if p is None or "@" not in p.netloc:
        return None
    uuid, hostport = p.netloc.split("@", 1)
    uuid = urllib.parse.unquote(uuid).strip()
    hp = _parse_host_port(hostport)
    if not uuid or not hp:
        return None
    server, port = hp
    qs = urllib.parse.parse_qs(p.query, keep_blank_values=True)
    net = _qs_first(qs, "type", "net", default="tcp").lower()
    tr = _build_uri_transport(net, qs, default_host=server)
    if tr is None:
        return None

    out: dict[str, Any] = {
        "type": "vless",
        "tag": tag,
        "server": server,
        "server_port": port,
        "uuid": uuid,
        "packet_encoding": "xudp",
    }
    flow = _qs_first(qs, "flow").strip()
    if flow and net in ("", "raw", "tcp"):
        out["flow"] = flow
    if tr:
        out["transport"] = tr

    sec = _qs_first(qs, "security", default="none").lower()
    sni = _qs_first(qs, "sni", "peer")
    fp = _qs_first(qs, "fp", default="chrome")
    if sec == "reality":
        pbk = _qs_first(qs, "pbk", "publicKey")
        if not sni or not profile_store.is_valid_reality_pubkey(pbk):
            return None
        reality: dict[str, Any] = {"enabled": True, "public_key": pbk}
        sid = _qs_first(qs, "sid", "shortId")
        if sid:
            reality["short_id"] = sid
        tls_obj: dict[str, Any] = {
            "enabled": True,
            "server_name": sni,
            "reality": reality,
            "utls": {"enabled": True, "fingerprint": fp if fp != "unsafe" else "chrome"},
        }
        out["tls"] = tls_obj
    elif sec == "tls":
        tls_obj = {"enabled": True}
        if sni:
            tls_obj["server_name"] = sni
        if _as_bool(_qs_first(qs, "allowInsecure", "insecure")):
            tls_obj["insecure"] = True
        alpn = _split_alpn(_qs_first(qs, "alpn"))
        if alpn:
            tls_obj["alpn"] = alpn
        if fp and fp != "unsafe":
            tls_obj["utls"] = {"enabled": True, "fingerprint": fp}
        out["tls"] = tls_obj

    name = _clean_display_name(p.fragment, f"{server}:{port}")
    return out, name


def _parse_trojan_uri(uri: str, tag: str) -> tuple[dict[str, Any], str] | None:
    p = _safe_urlsplit(uri)
    if p is None or "@" not in p.netloc:
        return None
    password, hostport = p.netloc.split("@", 1)
    password = urllib.parse.unquote(password).strip()
    hp = _parse_host_port(hostport)
    if not password or not hp:
        return None
    server, port = hp
    qs = urllib.parse.parse_qs(p.query, keep_blank_values=True)
    net = _qs_first(qs, "type", "net", default="tcp").lower()
    tr = _build_uri_transport(net, qs, default_host=server)
    if tr is None:
        return None

    out: dict[str, Any] = {
        "type": "trojan",
        "tag": tag,
        "server": server,
        "server_port": port,
        "password": password,
    }
    if tr:
        out["transport"] = tr

    sec = _qs_first(qs, "security", default="tls").lower()
    if sec != "none":
        tls_obj: dict[str, Any] = {"enabled": True}
        sni = _qs_first(qs, "sni", "peer") or server
        if sni:
            tls_obj["server_name"] = sni
        if _as_bool(_qs_first(qs, "allowInsecure", "insecure")):
            tls_obj["insecure"] = True
        alpn = _split_alpn(_qs_first(qs, "alpn"))
        if alpn:
            tls_obj["alpn"] = alpn
        fp = _qs_first(qs, "fp")
        if fp and fp != "unsafe":
            tls_obj["utls"] = {"enabled": True, "fingerprint": fp}
        out["tls"] = tls_obj

    name = _clean_display_name(p.fragment, f"{server}:{port}")
    return out, name


def _parse_vmess_uri(uri: str, tag: str) -> tuple[dict[str, Any], str] | None:
    body = uri[len("vmess://") :].strip()
    if "@" in body and "?" in body:
        p = _safe_urlsplit(uri)
        if p is None or "@" not in p.netloc:
            return None
        uuid, hostport = p.netloc.split("@", 1)
        uuid = urllib.parse.unquote(uuid).strip()
        hp = _parse_host_port(hostport)
        if not uuid or not hp:
            return None
        server, port = hp
        qs = urllib.parse.parse_qs(p.query, keep_blank_values=True)
        net = _qs_first(qs, "type", "net", default="tcp").lower()
        tr = _build_uri_transport(net, qs, default_host=server)
        if tr is None:
            return None
        sec = _qs_first(qs, "encryption", "scy", default="auto").lower()
        if sec not in ("auto", "aes-128-gcm", "chacha20-poly1305", "none", "zero"):
            sec = "auto"
        out: dict[str, Any] = {
            "type": "vmess",
            "tag": tag,
            "server": server,
            "server_port": port,
            "uuid": uuid,
            "security": sec,
            "alter_id": _as_int(_qs_first(qs, "aid"), 0),
        }
        if tr:
            out["transport"] = tr
        if _qs_first(qs, "security").lower() == "tls":
            tls_obj: dict[str, Any] = {"enabled": True}
            sni = _qs_first(qs, "sni") or _qs_first(qs, "host") or server
            if sni:
                tls_obj["server_name"] = sni
            if _as_bool(_qs_first(qs, "allowInsecure", "insecure")):
                tls_obj["insecure"] = True
            out["tls"] = tls_obj
        name = _clean_display_name(p.fragment, f"{server}:{port}")
        return out, name

    raw_b64 = body.split("#", 1)[0].strip()
    decoded = _decode_b64_text(raw_b64)
    if not decoded:
        return None
    try:
        obj = json.loads(decoded)
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None

    server = str(obj.get("add") or obj.get("server") or "").strip()
    port = _as_int(obj.get("port"), 0)
    uuid = str(obj.get("id") or obj.get("uuid") or "").strip()
    if not server or port < 1 or port > 65535 or not uuid:
        return None

    sec = str(obj.get("scy") or obj.get("security") or "auto").lower().strip()
    if sec not in ("auto", "aes-128-gcm", "chacha20-poly1305", "none", "zero"):
        sec = "auto"
    aid = _as_int(obj.get("aid"), 0)
    net = str(obj.get("net") or "tcp").lower().strip()
    if net in ("kcp", "quic", "xhttp", "splithttp"):
        return None

    out = {
        "type": "vmess",
        "tag": tag,
        "server": server,
        "server_port": port,
        "uuid": uuid,
        "security": sec,
        "alter_id": max(0, aid),
    }

    host = str(obj.get("host") or "").strip()
    path = str(obj.get("path") or "").strip()
    htype = str(obj.get("type") or "").lower().strip()

    if net == "ws":
        tr: dict[str, Any] = {"type": "ws"}
        if path:
            tr["path"] = path
        if host:
            tr["headers"] = {"Host": host}
        out["transport"] = tr
    elif net == "grpc":
        tr = {"type": "grpc"}
        if path:
            tr["service_name"] = path
        out["transport"] = tr
    elif net == "httpupgrade":
        tr = {"type": "httpupgrade"}
        if path:
            tr["path"] = path
        if host:
            tr["host"] = host
        out["transport"] = tr
    elif net == "h2" or (net == "tcp" and htype == "http"):
        tr = {"type": "http", "path": path or "/"}
        if host:
            tr["host"] = [h.strip() for h in host.split(",") if h.strip()]
        out["transport"] = tr

    tls_flag = str(obj.get("tls") or "").lower().strip()
    if tls_flag in ("tls", "1", "true") or net == "h2":
        tls_obj = {"enabled": True}
        sni = str(obj.get("sni") or host or server).strip()
        if sni:
            tls_obj["server_name"] = sni
        if _as_bool(obj.get("allowInsecure") or obj.get("skip-cert-verify")):
            tls_obj["insecure"] = True
        alpn = _split_alpn(obj.get("alpn"))
        if alpn:
            tls_obj["alpn"] = alpn
        fp = str(obj.get("fp") or "").strip()
        if fp and fp != "unsafe":
            tls_obj["utls"] = {"enabled": True, "fingerprint": fp}
        out["tls"] = tls_obj

    name = _clean_display_name(str(obj.get("ps") or ""), f"{server}:{port}")
    return out, name


def _parse_ss_uri(uri: str, tag: str) -> tuple[dict[str, Any], str] | None:
    p = _safe_urlsplit(uri)
    if p is None:
        return None
    fragment = p.fragment
    netloc = p.netloc

    # Legacy form: ss://<base64(method:password@host:port)>#name
    if "@" not in netloc and netloc:
        decoded = _decode_b64_text(netloc)
        if not decoded or "@" not in decoded:
            return None
        userinfo, hostport = decoded.rsplit("@", 1)
    elif "@" in netloc:
        userinfo, hostport = netloc.rsplit("@", 1)
        if ":" not in userinfo:
            decoded_u = _decode_b64_text(urllib.parse.unquote(userinfo))
            if not decoded_u:
                return None
            userinfo = decoded_u
    else:
        return None

    if ":" not in userinfo:
        return None
    method, password = userinfo.split(":", 1)
    method = urllib.parse.unquote(method).strip()
    password = urllib.parse.unquote(password)
    hp = _parse_host_port(hostport)
    if not hp or not profile_store.is_valid_ss_password(method, password):
        return None
    server, port = hp

    out: dict[str, Any] = {
        "type": "shadowsocks",
        "tag": tag,
        "server": server,
        "server_port": port,
        "method": method,
        "password": password,
    }
    qs = urllib.parse.parse_qs(p.query, keep_blank_values=True)
    plugin_raw = _qs_first(qs, "plugin")
    if plugin_raw:
        plugin_raw = urllib.parse.unquote(plugin_raw)
        if ";" in plugin_raw:
            pname, popts = plugin_raw.split(";", 1)
        else:
            pname, popts = plugin_raw, ""
        pname = pname.strip()
        if pname in ("simple-obfs", "obfs-local"):
            pname = "obfs-local"
        if pname:
            out["plugin"] = pname
            if popts.strip():
                out["plugin_opts"] = popts.strip()

    name = _clean_display_name(fragment, f"{server}:{port}")
    return out, name


def _parse_hy2_uri(uri: str, tag: str) -> tuple[dict[str, Any], str] | None:
    p = _safe_urlsplit(uri)
    if p is None or "@" not in p.netloc:
        return None
    password, hostport = p.netloc.split("@", 1)
    password = urllib.parse.unquote(password).strip()
    hp = _parse_host_port(hostport)
    if not password or not hp:
        return None
    server, port = hp
    qs = urllib.parse.parse_qs(p.query, keep_blank_values=True)

    sni = _qs_first(qs, "sni", "peer") or server
    tls_obj: dict[str, Any] = {"enabled": True, "server_name": sni, "alpn": ["h3"]}
    if _as_bool(_qs_first(qs, "insecure", "allowInsecure")):
        tls_obj["insecure"] = True

    out: dict[str, Any] = {
        "type": "hysteria2",
        "tag": tag,
        "server": server,
        "server_port": port,
        "password": password,
        "tls": tls_obj,
    }
    obfs = _qs_first(qs, "obfs").lower()
    obfs_pw = _qs_first(qs, "obfs-password")
    if obfs == "salamander" and obfs_pw:
        out["obfs"] = {"type": "salamander", "password": obfs_pw}

    up_mbps = _as_int(_qs_first(qs, "upmbps", "up"), 0)
    down_mbps = _as_int(_qs_first(qs, "downmbps", "down"), 0)
    if up_mbps > 0:
        out["up_mbps"] = up_mbps
    if down_mbps > 0:
        out["down_mbps"] = down_mbps

    name = _clean_display_name(p.fragment, f"{server}:{port}")
    return out, name


def _parse_hysteria_uri(uri: str, tag: str) -> tuple[dict[str, Any], str] | None:
    p = _safe_urlsplit(uri)
    if p is None:
        return None
    hp = _parse_host_port(p.netloc)
    if not hp:
        return None
    server, port = hp
    qs = urllib.parse.parse_qs(p.query, keep_blank_values=True)
    proto = _qs_first(qs, "protocol", default="udp").lower()
    if proto not in ("", "udp"):
        return None
    auth_str = _qs_first(qs, "auth", "auth_str")
    if not auth_str:
        return None
    up_mbps = max(1, _as_int(_qs_first(qs, "upmbps", "up"), 100))
    down_mbps = max(1, _as_int(_qs_first(qs, "downmbps", "down"), 100))
    sni = _qs_first(qs, "peer", "sni") or server
    alpn = _split_alpn(_qs_first(qs, "alpn")) or ["h3"]
    tls_obj: dict[str, Any] = {"enabled": True, "server_name": sni, "alpn": alpn}
    if _as_bool(_qs_first(qs, "insecure", "allowInsecure")):
        tls_obj["insecure"] = True
    out: dict[str, Any] = {
        "type": "hysteria",
        "tag": tag,
        "server": server,
        "server_port": port,
        "auth_str": auth_str,
        "up_mbps": up_mbps,
        "down_mbps": down_mbps,
        "tls": tls_obj,
    }
    obfs = _qs_first(qs, "obfsParam", "obfs")
    if obfs and obfs.lower() != "none":
        out["obfs"] = obfs
    name = _clean_display_name(p.fragment, f"{server}:{port}")
    return out, name


def _parse_uri(uri: str, tag: str) -> tuple[dict[str, Any], str] | None:
    m = _URI_SCHEME_RE.match(uri.strip())
    if not m:
        return None
    scheme = m.group(1).lower()
    try:
        if scheme == "vless":
            return _parse_vless_uri(uri, tag)
        if scheme == "trojan":
            return _parse_trojan_uri(uri, tag)
        if scheme == "vmess":
            return _parse_vmess_uri(uri, tag)
        if scheme == "ss":
            return _parse_ss_uri(uri, tag)
        if scheme in ("hy2", "hysteria2"):
            return _parse_hy2_uri(uri, tag)
        if scheme == "hysteria":
            return _parse_hysteria_uri(uri, tag)
    except ValueError:
        return None
    return None


# --------------------------------------------------------------------------- Pure-stdlib Clash YAML parser

def _strip_yaml_comment(line: str) -> str:
    in_sq = False
    in_dq = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_dq:
            escaped = True
            continue
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif ch == "#" and not in_sq and not in_dq:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _parse_yaml_scalar(raw: str) -> Any:
    s = raw.strip()
    if not s:
        return ""
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        if s.startswith('"'):
            try:
                return json.loads(s)
            except Exception:
                return s[1:-1]
        return s[1:-1].replace("''", "'")
    low = s.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~"):
        return None
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


def _split_top_level(text: str, sep: str = ",") -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    in_sq = False
    in_dq = False
    escaped = False
    for ch in text:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_dq:
            buf.append(ch)
            escaped = True
            continue
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif not in_sq and not in_dq:
            if ch in "{[":
                depth += 1
            elif ch in "}]":
                depth = max(0, depth - 1)
            elif ch == sep and depth == 0:
                parts.append("".join(buf))
                buf.clear()
                continue
        buf.append(ch)
    if buf:
        parts.append("".join(buf))
    return parts


def _parse_yaml_flow(raw: str) -> Any:
    s = raw.strip()
    if s.startswith("{") and s.endswith("}"):
        inner = s[1:-1].strip()
        if not inner:
            return {}
        out: dict[str, Any] = {}
        for item in _split_top_level(inner, ","):
            if not item.strip():
                continue
            kv = _split_top_level(item, ":")
            if len(kv) < 2:
                continue
            k = str(_parse_yaml_scalar(kv[0])).strip()
            v_raw = ":".join(kv[1:]).strip()
            out[k] = _parse_yaml_flow(v_raw)
        return out
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_yaml_flow(it) for it in _split_top_level(inner, ",") if it.strip()]
    return _parse_yaml_scalar(s)


def _split_yaml_kv(text: str) -> tuple[str, str] | None:
    in_sq = False
    in_dq = False
    for i, ch in enumerate(text):
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif ch == ":" and not in_sq and not in_dq:
            if i + 1 == len(text) or text[i + 1].isspace():
                key = str(_parse_yaml_scalar(text[:i])).strip()
                val = text[i + 1 :].strip()
                return key, val
    return None


def _parse_yaml_block(lines: list[tuple[int, str]], start: int, min_indent: int) -> tuple[Any, int]:
    if start >= len(lines):
        return {}, start
    first_indent, first_text = lines[start]
    if first_text.startswith("- ") or first_text == "-":
        arr: list[Any] = []
        idx = start
        while idx < len(lines):
            ind, txt = lines[idx]
            if ind < min_indent:
                break
            if ind != first_indent or not (txt.startswith("- ") or txt == "-"):
                break
            after = txt[1:].strip()
            if not after:
                val, idx = _parse_yaml_block(lines, idx + 1, ind + 1)
                arr.append(val)
                continue
            if after.startswith("{") or after.startswith("["):
                arr.append(_parse_yaml_flow(after))
                idx += 1
                continue
            kv = _split_yaml_kv(after)
            if kv is None:
                arr.append(_parse_yaml_flow(after))
                idx += 1
                continue
            item: dict[str, Any] = {}
            k, v = kv
            item_indent = ind + 2
            if v:
                item[k] = _parse_yaml_flow(v)
                idx += 1
            else:
                sub, idx = _parse_yaml_block(lines, idx + 1, item_indent + 1)
                item[k] = sub
            while idx < len(lines):
                n_ind, n_txt = lines[idx]
                if n_ind < item_indent or (n_ind == first_indent and (n_txt.startswith("- ") or n_txt == "-")):
                    break
                n_kv = _split_yaml_kv(n_txt)
                if n_kv is None:
                    idx += 1
                    continue
                nk, nv = n_kv
                if nv:
                    item[nk] = _parse_yaml_flow(nv)
                    idx += 1
                else:
                    sub, idx = _parse_yaml_block(lines, idx + 1, n_ind + 1)
                    item[nk] = sub
            arr.append(item)
        return arr, idx

    obj: dict[str, Any] = {}
    idx = start
    while idx < len(lines):
        ind, txt = lines[idx]
        if ind < min_indent or ind != first_indent:
            break
        if txt.startswith("- ") or txt == "-":
            break
        kv = _split_yaml_kv(txt)
        if kv is None:
            idx += 1
            continue
        k, v = kv
        if v:
            obj[k] = _parse_yaml_flow(v)
            idx += 1
        else:
            sub, idx = _parse_yaml_block(lines, idx + 1, ind + 1)
            obj[k] = sub
    return obj, idx


def _advance_flow_balance(
    chunk: str,
    depth: int,
    in_sq: bool,
    in_dq: bool,
    escaped: bool,
) -> tuple[int, bool, bool, bool]:
    for ch in chunk:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_dq:
            escaped = True
            continue
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif not in_sq and not in_dq:
            if ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
    return depth, in_sq, in_dq, escaped


def parse_clash_yaml_proxies(raw_text: str) -> list[dict[str, Any]]:
    """Pure-stdlib parser extracting the `proxies:` list from Clash-style YAML."""
    prepared: list[tuple[int, str]] = []
    in_proxies = False
    in_flow_proxies = False
    flow_buf: list[str] = []
    flow_depth = 0
    flow_sq = False
    flow_dq = False
    flow_esc = False
    proxies_indent = 0

    for raw_line in raw_text.splitlines():
        cleaned = _strip_yaml_comment(raw_line)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        stripped = cleaned.strip()

        if in_flow_proxies:
            flow_buf.append(stripped)
            flow_depth, flow_sq, flow_dq, flow_esc = _advance_flow_balance(
                stripped, flow_depth, flow_sq, flow_dq, flow_esc
            )
            if flow_depth <= 0:
                parsed = _parse_yaml_flow(" ".join(flow_buf))
                return [x for x in parsed if isinstance(x, dict)] if isinstance(parsed, list) else []
            continue

        if not in_proxies:
            if re.match(r"^(?:proxies|Proxy)\s*:\s*$", stripped):
                in_proxies = True
                proxies_indent = indent
            elif re.match(r"^(?:proxies|Proxy)\s*:\s*\[", stripped):
                val = stripped.split(":", 1)[1].strip()
                flow_depth, flow_sq, flow_dq, flow_esc = _advance_flow_balance(val, 0, False, False, False)
                if flow_depth <= 0:
                    parsed = _parse_yaml_flow(val)
                    return [x for x in parsed if isinstance(x, dict)] if isinstance(parsed, list) else []
                in_flow_proxies = True
                flow_buf = [val]
            continue

        if not prepared and stripped.startswith("["):
            flow_depth, flow_sq, flow_dq, flow_esc = _advance_flow_balance(stripped, 0, False, False, False)
            if flow_depth <= 0:
                parsed = _parse_yaml_flow(stripped)
                return [x for x in parsed if isinstance(x, dict)] if isinstance(parsed, list) else []
            in_flow_proxies = True
            flow_buf = [stripped]
            continue

        if indent <= proxies_indent and not stripped.startswith("-"):
            break
        prepared.append((indent, stripped))

    if in_flow_proxies and flow_buf:
        parsed = _parse_yaml_flow(" ".join(flow_buf))
        return [x for x in parsed if isinstance(x, dict)] if isinstance(parsed, list) else []

    if not prepared:
        return []
    parsed, _ = _parse_yaml_block(prepared, 0, prepared[0][0])
    if isinstance(parsed, list):
        return [x for x in parsed if isinstance(x, dict)]
    return []


def _clash_proxy_to_outbound(proxy: dict[str, Any], tag: str) -> tuple[dict[str, Any], str] | None:
    ptype = str(proxy.get("type") or "").lower().strip()
    server = str(proxy.get("server") or "").strip()
    port = _as_int(proxy.get("port"), 0)
    if not server or port < 1 or port > 65535:
        return None
    name = _clean_display_name(str(proxy.get("name") or ""), f"{server}:{port}")

    def _apply_clash_transport(net: str, out: dict[str, Any]) -> bool:
        n = (net or "tcp").lower().strip()
        if n in ("", "tcp", "raw"):
            return True
        if n in ("xhttp", "splithttp", "kcp", "quic"):
            return False
        if n == "ws":
            ws = proxy.get("ws-opts") if isinstance(proxy.get("ws-opts"), dict) else {}
            tr: dict[str, Any] = {"type": "ws"}
            if ws.get("path"):
                tr["path"] = str(ws["path"])
            hdrs = ws.get("headers") if isinstance(ws.get("headers"), dict) else {}
            ws_hdrs = proxy.get("ws-headers") if isinstance(proxy.get("ws-headers"), dict) else {}
            host = hdrs.get("Host") or hdrs.get("host") or ws_hdrs.get("Host") or ws_hdrs.get("host")
            if host:
                tr["headers"] = {"Host": str(host)}
            out["transport"] = tr
            return True
        if n == "grpc":
            gs = proxy.get("grpc-opts") if isinstance(proxy.get("grpc-opts"), dict) else {}
            tr = {"type": "grpc"}
            if gs.get("grpc-service-name"):
                tr["service_name"] = str(gs["grpc-service-name"])
            out["transport"] = tr
            return True
        if n == "httpupgrade":
            hs = proxy.get("httpupgrade-opts") if isinstance(proxy.get("httpupgrade-opts"), dict) else {}
            tr = {"type": "httpupgrade"}
            if hs.get("path"):
                tr["path"] = str(hs["path"])
            if hs.get("host"):
                tr["host"] = str(hs["host"])
            out["transport"] = tr
            return True
        if n in ("h2", "http"):
            opts = proxy.get("h2-opts") if isinstance(proxy.get("h2-opts"), dict) else (
                proxy.get("http-opts") if isinstance(proxy.get("http-opts"), dict) else {}
            )
            tr = {"type": "http"}
            path_val = opts.get("path")
            if isinstance(path_val, list) and path_val:
                tr["path"] = str(path_val[0])
            elif isinstance(path_val, str) and path_val:
                tr["path"] = path_val
            hosts = opts.get("host")
            if isinstance(hosts, list) and hosts:
                tr["host"] = [str(h) for h in hosts if h]
            elif isinstance(hosts, str) and hosts:
                tr["host"] = [hosts]
            out["transport"] = tr
            return True
        return False

    if ptype == "vless":
        uuid = str(proxy.get("uuid") or "").strip()
        if not uuid:
            return None
        net = str(proxy.get("network") or "tcp").lower().strip()
        out: dict[str, Any] = {
            "type": "vless",
            "tag": tag,
            "server": server,
            "server_port": port,
            "uuid": uuid,
            "packet_encoding": "xudp",
        }
        flow = str(proxy.get("flow") or "").strip()
        if flow and net in ("", "tcp", "raw"):
            out["flow"] = flow
        if not _apply_clash_transport(net, out):
            return None

        reality_opts = proxy.get("reality-opts")
        sni = str(proxy.get("servername") or proxy.get("sni") or "").strip()
        fp = str(proxy.get("client-fingerprint") or "chrome").strip()
        if isinstance(reality_opts, dict):
            pbk = str(reality_opts.get("public-key") or "").strip()
            if not sni or not profile_store.is_valid_reality_pubkey(pbk):
                return None
            reality: dict[str, Any] = {"enabled": True, "public_key": pbk}
            sid = str(reality_opts.get("short-id") or "").strip()
            if sid:
                reality["short_id"] = sid
            out["tls"] = {
                "enabled": True,
                "server_name": sni,
                "reality": reality,
                "utls": {"enabled": True, "fingerprint": fp if fp != "unsafe" else "chrome"},
            }
        elif _as_bool(proxy.get("tls")):
            tls_obj: dict[str, Any] = {"enabled": True}
            if sni:
                tls_obj["server_name"] = sni
            if _as_bool(proxy.get("skip-cert-verify")):
                tls_obj["insecure"] = True
            alpn = _split_alpn(proxy.get("alpn"))
            if alpn:
                tls_obj["alpn"] = alpn
            if fp and fp != "unsafe":
                tls_obj["utls"] = {"enabled": True, "fingerprint": fp}
            out["tls"] = tls_obj
        return out, name

    if ptype == "trojan":
        password = str(proxy.get("password") or "").strip()
        if not password:
            return None
        net = str(proxy.get("network") or "tcp").lower().strip()
        out = {
            "type": "trojan",
            "tag": tag,
            "server": server,
            "server_port": port,
            "password": password,
        }
        if not _apply_clash_transport(net, out):
            return None
        sni = str(proxy.get("sni") or proxy.get("servername") or server).strip()
        tls_obj = {"enabled": True, "server_name": sni}
        if _as_bool(proxy.get("skip-cert-verify")):
            tls_obj["insecure"] = True
        alpn = _split_alpn(proxy.get("alpn"))
        if alpn:
            tls_obj["alpn"] = alpn
        fp = str(proxy.get("client-fingerprint") or "").strip()
        if fp and fp != "unsafe":
            tls_obj["utls"] = {"enabled": True, "fingerprint": fp}
        out["tls"] = tls_obj
        return out, name

    if ptype == "vmess":
        uuid = str(proxy.get("uuid") or "").strip()
        if not uuid:
            return None
        sec = str(proxy.get("cipher") or "auto").lower().strip()
        if sec not in ("auto", "aes-128-gcm", "chacha20-poly1305", "none", "zero"):
            sec = "auto"
        net = str(proxy.get("network") or "tcp").lower().strip()
        out = {
            "type": "vmess",
            "tag": tag,
            "server": server,
            "server_port": port,
            "uuid": uuid,
            "security": sec,
            "alter_id": max(0, _as_int(proxy.get("alterId"), 0)),
        }
        if not _apply_clash_transport(net, out):
            return None
        if _as_bool(proxy.get("tls")):
            tls_obj = {"enabled": True}
            sni = str(proxy.get("servername") or proxy.get("sni") or server).strip()
            if sni:
                tls_obj["server_name"] = sni
            if _as_bool(proxy.get("skip-cert-verify")):
                tls_obj["insecure"] = True
            alpn = _split_alpn(proxy.get("alpn"))
            if alpn:
                tls_obj["alpn"] = alpn
            fp = str(proxy.get("client-fingerprint") or "").strip()
            if fp and fp != "unsafe":
                tls_obj["utls"] = {"enabled": True, "fingerprint": fp}
            out["tls"] = tls_obj
        return out, name

    if ptype in ("ss", "shadowsocks"):
        method = str(proxy.get("cipher") or proxy.get("method") or "").strip()
        password = str(proxy.get("password") or "")
        if not method or not profile_store.is_valid_ss_password(method, password):
            return None
        out = {
            "type": "shadowsocks",
            "tag": tag,
            "server": server,
            "server_port": port,
            "method": method,
            "password": password,
        }
        plugin = str(proxy.get("plugin") or "").strip()
        if plugin in ("simple-obfs", "obfs", "obfs-local"):
            plugin = "obfs-local"
        if plugin:
            out["plugin"] = plugin
            popts = proxy.get("plugin-opts")
            if isinstance(popts, dict) and popts:
                pairs = []
                for k, v in popts.items():
                    key = "obfs" if k == "mode" else ("obfs-host" if k == "host" else k)
                    pairs.append(f"{key}={v}")
                out["plugin_opts"] = ";".join(pairs)
            elif isinstance(popts, str) and popts.strip():
                out["plugin_opts"] = popts.strip()
        return out, name

    if ptype == "hysteria2":
        password = str(proxy.get("password") or "").strip()
        if not password:
            return None
        sni = str(proxy.get("sni") or proxy.get("servername") or server).strip()
        tls_obj = {"enabled": True, "server_name": sni, "alpn": _split_alpn(proxy.get("alpn")) or ["h3"]}
        if _as_bool(proxy.get("skip-cert-verify")):
            tls_obj["insecure"] = True
        out = {
            "type": "hysteria2",
            "tag": tag,
            "server": server,
            "server_port": port,
            "password": password,
            "tls": tls_obj,
        }
        obfs = str(proxy.get("obfs") or "").lower().strip()
        obfs_pw = str(proxy.get("obfs-password") or "").strip()
        if obfs == "salamander" and obfs_pw:
            out["obfs"] = {"type": "salamander", "password": obfs_pw}
        up_m = _as_int(re.sub(r"\D+", "", str(proxy.get("up") or "")), 0)
        down_m = _as_int(re.sub(r"\D+", "", str(proxy.get("down") or "")), 0)
        if up_m > 0:
            out["up_mbps"] = up_m
        if down_m > 0:
            out["down_mbps"] = down_m
        return out, name

    if ptype == "hysteria":
        auth_str = str(proxy.get("auth-str") or proxy.get("auth_str") or "").strip()
        if not auth_str:
            return None
        sni = str(proxy.get("sni") or proxy.get("servername") or server).strip()
        tls_obj = {"enabled": True, "server_name": sni, "alpn": _split_alpn(proxy.get("alpn")) or ["h3"]}
        if _as_bool(proxy.get("skip-cert-verify")):
            tls_obj["insecure"] = True
        up_m = max(1, _as_int(re.sub(r"\D+", "", str(proxy.get("up") or "")), 100))
        down_m = max(1, _as_int(re.sub(r"\D+", "", str(proxy.get("down") or "")), 100))
        out = {
            "type": "hysteria",
            "tag": tag,
            "server": server,
            "server_port": port,
            "auth_str": auth_str,
            "up_mbps": up_m,
            "down_mbps": down_m,
            "tls": tls_obj,
        }
        obfs = str(proxy.get("obfs") or "").strip()
        if obfs and obfs.lower() != "none":
            out["obfs"] = obfs
        return out, name

    return None


def _make_node_tag(
    sub_id: str,
    source_type: str,
    out: dict[str, Any],
    used_tags: set[str],
) -> str:
    cred = str(out.get("uuid") or out.get("password") or out.get("auth_str") or "")
    cred_hash = hashlib.sha256(cred.encode("utf-8")).hexdigest()[:8]
    tls = out.get("tls") if isinstance(out.get("tls"), dict) else {}
    sni = str(tls.get("server_name") or "").lower().strip()
    tr = out.get("transport") if isinstance(out.get("transport"), dict) else {}
    ttype = str(tr.get("type") or "").lower().strip()
    path = str(tr.get("path") or tr.get("service_name") or "").strip()

    fp_src = f"{out.get('type')}|{str(out.get('server')).lower()}|{out.get('server_port')}|{sni}|{ttype}|{path}|{cred_hash}"
    digest = hashlib.sha256(fp_src.encode("utf-8")).hexdigest()[:8]

    if source_type == "manual" or sub_id == "manual":
        base = f"manual-{digest}"
    else:
        short_sub = re.sub(r"[^a-zA-Z0-9]", "", sub_id.replace("sub_", ""))[:8] or "sub"
        base = f"sub-{short_sub}-{digest}"

    tag = base
    n = 2
    while tag in used_tags:
        tag = f"{base}-{n}"
        n += 1
    used_tags.add(tag)
    return tag


def _finalize_node_record(
    out: dict[str, Any],
    name: str,
    *,
    sub_id: str,
    sub_name: str,
    source_type: str,
    used_tags: set[str],
    seen_endpoints: set[tuple[str, str, int, str, str]],
    excluded_countries: Iterable[str] | None,
) -> dict[str, Any] | None:
    cc = infer_country(name, str(out.get("server") or ""))
    if profile_store.is_country_excluded(cc, name, excluded_countries):
        return None
    ep = profile_store.endpoint_key(out)
    if ep in seen_endpoints:
        return None
    seen_endpoints.add(ep)

    tag = _make_node_tag(sub_id, source_type, out, used_tags)
    out = dict(out)
    out["tag"] = tag

    return {
        "tag": tag,
        "name": name,
        "type": str(out["type"]),
        "proto": profile_store.format_proto(out),
        "server": str(out["server"]),
        "port": int(out["server_port"]),
        "country": cc,
        "sub_id": sub_id,
        "sub_name": sub_name,
        "source_type": source_type,
        "favorite": False,
        "latency": -1,
        "live": False,
        "health": {
            "status": "untested",
            "latency_ms": None,
            "checked_at": None,
            "error": "",
        },
        "outbound": out,
    }


def parse_subscription_payload(
    raw_text: str,
    sub_id: str,
    *,
    excluded_countries: Iterable[str] | None = None,
    sub_name: str = "",
    source_type: str = "subscription",
    _depth: int = 0,
) -> list[dict[str, Any]]:
    """Parse subscription payload (Base64, URI list, JSON, Clash YAML) into normalized nodes."""
    stripped = (raw_text or "").lstrip("\ufeff").strip()
    if not stripped:
        return []

    used_tags: set[str] = set()
    seen_endpoints: set[tuple[str, str, int, str, str]] = set()
    nodes: list[dict[str, Any]] = []

    # 1. JSON payload
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            parsed = json.loads(stripped)
        except Exception:
            parsed = None
        if parsed is not None:
            raw_items: list[Any]
            if isinstance(parsed, dict) and isinstance(parsed.get("outbounds"), list):
                raw_items = parsed["outbounds"]
            elif isinstance(parsed, list):
                raw_items = parsed
            elif isinstance(parsed, dict):
                raw_items = [parsed]
            else:
                raw_items = []

            for idx, item in enumerate(raw_items):
                if not isinstance(item, dict):
                    continue
                out = profile_store.normalize_outbound(item, tag=f"tmp-{idx}")
                if not out:
                    continue
                name = _clean_display_name(
                    str(item.get("name") or item.get("tag") or item.get("ps") or ""),
                    f"{out['server']}:{out['server_port']}",
                )
                rec = _finalize_node_record(
                    out,
                    name,
                    sub_id=sub_id,
                    sub_name=sub_name,
                    source_type=source_type,
                    used_tags=used_tags,
                    seen_endpoints=seen_endpoints,
                    excluded_countries=excluded_countries,
                )
                if rec:
                    nodes.append(rec)
            return nodes

    # 2. Clash YAML payload
    if _CLASH_YAML_RE.search(stripped):
        proxies: list[dict[str, Any]] = []
        try:
            import yaml  # type: ignore[import-not-found]

            loaded = yaml.safe_load(stripped)
            if isinstance(loaded, dict):
                raw_proxies = loaded.get("proxies") or loaded.get("Proxy") or []
                if isinstance(raw_proxies, list):
                    proxies = [p for p in raw_proxies if isinstance(p, dict)]
        except Exception:
            proxies = []
        if not proxies:
            proxies = parse_clash_yaml_proxies(stripped)

        for idx, proxy in enumerate(proxies):
            res = _clash_proxy_to_outbound(proxy, tag=f"tmp-{idx}")
            if not res:
                continue
            out, name = res
            rec = _finalize_node_record(
                out,
                name,
                sub_id=sub_id,
                sub_name=sub_name,
                source_type=source_type,
                used_tags=used_tags,
                seen_endpoints=seen_endpoints,
                excluded_countries=excluded_countries,
            )
            if rec:
                nodes.append(rec)
        return nodes

    # 3. Plain URI list
    lines = [ln.strip() for ln in stripped.splitlines() if ln.strip()]
    if any(_URI_SCHEME_RE.match(ln) for ln in lines):
        for idx, line in enumerate(lines):
            if not _URI_SCHEME_RE.match(line):
                continue
            res = _parse_uri(line, tag=f"tmp-{idx}")
            if not res:
                continue
            out, name = res
            rec = _finalize_node_record(
                out,
                name,
                sub_id=sub_id,
                sub_name=sub_name,
                source_type=source_type,
                used_tags=used_tags,
                seen_endpoints=seen_endpoints,
                excluded_countries=excluded_countries,
            )
            if rec:
                nodes.append(rec)
        return nodes

    # 4. Base64-encoded payload (standard or URL-safe, possibly unpadded)
    if _depth < 1:
        decoded = _decode_b64_text(stripped)
        if decoded and decoded.strip() != stripped:
            return parse_subscription_payload(
                decoded,
                sub_id,
                excluded_countries=excluded_countries,
                sub_name=sub_name,
                source_type=source_type,
                _depth=_depth + 1,
            )

    return []


# --------------------------------------------------------------------------- Atomic JSON Store

def _store_path(path: Path | None = None) -> Path:
    return path if path is not None else paths.build_paths()["SUBSCRIPTIONS_FILE"]


def _cache_path(path: Path | None = None) -> Path:
    return path if path is not None else paths.build_paths()["NODES_CACHE_FILE"]


def load_store(path: Path | None = None) -> dict[str, Any]:
    with _STORE_LOCK:
        p = _store_path(path)
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    subs = data.get("subscriptions")
                    manual = data.get("manual_nodes")
                    return {
                        "version": 1,
                        "subscriptions": list(subs) if isinstance(subs, list) else [],
                        "manual_nodes": list(manual) if isinstance(manual, list) else [],
                    }
            except Exception:
                pass
        return {"version": 1, "subscriptions": [], "manual_nodes": []}


def save_store(store: dict[str, Any], path: Path | None = None) -> None:
    with _STORE_LOCK:
        p = _store_path(path)
        payload = {
            "version": 1,
            "subscriptions": list(store.get("subscriptions") or []),
            "manual_nodes": list(store.get("manual_nodes") or []),
        }
        paths.atomic_write_json(p, payload)


def load_nodes_cache(path: Path | None = None) -> list[dict[str, Any]]:
    with _STORE_LOCK:
        p = _cache_path(path)
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("nodes"), list):
                    return [n for n in data["nodes"] if isinstance(n, dict)]
            except Exception:
                pass
        return []


def save_nodes_cache(nodes: list[dict[str, Any]], path: Path | None = None) -> None:
    with _STORE_LOCK:
        p = _cache_path(path)
        payload = {
            "version": 1,
            "updated_at": _utc_now_iso(),
            "nodes": nodes,
        }
        paths.atomic_write_json(p, payload)


def _merge_preserved_state(
    new_nodes: list[dict[str, Any]],
    old_nodes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_tag = {str(n.get("tag")): n for n in old_nodes if n.get("tag")}
    by_ep: dict[tuple[str, str, int, str, str], dict[str, Any]] = {}
    for n in old_nodes:
        out = n.get("outbound")
        if isinstance(out, dict):
            by_ep[profile_store.endpoint_key(out)] = n

    merged: list[dict[str, Any]] = []
    for n in new_nodes:
        prev = by_tag.get(n["tag"])
        if prev is None and isinstance(n.get("outbound"), dict):
            prev = by_ep.get(profile_store.endpoint_key(n["outbound"]))
        if prev is not None:
            if prev.get("favorite"):
                n["favorite"] = True
            prev_health = prev.get("health")
            if isinstance(prev_health, dict) and prev_health.get("status") in ("ok", "timeout", "error"):
                n["health"] = dict(prev_health)
                lat = prev_health.get("latency_ms")
                n["latency"] = int(lat) if prev_health["status"] == "ok" and isinstance(lat, int) else -1
                n["live"] = prev_health["status"] == "ok"
        merged.append(n)
    return merged


def _make_sub_id(seed: str) -> str:
    digest = hashlib.sha256(f"{seed}|{time.time_ns()}".encode("utf-8")).hexdigest()[:12]
    return f"sub_{digest}"


def _derive_default_sub_name(url: str | None, fetched_title: str | None, existing_count: int) -> str:
    if fetched_title:
        return fetched_title
    if url:
        p = _safe_urlsplit(url)
        host = (p.hostname or "") if p is not None else ""
        if host:
            return host
    return f"Подписка #{existing_count + 1}"


def add_subscription(
    *,
    name: str | None = None,
    url: str | None = None,
    raw_content: str | None = None,
    excluded_countries: Iterable[str] | None = None,
    fetch_fn: Callable[[str], FetchResult] = fetch_subscription,
    store_path: Path | None = None,
    cache_path: Path | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Add a subscription from `url` or pasted `raw_content` (or add manual nodes if no url/raw)."""
    clean_url = (url or "").strip()
    clean_raw = (raw_content or "").strip()
    if not clean_url and not clean_raw:
        raise ValueError("Необходимо указать url или raw_content")

    fetched: FetchResult | None = None
    if clean_url and not clean_raw:
        fetched = fetch_fn(clean_url)
        clean_raw = fetched.raw_text

    with _STORE_LOCK:
        store = load_store(store_path)
        sub_id = _make_sub_id(clean_url or name or clean_raw[:64])
        sub_name = (name or "").strip() or _derive_default_sub_name(
            clean_url or None,
            fetched.title if fetched else None,
            len(store["subscriptions"]),
        )
        parsed_nodes = parse_subscription_payload(
            clean_raw,
            sub_id,
            excluded_countries=[] if excluded_countries is None else excluded_countries,
            sub_name=sub_name,
            source_type="subscription",
        )
        if not parsed_nodes:
            raise ValueError("Не удалось распознать ни одного подходящего узла")

        sub_meta: dict[str, Any] = {
            "id": sub_id,
            "name": sub_name,
            "url": clean_url,
            "enabled": True,
            "auto_update_hours": (fetched.update_interval_hours if fetched and fetched.update_interval_hours else 12),
            "last_updated": _utc_now_iso(),
            "last_error": "",
            "node_count": len(parsed_nodes),
            "live_count": sum(1 for n in parsed_nodes if n.get("live")),
            "traffic": fetched.traffic if fetched else None,
            "raw_snapshot": clean_raw if not clean_url else "",
        }
        store["subscriptions"].append(sub_meta)
        save_store(store, store_path)

        cached = load_nodes_cache(cache_path)
        cached = [n for n in cached if n.get("sub_id") != sub_id]
        cached.extend(parsed_nodes)
        save_nodes_cache(cached, cache_path)
        return sub_meta, parsed_nodes


def refresh_subscription(
    sub_id: str,
    *,
    excluded_countries: Iterable[str] | None = None,
    fetch_fn: Callable[[str], FetchResult] = fetch_subscription,
    store_path: Path | None = None,
    cache_path: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Refresh an existing subscription, preserving favorites and cached health."""
    with _STORE_LOCK:
        store = load_store(store_path)
        target: dict[str, Any] | None = None
        for s in store["subscriptions"]:
            if s.get("id") == sub_id:
                target = s
                break
        if target is None:
            raise KeyError(sub_id)

        url = str(target.get("url") or "").strip()
        raw_snapshot = str(target.get("raw_snapshot") or "").strip()
        sub_name = str(target.get("name") or sub_id)

    if not url and not raw_snapshot:
        raise ValueError("Подписка не содержит URL или сохранённого содержимого")

    fetched: FetchResult | None = None
    if url:
        try:
            fetched = fetch_fn(url)
            raw_text = fetched.raw_text
        except Exception as exc:
            with _STORE_LOCK:
                store = load_store(store_path)
                for s in store["subscriptions"]:
                    if s.get("id") == sub_id:
                        s["last_error"] = str(exc)
                        save_store(store, store_path)
                        break
            raise
    else:
        raw_text = raw_snapshot

    with _STORE_LOCK:
        store = load_store(store_path)
        target = None
        for s in store["subscriptions"]:
            if s.get("id") == sub_id:
                target = s
                break
        if target is None:
            raise KeyError(sub_id)

        sub_name = str(target.get("name") or sub_name)
        new_nodes = parse_subscription_payload(
            raw_text,
            sub_id,
            excluded_countries=[] if excluded_countries is None else excluded_countries,
            sub_name=sub_name,
            source_type="subscription",
        )
        if not new_nodes:
            target["last_error"] = "Не найдено валидных узлов после обновления"
            save_store(store, store_path)
            raise ValueError(target["last_error"])

        old_all = load_nodes_cache(cache_path)
        old_sub_nodes = [n for n in old_all if n.get("sub_id") == sub_id]
        other_nodes = [n for n in old_all if n.get("sub_id") != sub_id]

        merged = _merge_preserved_state(new_nodes, old_sub_nodes)
        save_nodes_cache(other_nodes + merged, cache_path)

        target["last_updated"] = _utc_now_iso()
        target["last_error"] = ""
        target["node_count"] = len(merged)
        target["live_count"] = sum(1 for n in merged if n.get("live"))
        if fetched:
            if fetched.traffic is not None:
                target["traffic"] = fetched.traffic
            if fetched.update_interval_hours:
                target["auto_update_hours"] = fetched.update_interval_hours
        save_store(store, store_path)
        return dict(target), len(merged)


def refresh_all_subscriptions(
    *,
    excluded_countries: Iterable[str] | None = None,
    fetch_fn: Callable[[str], FetchResult] = fetch_subscription,
    store_path: Path | None = None,
    cache_path: Path | None = None,
) -> tuple[int, list[str]]:
    """Refresh all enabled subscriptions; returns (updated_count, errors)."""
    with _STORE_LOCK:
        store = load_store(store_path)
        sub_ids = [str(s["id"]) for s in store["subscriptions"] if s.get("enabled", True)]

    updated = 0
    errors: list[str] = []
    for sid in sub_ids:
        try:
            refresh_subscription(
                sid,
                excluded_countries=excluded_countries,
                fetch_fn=fetch_fn,
                store_path=store_path,
                cache_path=cache_path,
            )
            updated += 1
        except Exception as exc:
            errors.append(f"{sid}: {exc}")
    return updated, errors


def update_subscription(
    sub_id: str,
    *,
    name: str | None = None,
    url: str | None = None,
    enabled: bool | None = None,
    auto_update_hours: int | None = None,
    store_path: Path | None = None,
    cache_path: Path | None = None,
) -> dict[str, Any]:
    """Update subscription metadata and sync sub_name in nodes_cache."""
    with _STORE_LOCK:
        store = load_store(store_path)
        target: dict[str, Any] | None = None
        for s in store["subscriptions"]:
            if s.get("id") == sub_id:
                target = s
                break
        if target is None:
            raise KeyError(sub_id)

        if name is not None:
            clean_name = name.strip()
            if not clean_name:
                raise ValueError("Имя подписки не может быть пустым")
            target["name"] = clean_name
            cached = load_nodes_cache(cache_path)
            for n in cached:
                if n.get("sub_id") == sub_id:
                    n["sub_name"] = clean_name
            save_nodes_cache(cached, cache_path)

        if url is not None:
            clean_url = url.strip()
            if clean_url:
                parsed = _safe_urlsplit(clean_url)
                if parsed is None or parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
                    raise ValueError("Некорректный URL подписки")
            target["url"] = clean_url

        if enabled is not None:
            target["enabled"] = bool(enabled)

        if auto_update_hours is not None:
            target["auto_update_hours"] = max(1, int(auto_update_hours))

        save_store(store, store_path)
        return target


def delete_subscription(
    sub_id: str,
    *,
    store_path: Path | None = None,
    cache_path: Path | None = None,
) -> int:
    """Delete a subscription and remove its cached nodes; returns deleted node count."""
    with _STORE_LOCK:
        store = load_store(store_path)
        before = len(store["subscriptions"])
        store["subscriptions"] = [s for s in store["subscriptions"] if s.get("id") != sub_id]
        if len(store["subscriptions"]) == before:
            raise KeyError(sub_id)
        save_store(store, store_path)

        cached = load_nodes_cache(cache_path)
        kept = [n for n in cached if n.get("sub_id") != sub_id]
        deleted_nodes = len(cached) - len(kept)
        save_nodes_cache(kept, cache_path)
        return deleted_nodes


def get_all_nodes(
    *,
    excluded_countries: Iterable[str] | None = None,
    include_disabled: bool = False,
    favorite_tags: Iterable[str] | None = None,
    store_path: Path | None = None,
    cache_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Return subscription + manual nodes filtered by enabled state and excluded_countries."""
    with _STORE_LOCK:
        store = load_store(store_path)
        cached = load_nodes_cache(cache_path)
        enabled_map = {str(s["id"]): bool(s.get("enabled", True)) for s in store["subscriptions"]}
        sub_names = {str(s["id"]): str(s.get("name") or s["id"]) for s in store["subscriptions"]}
        fav_set = {str(t) for t in (favorite_tags or []) if str(t)}

        result: list[dict[str, Any]] = []
        seen_tags: set[str] = set()

        for raw in list(cached) + list(store.get("manual_nodes") or []):
            if not isinstance(raw, dict):
                continue
            tag = str(raw.get("tag") or "")
            if not tag or tag in seen_tags:
                continue
            sid = str(raw.get("sub_id") or "")
            stype = str(raw.get("source_type") or ("manual" if sid == "manual" else "subscription"))
            if stype == "subscription" and not include_disabled:
                if sid in enabled_map and not enabled_map[sid]:
                    continue
            name = str(raw.get("name") or tag)
            cc = str(raw.get("country") or "--").upper()
            if profile_store.is_country_excluded(cc, name, excluded_countries):
                continue

            node = dict(raw)
            if sid in sub_names:
                node["sub_name"] = sub_names[sid]
            if tag in fav_set:
                node["favorite"] = True
            seen_tags.add(tag)
            result.append(node)

        return result


def set_node_favorite(
    tag: str,
    favorite: bool | None,
    *,
    cache_path: Path | None = None,
) -> bool | None:
    """Atomically update a node's `favorite` flag in `nodes_cache.json` under `_STORE_LOCK`."""
    with _STORE_LOCK:
        cached = load_nodes_cache(cache_path)
        matches = [n for n in cached if n.get("tag") == tag]
        if not matches:
            return None
        new_fav = (not bool(matches[0].get("favorite"))) if favorite is None else bool(favorite)
        changed = False
        for n in matches:
            if bool(n.get("favorite")) != new_fav:
                n["favorite"] = new_fav
                changed = True
        if changed:
            save_nodes_cache(cached, cache_path)
        return new_fav


def update_cached_nodes_health(
    updated_nodes: list[dict[str, Any]],
    *,
    store_path: Path | None = None,
    cache_path: Path | None = None,
) -> None:
    """Persist health results back into nodes_cache.json and refresh subscription live_count."""
    with _STORE_LOCK:
        by_tag = {str(n.get("tag")): n for n in updated_nodes if n.get("tag")}
        cached = load_nodes_cache(cache_path)
        changed = False
        for node in cached:
            upd = by_tag.get(str(node.get("tag")))
            if upd is not None:
                node["health"] = dict(upd.get("health") or node.get("health") or {})
                node["latency"] = int(upd.get("latency", node.get("latency", -1)))
                node["live"] = bool(upd.get("live", False))
                changed = True
        if changed:
            save_nodes_cache(cached, cache_path)

        store = load_store(store_path)
        counts: dict[str, tuple[int, int]] = {}
        for node in cached:
            sid = str(node.get("sub_id") or "")
            tot, live = counts.get(sid, (0, 0))
            counts[sid] = (tot + 1, live + (1 if node.get("live") else 0))
        sub_changed = False
        for sub in store["subscriptions"]:
            sid = str(sub.get("id") or "")
            if sid in counts:
                tot, live = counts[sid]
                if sub.get("node_count") != tot or sub.get("live_count") != live:
                    sub["node_count"] = tot
                    sub["live_count"] = live
                    sub_changed = True
        if sub_changed:
            save_store(store, store_path)
