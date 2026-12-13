"""Unit tests for warp/scripts/health_check.py (F13, B6)."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import IsolatedEnvMixin, WARP_DIR

import health_check  # noqa: E402


def _make_node(tag: str, name: str, server: str = "127.0.0.1", port: int = 443) -> dict:
    return {
        "tag": tag,
        "name": name,
        "server": server,
        "port": port,
        "latency": -1,
        "live": False,
        "health": {"status": "untested", "latency_ms": None, "checked_at": None, "error": ""},
        "outbound": {
            "type": "vless",
            "tag": tag,
            "server": server,
            "server_port": port,
            "uuid": "11111111-1111-1111-1111-111111111111",
        },
    }


class TestHealthCheck(IsolatedEnvMixin, unittest.TestCase):
    def test_custom_probe_fn_and_retains_offline_nodes(self) -> None:
        nodes = [
            _make_node("n-ok", "Germany OK"),
            _make_node("n-to", "Timeout Node"),
            _make_node("n-err", "Error Node"),
            _make_node("n-exc", "Exception Node"),
        ]
        seen_progress: list[str] = []

        def _probe(node: dict, _url: str, _timeout_ms: int) -> dict:
            t = node["tag"]
            if t == "n-ok":
                return {"status": "ok", "latency_ms": 63}
            if t == "n-to":
                return {"status": "timeout", "latency_ms": None, "error": "Timed out"}
            if t == "n-err":
                return {"status": "error", "latency_ms": None, "error": "TLS error"}
            raise RuntimeError("boom")

        results = health_check.check_nodes(
            nodes,
            probe_fn=_probe,
            on_progress=lambda r: seen_progress.append(r["tag"]),
        )
        self.assertEqual(len(results), 4)
        self.assertEqual(set(seen_progress), {"n-ok", "n-to", "n-err", "n-exc"})

        merged = health_check.apply_health_results(nodes, results)
        # B6: offline/timeout/error nodes MUST be retained
        self.assertEqual(len(merged), 4)
        by_tag = {n["tag"]: n for n in merged}

        self.assertTrue(by_tag["n-ok"]["live"])
        self.assertEqual(by_tag["n-ok"]["latency"], 63)
        self.assertEqual(by_tag["n-ok"]["health"]["status"], "ok")

        self.assertFalse(by_tag["n-to"]["live"])
        self.assertEqual(by_tag["n-to"]["latency"], -1)
        self.assertEqual(by_tag["n-to"]["health"]["status"], "timeout")
        self.assertIsNone(by_tag["n-to"]["health"]["latency_ms"])

        self.assertFalse(by_tag["n-err"]["live"])
        self.assertEqual(by_tag["n-err"]["health"]["status"], "error")

        self.assertFalse(by_tag["n-exc"]["live"])
        self.assertEqual(by_tag["n-exc"]["health"]["status"], "error")
        self.assertIn("boom", by_tag["n-exc"]["health"]["error"])

    def test_mock_probes_env_deterministic(self) -> None:
        nodes = [
            _make_node("sub-1", "Netherlands Edge"),
            _make_node("sub-2", "Offline Node"),
            _make_node("sub-3", "Invalid Handshake"),
        ]
        res1 = health_check.check_nodes(nodes)
        res2 = health_check.check_nodes(nodes)
        self.assertEqual(res1[0]["health"]["status"], "ok")
        self.assertEqual(res1[0]["latency"], res2[0]["latency"])
        self.assertEqual(res1[1]["health"]["status"], "timeout")
        self.assertEqual(res1[2]["health"]["status"], "error")

    def test_active_controller_mode_with_mock_core_api(self) -> None:
        os.environ.pop("SHLUZ_MOCK_PROBES", None)

        class _CtrlHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args) -> None:
                return

            def do_GET(self) -> None:
                if self.path == "/proxies":
                    body = json.dumps({"proxies": {"n1": {}, "n2": {}, "n3": {}}}).encode()
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path.startswith("/proxies/n1/delay"):
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"delay": 77}')
                elif self.path.startswith("/proxies/n2/delay"):
                    self.send_response(504)
                    self.end_headers()
                    self.wfile.write(b'{"message": "timeout"}')
                else:
                    self.send_response(503)
                    self.end_headers()
                    self.wfile.write(b'{"message": "connection refused"}')

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _CtrlHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            port = srv.server_address[1]
            nodes = [_make_node("n1", "N1"), _make_node("n2", "N2"), _make_node("n3", "N3")]
            results = health_check.check_nodes(nodes, core_api_port=port, timeout_ms=1000)
            self.assertEqual(results[0]["health"]["status"], "ok")
            self.assertEqual(results[0]["latency"], 77)
            self.assertEqual(results[0]["health"]["probe_type"], "core_api")
            self.assertEqual(results[1]["health"]["status"], "timeout")
            self.assertEqual(results[2]["health"]["status"], "error")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_build_sandbox_config_has_no_tun_and_loopback_ports(self) -> None:
        n1 = _make_node("s1", "S1")
        cfg = health_check.build_sandbox_config([n1["outbound"]], 18080, 19091)
        inbound_types = [ib["type"] for ib in cfg["inbounds"]]
        self.assertEqual(inbound_types, ["mixed"])
        self.assertNotIn("tun", inbound_types)
        self.assertEqual(cfg["inbounds"][0]["listen"], "127.0.0.1")
        self.assertEqual(cfg["experimental"]["clash_api"]["external_controller"], "127.0.0.1:19091")

    def test_tcp_fallback_mode_when_singbox_missing(self) -> None:
        os.environ.pop("SHLUZ_MOCK_PROBES", None)
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(4)
        open_port = listener.getsockname()[1]

        closed_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        closed_sock.bind(("127.0.0.1", 0))
        closed_port = closed_sock.getsockname()[1]
        closed_sock.close()

        try:
            nodes = [
                _make_node("open", "Open TCP", "127.0.0.1", open_port),
                _make_node("closed", "Closed TCP", "127.0.0.1", closed_port),
            ]
            # Force Mode 4 by pointing singbox_bin to a non-existent path
            missing_bin = self.tmp_dir / "nonexistent-sing-box"
            # Also ensure shutil.which("sing-box") isn't picked if passed explicit non-existent path
            results = health_check.check_nodes(nodes, singbox_bin=missing_bin, timeout_ms=1000)
            self.assertEqual(results[0]["health"]["status"], "ok")
            self.assertEqual(results[0]["health"]["probe_type"], "tcp")
            self.assertGreaterEqual(results[0]["latency"], 1)
            self.assertEqual(results[1]["health"]["status"], "error")
            self.assertFalse(results[1]["live"])
        finally:
            listener.close()

    def test_real_singbox_sandbox_isolates_invalid_outbound(self) -> None:
        os.environ.pop("SHLUZ_MOCK_PROBES", None)
        sb = WARP_DIR / "bin" / "sing-box"
        if not sb.is_file():
            self.skipTest("warp/bin/sing-box not present")
        bad_node = _make_node("bad-reality", "Bad Reality")
        bad_node["outbound"]["tls"] = {
            "enabled": True,
            "server_name": "example.com",
            "reality": {"enabled": True, "public_key": "invalid-short"},
        }
        res = health_check.check_nodes([bad_node], singbox_bin=sb, timeout_ms=1500)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["health"]["status"], "error")
        self.assertEqual(res[0]["health"]["probe_type"], "sandbox")

    def test_real_singbox_sandbox_duplicate_and_empty_tags_no_keyerror(self) -> None:
        os.environ.pop("SHLUZ_MOCK_PROBES", None)
        sb = WARP_DIR / "bin" / "sing-box"
        if not sb.is_file():
            self.skipTest("warp/bin/sing-box not present")
        bad1 = _make_node("dup-bad", "Dup Bad 1")
        bad1["outbound"]["tls"] = {
            "enabled": True,
            "server_name": "example.com",
            "reality": {"enabled": True, "public_key": "short"},
        }
        bad2 = _make_node("dup-bad", "Dup Bad 2")
        bad2["outbound"]["tls"] = dict(bad1["outbound"]["tls"])
        nodes = [
            {"tag": "", "name": "Empty1"},
            {"tag": "", "name": "Empty2"},
            bad1,
            bad2,
        ]
        res = health_check.check_nodes(nodes, singbox_bin=sb, timeout_ms=800)
        self.assertEqual(len(res), 4)
        self.assertTrue(all(r["health"]["status"] == "error" for r in res))


if __name__ == "__main__":
    unittest.main()
