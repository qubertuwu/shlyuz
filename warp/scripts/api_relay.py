"""api_relay.py - local TLS endpoint that forwards WARP API traffic past the SNI block.

Terminates TLS locally with a local leaf certificate, then re-originates TLS upstream
with the allowed SNI and forwards HTTP bytes unchanged.

  client -> 127.0.0.1:443 (local cert) -> TLS(SNI cloudflareclient.com) -> API
"""

from __future__ import annotations

import socket
import ssl
import sys
import threading
import time
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import paths  # noqa: E402

LISTEN = ("127.0.0.1", 443)
UPSTREAM = ("162.159.143.174", 443)
UPSTREAM_SNI = "cloudflareclient.com"

CERT = paths.CERTS_DIR / "leaf.pem"
KEY = paths.CERTS_DIR / "leaf.key.pem"
_LOG_LOCK = threading.Lock()

SERVER_CTX: ssl.SSLContext | None = None
CLIENT_CTX: ssl.SSLContext | None = None


def _resolve_log_path() -> Path:
    return paths.build_paths()["LOGS_DIR"] / "api-relay.log"


def log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    log_path = _resolve_log_path()
    try:
        with _LOG_LOCK:
            paths.ensure_dir(log_path.parent)
            paths.rotate_log_if_needed(log_path)
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            paths._chown_to_real_user(log_path)
    except OSError:
        pass


def init_ssl_contexts() -> tuple[ssl.SSLContext, ssl.SSLContext]:
    global SERVER_CTX, CLIENT_CTX
    srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv_ctx.load_cert_chain(str(CERT), str(KEY))
    srv_ctx.set_alpn_protocols(["http/1.1"])

    cli_ctx = ssl.create_default_context()
    cli_ctx.set_alpn_protocols(["http/1.1"])

    SERVER_CTX = srv_ctx
    CLIENT_CTX = cli_ctx
    return srv_ctx, cli_ctx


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
    srv_ctx, cli_ctx = (
        (SERVER_CTX, CLIENT_CTX)
        if SERVER_CTX is not None and CLIENT_CTX is not None
        else init_ssl_contexts()
    )
    try:
        raw.settimeout(15)
        tls_in = srv_ctx.wrap_socket(raw, server_side=True)
        tls_in.settimeout(None)
        log(f"{peer}: client TLS ok (alpn={tls_in.selected_alpn_protocol()})")

        tls_out = cli_ctx.wrap_socket(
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
        print("certs missing under warp/certs/", file=sys.stderr)
        return 1

    init_ssl_contexts()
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
