"""api_relay.py - local TLS endpoint that forwards WARP API traffic past the SNI block.

The provider blackholes TLS when the ClientHello carries SNI
api.cloudflareclient.com, but accepts SNI cloudflareclient.com (same zone, and
the real cert covers *.cloudflareclient.com). The client cannot be told to use
another SNI, so this relay terminates its TLS locally with a certificate signed
by a CA we install into the Windows root store, then re-originates TLS upstream
with the allowed SNI and forwards HTTP bytes unchanged.

Because Cloudflare routes by the Host header, the request still reaches the real
WARP API, and the daemon sees a normal successful API response.

  client -> 127.0.0.1:443 (our cert) -> TLS(SNI cloudflareclient.com) -> API
"""

from __future__ import annotations

import socket
import ssl
import sys
import threading
import time
from pathlib import Path

LISTEN = ("127.0.0.1", 443)
UPSTREAM = ("162.159.143.174", 443)
UPSTREAM_SNI = "cloudflareclient.com"

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CERT = ROOT / "certs" / "leaf.pem"
KEY = ROOT / "certs" / "leaf.key.pem"
LOG = ROOT / "logs" / "api-relay.log"
LOG.parent.mkdir(parents=True, exist_ok=True)


def log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


SERVER_CTX = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
SERVER_CTX.load_cert_chain(str(CERT), str(KEY))
SERVER_CTX.set_alpn_protocols(["http/1.1"])

CLIENT_CTX = ssl.create_default_context()
CLIENT_CTX.set_alpn_protocols(["http/1.1"])


def pump(src, dst, label: str) -> None:
    total = 0
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
            total += len(data)
    except (OSError, ssl.SSLError):
        pass
    finally:
        log(f"{label} closed after {total} bytes")
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def handle(raw: socket.socket, addr) -> None:
    peer = f"{addr[0]}:{addr[1]}"
    tls_in = None
    tls_out = None
    try:
        raw.settimeout(15)
        tls_in = SERVER_CTX.wrap_socket(raw, server_side=True)
        tls_in.settimeout(None)
        log(f"{peer}: client TLS ok (alpn={tls_in.selected_alpn_protocol()})")

        tls_out = CLIENT_CTX.wrap_socket(
            socket.create_connection(UPSTREAM, timeout=15),
            server_hostname=UPSTREAM_SNI,
        )
        tls_out.settimeout(None)
        log(f"{peer}: upstream TLS ok (alpn={tls_out.selected_alpn_protocol()})")

        up = threading.Thread(target=pump, args=(tls_in, tls_out, f"{peer} c->s"), daemon=True)
        up.start()
        pump(tls_out, tls_in, f"{peer} s->c")
        up.join(timeout=5)
    except ssl.SSLError as exc:
        log(f"{peer}: TLS error: {exc}")
    except OSError as exc:
        log(f"{peer}: socket error: {exc}")
    finally:
        for s in (tls_in, tls_out, raw):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass


def main() -> int:
    if not CERT.exists() or not KEY.exists():
        print("certs missing; run make_cert.py first", file=sys.stderr)
        return 1

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(LISTEN)
    srv.listen(64)
    log(f"listening on {LISTEN[0]}:{LISTEN[1]} -> {UPSTREAM[0]}:{UPSTREAM[1]} (SNI {UPSTREAM_SNI})")

    while True:
        try:
            conn, addr = srv.accept()
        except OSError:
            continue
        threading.Thread(target=handle, args=(conn, addr), daemon=True).start()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
