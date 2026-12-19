"""refresh_hops.py - fetch and verify foreign HTTP/SOCKS5 hops for WARP MASQUE.

Discovers random non-RU/BY/T1 proxies from public feeds and verifies both
Cloudflare trace reachability and raw-IP CONNECT to 162.159.198.2:443.
Uses Python 3 standard library only (pure ASCII).
"""

from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import os
from pathlib import Path
import random
import re
import socket
import ssl
import struct
import subprocess
import sys
import time
from typing import Iterable
import urllib.request

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import paths  # noqa: E402

# When the machine itself has no direct internet (everything goes through a
# local proxy), the public feeds and the candidate probes must be routed
# through that proxy too. SHLUZ_PREPROXY is set by the app when it starts us.
PREPROXY = os.environ.get("SHLUZ_PREPROXY", "").strip()

if PREPROXY:
    _proxy_handler = urllib.request.ProxyHandler({
        "http": PREPROXY,
        "https": PREPROXY,
    })
    urllib.request.install_opener(urllib.request.build_opener(_proxy_handler))

PRIMARY_FEEDS: tuple[tuple[str, str], ...] = (
    ("http", "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http&timeout=3000&country=all&ssl=yes"),
    ("socks5", "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=socks5&timeout=3000&country=all"),
    ("http", "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt"),
    ("socks5", "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks5.txt"),
)

FALLBACK_FEEDS: tuple[tuple[str, str], ...] = (
    ("http", "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/http/data.txt"),
    ("socks5", "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/socks5/data.txt"),
    ("http", "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt"),
    ("socks5", "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks5.txt"),
)

FEEDS: tuple[tuple[str, str], ...] = PRIMARY_FEEDS + FALLBACK_FEEDS

EXCLUDED_LOCS = {"RU", "BY", "T1", "CN", "IR", "SY"}
LINE_RE = re.compile(r"^(?:(?:https?|socks5)://)?(\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})$", re.IGNORECASE)
SSL_CTX = ssl.create_default_context()


def is_valid_ipv4(host: str) -> bool:
    parts = host.split(".")
    if len(parts) != 4:
        return False
    for p in parts:
        val = int(p)
        if val < 0 or val > 255:
            return False
    return True


def fetch_feed(scheme: str, url: str) -> list[tuple[str, str, int]]:
    items: list[tuple[str, str, int]] = []
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
    except Exception:
        return items

    for line in raw.splitlines():
        cleaned = line.strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        m = LINE_RE.match(cleaned)
        if not m:
            continue
        host, port_str = m.group(1), m.group(2)
        port = int(port_str)
        if port < 1 or port > 65535 or not is_valid_ipv4(host):
            continue
        items.append((scheme, host, port))
    return items


def collect_candidates() -> list[tuple[str, str, int]]:
    seen: set[tuple[str, str, int]] = set()
    primary: list[tuple[str, str, int]] = []
    fallback: list[tuple[str, str, int]] = []
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
        p_futs = [pool.submit(fetch_feed, scheme, url) for scheme, url in PRIMARY_FEEDS]
        f_futs = [pool.submit(fetch_feed, scheme, url) for scheme, url in FALLBACK_FEEDS]
        for fut in p_futs:
            try:
                for item in fut.result():
                    if item not in seen:
                        seen.add(item)
                        primary.append(item)
            except Exception:
                pass
        for fut in f_futs:
            try:
                for item in fut.result():
                    if item not in seen:
                        seen.add(item)
                        fallback.append(item)
            except Exception:
                pass
    random.shuffle(primary)
    random.shuffle(fallback)
    return primary + fallback


def open_http_tunnel(px_host: str, px_port: int, dst_host: str, dst_port: int, timeout: float) -> socket.socket:
    sock = socket.create_connection((px_host, px_port), timeout=timeout)
    sock.settimeout(timeout)
    req = f"CONNECT {dst_host}:{dst_port} HTTP/1.1\r\nHost: {dst_host}:{dst_port}\r\n\r\n"
    sock.sendall(req.encode("latin-1"))
    buf = b""
    while b"\r\n\r\n" not in buf:
        ch = sock.recv(4096)
        if not ch:
            sock.close()
            raise OSError("http proxy closed during CONNECT")
        buf += ch
        if len(buf) > 16384:
            sock.close()
            raise OSError("http proxy header too large")
    status_line = buf.split(b"\r\n", 1)[0]
    if b" 200" not in status_line:
        sock.close()
        raise OSError(f"http proxy rejected CONNECT: {status_line!r}")
    return sock


def recv_exact(sock: socket.socket, n: int) -> bytes:
    data = bytearray()
    while len(data) < n:
        ch = sock.recv(n - len(data))
        if not ch:
            raise OSError("unexpected EOF from socks5 proxy")
        data += ch
    return bytes(data)


def open_socks5_tunnel(px_host: str, px_port: int, dst_host: str, dst_port: int, timeout: float) -> socket.socket:
    sock = socket.create_connection((px_host, px_port), timeout=timeout)
    sock.settimeout(timeout)
    sock.sendall(b"\x05\x01\x00")
    if recv_exact(sock, 2) != b"\x05\x00":
        sock.close()
        raise OSError("socks5 greeting rejected")
    try:
        addr = b"\x01" + socket.inet_aton(dst_host)
    except OSError:
        raw = dst_host.encode("idna")[:255]
        addr = b"\x03" + bytes([len(raw)]) + raw
    sock.sendall(b"\x05\x01\x00" + addr + struct.pack("!H", dst_port))
    rep = recv_exact(sock, 4)
    if rep[1] != 0:
        sock.close()
        raise OSError(f"socks5 CONNECT failed ({rep[1]})")
    atyp = rep[3]
    if atyp == 1:
        recv_exact(sock, 6)
    elif atyp == 3:
        ln = recv_exact(sock, 1)[0]
        recv_exact(sock, ln + 2)
    else:
        recv_exact(sock, 18)
    return sock


def open_tunnel(scheme: str, px_host: str, px_port: int, dst_host: str, dst_port: int, timeout: float) -> socket.socket:
    if scheme == "http":
        return open_http_tunnel(px_host, px_port, dst_host, dst_port, timeout)
    if scheme == "socks5":
        return open_socks5_tunnel(px_host, px_port, dst_host, dst_port, timeout)
    raise OSError(f"unsupported scheme: {scheme}")


def _recv_exact_sock(sock: socket.socket, size: int) -> bytes:
    buf = b""
    while len(buf) < size:
        chunk = sock.recv(size - len(buf))
        if not chunk:
            raise OSError("closed")
        buf += chunk
    return buf


def _socks5_connect(sock: socket.socket, host: str, port: int) -> None:
    sock.sendall(b"\x05\x01\x00")
    if _recv_exact_sock(sock, 2)[1] != 0:
        raise OSError("socks5 auth rejected")
    name = host.encode("idna")
    sock.sendall(b"\x05\x01\x00\x03" + bytes([len(name)]) + name + int(port).to_bytes(2, "big"))
    head = _recv_exact_sock(sock, 4)
    if head[1] != 0:
        raise OSError("socks5 connect rejected")
    atyp = head[3]
    if atyp == 1:
        _recv_exact_sock(sock, 6)
    elif atyp == 4:
        _recv_exact_sock(sock, 18)
    else:
        _recv_exact_sock(sock, _recv_exact_sock(sock, 1)[0] + 2)


def probe_proxy_chained(
    item: tuple[str, str, int],
    timeout: float,
    excluded_set: set[str],
) -> tuple[float, str, str, str, str] | None:
    """Verify a hop by nesting it behind the local tunnel (SOCKS5 -> hop -> trace)."""
    scheme, host, port = item
    start = time.monotonic()
    sock = None
    try:
        sock = socket.create_connection(("127.0.0.1", int(os.environ.get("SHLUZ_PROXY_PORT", "10808"))),
                                       timeout=4.0)
        sock.settimeout(max(4.0, timeout))
        _socks5_connect(sock, host, port)
        if scheme == "socks5":
            _socks5_connect(sock, "www.cloudflare.com", 80)
        else:
            sock.sendall(b"CONNECT www.cloudflare.com:80 HTTP/1.1\r\nHost: www.cloudflare.com:80\r\n\r\n")
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = sock.recv(512)
                if not chunk:
                    return None
                head += chunk
                if len(head) > 2048:
                    return None
            if b" 200" not in head.split(b"\r\n", 1)[0]:
                return None
        sock.sendall(b"GET /cdn-cgi/trace HTTP/1.1\r\nHost: www.cloudflare.com\r\nConnection: close\r\n\r\n")
        raw = b""
        while len(raw) < 16384:
            chunk = sock.recv(4096)
            if not chunk:
                break
            raw += chunk
        text = raw.decode("utf-8", "ignore")
        if not text.startswith("HTTP/1.") or " 200" not in text.split("\r\n", 1)[0]:
            return None
        loc_m = re.search(r"(?:^|\n)loc=([A-Za-z0-9]+)", text)
        if not loc_m:
            return None
        loc = loc_m.group(1).strip().upper()
        if not loc or loc in excluded_set:
            return None
        colo_m = re.search(r"(?:^|\n)colo=([A-Za-z0-9]+)", text)
        colo = colo_m.group(1).strip().upper() if colo_m else loc
        latency_ms = (time.monotonic() - start) * 1000.0
        return (latency_ms, colo, loc, host, f"{scheme}://{host}:{port}")
    except Exception:
        return None
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def probe_proxy(
    item: tuple[str, str, int],
    timeout: float,
    excluded_locs: Iterable[str] | None = None,
) -> tuple[float, str, str, str, str] | None:
    scheme, host, port = item
    excluded_set = (
        {str(c).strip().upper() for c in excluded_locs if str(c).strip()} | {"T1"}
        if excluded_locs is not None
        else EXCLUDED_LOCS
    )
    if PREPROXY:
        return probe_proxy_chained(item, timeout, excluded_set)

    start = time.monotonic()
    tun_b = None
    try:
        tun_b = open_tunnel(scheme, host, port, "162.159.198.2", 443, timeout)
    except Exception:
        return None
    finally:
        if tun_b is not None:
            try:
                tun_b.close()
            except OSError:
                pass

    tun_a = None
    tls_a = None
    try:
        tun_a = open_tunnel(scheme, host, port, "www.cloudflare.com", 443, timeout)
        tls_a = SSL_CTX.wrap_socket(tun_a, server_hostname="www.cloudflare.com")
        tls_a.settimeout(timeout)
        tls_a.sendall(b"GET /cdn-cgi/trace HTTP/1.1\r\nHost: www.cloudflare.com\r\nConnection: close\r\n\r\n")
        raw_resp = bytearray()
        while len(raw_resp) < 8192:
            ch = tls_a.recv(4096)
            if not ch:
                break
            raw_resp += ch
        text = raw_resp.decode("utf-8", errors="ignore")
        loc_m = re.search(r"(?:^|\n)loc=([A-Za-z0-9]+)", text)
        colo_m = re.search(r"(?:^|\n)colo=([A-Za-z0-9]+)", text)
        if not loc_m:
            return None
        loc = loc_m.group(1).strip().upper()
        if not loc or loc in excluded_set:
            return None
        colo = colo_m.group(1).strip().upper() if colo_m else loc
    except Exception:
        return None
    finally:
        for s in (tls_a, tun_a):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass

    latency_ms = (time.monotonic() - start) * 1000.0
    return (latency_ms, colo, loc, host, f"{scheme}://{host}:{port}")


def select_diverse(results: list[tuple[float, str, str, str, str]], target: int, max_per_colo: int) -> tuple[list[tuple[float, str, str, str, str]], int, list[str]]:
    by_host: dict[str, tuple[float, str, str, str, str]] = {}
    for row in results:
        host = row[3]
        if host not in by_host or row[0] < by_host[host][0]:
            by_host[host] = row

    buckets: dict[str, list[tuple[float, str, str, str, str]]] = {}
    for row in by_host.values():
        buckets.setdefault(row[1], []).append(row)
    for colo in buckets:
        buckets[colo].sort(key=lambda r: r[0])

    colos = sorted(buckets.keys(), key=lambda c: buckets[c][0][0])
    selected: list[tuple[float, str, str, str, str]] = []
    idx = 0
    while len(selected) < target and idx < max_per_colo:
        added = False
        for colo in colos:
            bucket = buckets[colo]
            if idx < len(bucket):
                selected.append(bucket[idx])
                added = True
                if len(selected) >= target:
                    break
        if not added:
            break
        idx += 1

    used_colos = sorted({row[1] for row in selected})
    used_locs = sorted({row[2] for row in selected})
    return selected, len(used_colos), used_locs


def write_hops(out_path: Path, selected: list[tuple[float, str, str, str, str]], excluded_locs: Iterable[str] | None = None) -> None:
    excl_str = "/".join(sorted(excluded_locs)) if excluded_locs else "RU/BY/T1/CN/IR/SY"
    header = [
        "# Auto-generated foreign WARP transport hops (HTTP / SOCKS5 -> 162.159.198.2:443)",
        f"# Updated by refresh_hops.py (non-{excl_str}, verified CONNECT + Cloudflare trace)",
        "",
    ]
    lines = header + [row[4] for row in selected]
    content = "\n".join(lines) + "\n"
    paths.atomic_write_text(out_path, content)


def _run_probes(
    to_test: list[tuple[str, str, int]],
    workers: int,
    timeout: float,
    max_seconds: float,
    early_stop: int,
    excluded_locs: set[str],
) -> tuple[list[tuple[float, str, str, str, str]], int]:
    verified: list[tuple[float, str, str, str, str]] = []
    tested = 0
    if not to_test:
        return verified, tested
    deadline = time.monotonic() + max_seconds
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        pending = {pool.submit(probe_proxy, item, timeout, excluded_locs) for item in to_test}
        while pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or len(verified) >= early_stop:
                break
            done, pending = wait(pending, timeout=min(0.5, remaining), return_when=FIRST_COMPLETED)
            for fut in done:
                tested += 1
                try:
                    res = fut.result()
                except Exception:
                    res = None
                if res is not None:
                    verified.append(res)
                    if len(verified) >= early_stop:
                        break
        for fut in pending:
            fut.cancel()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return verified, tested


def main() -> int:
    default_out = paths.build_paths()["HOPS_FILE"]
    parser = argparse.ArgumentParser(description="Refresh foreign WARP hops")
    parser.add_argument("--out", type=Path, default=default_out)
    parser.add_argument("--target", type=int, default=30)
    parser.add_argument("--sample", type=int, default=900)
    parser.add_argument("--workers", type=int, default=100)
    parser.add_argument("--timeout", type=float, default=4.5)
    parser.add_argument("--max-seconds", type=float, default=35.0)
    parser.add_argument("--max-per-colo", type=int, default=3)
    parser.add_argument("--min-keep", type=int, default=3)
    parser.add_argument("--exclude", type=str, default=",".join(sorted(EXCLUDED_LOCS)))
    args = parser.parse_args()

    excluded_locs = {c.strip().upper() for c in args.exclude.split(",") if c.strip()} | {"T1"}

    global PREPROXY
    orig_workers, orig_sample, orig_timeout, orig_max_seconds = (
        args.workers, args.sample, args.timeout, args.max_seconds
    )
    if PREPROXY:
        # Everything is multiplexed through one local proxy: fewer parallel
        # probes and a longer per-probe budget, or the tunnel just chokes.
        args.workers = min(args.workers, 16)
        args.sample = min(args.sample, 240)
        args.timeout = max(args.timeout, 8.0)
        args.max_seconds = max(args.max_seconds, 45.0)

    candidates = collect_candidates()
    if not candidates and PREPROXY:
        # Tunnel proxy is down/unusable; fall back to direct network.
        PREPROXY = ""
        urllib.request.install_opener(urllib.request.build_opener())
        args.workers, args.sample, args.timeout, args.max_seconds = (
            orig_workers, orig_sample, orig_timeout, orig_max_seconds
        )
        candidates = collect_candidates()

    early_stop = max(args.target * 2, args.min_keep)
    verified, tested = _run_probes(
        candidates[: args.sample], args.workers, args.timeout, args.max_seconds, early_stop, excluded_locs
    )
    selected, colo_count, locs = select_diverse(verified, args.target, args.max_per_colo)

    if len(selected) < args.min_keep and PREPROXY:
        # Chained probing through the tunnel yielded too few hops; retry directly.
        PREPROXY = ""
        urllib.request.install_opener(urllib.request.build_opener())
        if not candidates:
            candidates = collect_candidates()
        verified, tested = _run_probes(
            candidates[: orig_sample], orig_workers, orig_timeout, orig_max_seconds, early_stop, excluded_locs
        )
        selected, colo_count, locs = select_diverse(verified, args.target, args.max_per_colo)

    total_fetched = len(candidates)
    if len(selected) < args.min_keep:
        print(
            f"Fetched {total_fetched} candidates, tested {tested}, found only {len(selected)} hops (< {args.min_keep}); kept existing hops.txt"
        )
        return 1

    write_hops(args.out, selected, excluded_locs)
    locs_str = ", ".join(locs) if locs else "none"
    print(
        f"Fetched {total_fetched} candidates, tested {tested}, saved {len(selected)} hops across {colo_count} colos ({locs_str})"
    )
    return 0


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
