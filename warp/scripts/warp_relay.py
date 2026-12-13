"""warp_relay.py - relay WARP MASQUE (162.159.198.2:443) via a foreign proxy hop or fragmented direct.

Usage:
    warp_relay.py <listen_port> <hop_spec> <dst_host> <dst_port> [--log <path>]

<hop_spec>:
    http://host:port    - HTTP CONNECT tunnel to dst_host:dst_port
    socks5://host:port  - SOCKS5 CONNECT tunnel to dst_host:dst_port
    direct              - direct TCP with 3-segment ClientHello fragmentation
"""

from __future__ import annotations

import socket
import struct
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import paths  # noqa: E402

BUFSIZE = 65536
_LOG_PATH: Path | None = None
_LOG_LOCK = threading.Lock()


def _resolve_log_path() -> Path:
    if _LOG_PATH is not None:
        return _LOG_PATH
    return paths.build_paths()["LOGS_DIR"] / "warp-relay.log"


def log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    log_path = _resolve_log_path()
    try:
        with _LOG_LOCK:
            paths.ensure_dir(log_path.parent)
            paths.rotate_log_if_needed(log_path)
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            paths._chown_to_real_user(log_path)
    except OSError:
        pass


def pump(src: socket.socket, dst: socket.socket) -> None:
    try:
        while True:
            data = src.recv(BUFSIZE)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def open_via_http(px_host: str, px_port: int, dst_host: str, dst_port: int) -> socket.socket:
    sock = socket.create_connection((px_host, px_port), timeout=6)
    sock.settimeout(6)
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
    sock.settimeout(None)
    return sock


def open_via_socks5(px_host: str, px_port: int, dst_host: str, dst_port: int) -> socket.socket:
    sock = socket.create_connection((px_host, px_port), timeout=6)
    sock.settimeout(6)
    sock.sendall(b"\x05\x01\x00")
    if sock.recv(2) != b"\x05\x00":
        sock.close()
        raise OSError("socks5 greeting rejected")
    try:
        addr = b"\x01" + socket.inet_aton(dst_host)
    except OSError:
        raw = dst_host.encode("idna")[:255]
        addr = b"\x03" + bytes([len(raw)]) + raw
    sock.sendall(b"\x05\x01\x00" + addr + struct.pack("!H", dst_port))
    rep = sock.recv(4)
    if len(rep) < 4 or rep[1] != 0:
        code = rep[1] if len(rep) > 1 else -1
        sock.close()
        raise OSError(f"socks5 CONNECT failed ({code})")
    atyp = rep[3]
    if atyp == 1:
        sock.recv(6)
    elif atyp == 3:
        ln = sock.recv(1)[0]
        sock.recv(ln + 2)
    else:
        sock.recv(18)
    sock.settimeout(None)
    return sock


def handle_direct_frag(client: socket.socket, dst_host: str, dst_port: int) -> socket.socket:
    client.settimeout(10)
    head = bytearray()
    while len(head) < 5 or len(head) < 5 + int.from_bytes(head[3:5], "big"):
        ch = client.recv(BUFSIZE)
        if not ch:
            raise OSError("eof reading ClientHello")
        head += ch
        if len(head) > 8192:
            break
    upstream = socket.create_connection((dst_host, dst_port), timeout=8)
    upstream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    for start, end in ((0, 1), (1, 3), (3, len(head))):
        if start >= len(head):
            break
        upstream.sendall(bytes(head[start:end]))
        time.sleep(0.03)
    client.settimeout(None)
    return upstream


def handle(client: socket.socket, addr, hop_spec: str, dst_host: str, dst_port: int) -> None:
    upstream = None
    try:
        if hop_spec == "direct":
            upstream = handle_direct_frag(client, dst_host, dst_port)
        else:
            parsed = urlparse(hop_spec)
            scheme = parsed.scheme.lower()
            px_host = parsed.hostname or ""
            px_port = parsed.port or (1080 if scheme == "socks5" else 8080)
            if scheme == "socks5":
                upstream = open_via_socks5(px_host, px_port, dst_host, dst_port)
            elif scheme == "http":
                upstream = open_via_http(px_host, px_port, dst_host, dst_port)
            else:
                raise OSError(f"unsupported hop scheme: {scheme}")

        log(f"{addr[0]}:{addr[1]} connected via {hop_spec} -> {dst_host}:{dst_port}")
        t = threading.Thread(target=pump, args=(client, upstream), daemon=True)
        t.start()
        pump(upstream, client)
    except Exception as exc:
        log(f"{addr[0]}:{addr[1]} error ({hop_spec}): {exc}")
    finally:
        for s in (client, upstream):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass


def main() -> int:
    global _LOG_PATH
    if len(sys.argv) < 5:
        print(
            "usage: warp_relay.py <listen_port> <hop_spec> <dst_host> <dst_port> [--log <path>]",
            file=sys.stderr,
        )
        return 1
    lport = int(sys.argv[1])
    hop_spec = sys.argv[2].strip()
    dst_host = sys.argv[3].strip()
    dst_port = int(sys.argv[4])
    if len(sys.argv) >= 7 and sys.argv[5] == "--log":
        _LOG_PATH = Path(sys.argv[6]).expanduser()
    elif len(sys.argv) >= 6 and sys.argv[5] and not sys.argv[5].startswith("-"):
        _LOG_PATH = Path(sys.argv[5]).expanduser()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", lport))
    srv.listen(64)
    log(f"listening 127.0.0.1:{lport} via {hop_spec} -> {dst_host}:{dst_port}")
    while True:
        conn, addr = srv.accept()
        threading.Thread(target=handle, args=(conn, addr, hop_spec, dst_host, dst_port), daemon=True).start()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
