"""Unit tests for warp/scripts/subscriptions.py (F12, F15, B7)."""

from __future__ import annotations

import base64
import builtins
import json
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import IsolatedEnvMixin, MockSubHTTPServer

import subscriptions  # noqa: E402

VALID_PUBKEY = base64.urlsafe_b64encode(b"K" * 32).decode("ascii").rstrip("=")
SHORT_PUBKEY = base64.urlsafe_b64encode(b"S" * 16).decode("ascii").rstrip("=")
SS2022_KEY_16 = base64.b64encode(b"1" * 16).decode("ascii")
SS2022_KEY_BAD = base64.b64encode(b"1" * 10).decode("ascii")


class TestSubscriptions(IsolatedEnvMixin, unittest.TestCase):
    def test_parse_base64_urlsafe_unpadded_multi_proto(self) -> None:
        vmess_obj = {
            "v": "2",
            "ps": "🇫🇮 Helsinki VMess",
            "add": "198.51.100.20",
            "port": "443",
            "id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            "aid": "0",
            "scy": "auto",
            "net": "ws",
            "host": "ws.example.com",
            "path": "/vm",
            "tls": "tls",
            "sni": "ws.example.com",
        }
        vmess_b64 = base64.urlsafe_b64encode(json.dumps(vmess_obj).encode()).decode().rstrip("=")
        ss_cred = base64.urlsafe_b64encode(b"aes-256-gcm:my-pass").decode().rstrip("=")
        uris = "\n".join([
            f"vless://11111111-1111-1111-1111-111111111111@91.215.43.114:443?security=reality&pbk={VALID_PUBKEY}&sni=dl.example.com&fp=chrome#🇳🇱 Amsterdam Edge",
            "trojan://trpass@38.17.65.235:443?sni=tr.example.com&type=grpc&serviceName=grpcSvc#DE Frankfurt Trojan",
            f"vmess://{vmess_b64}",
            f"ss://{ss_cred}@45.142.212.19:8388?plugin=obfs-local%3Bobfs%3Dtls#JP Tokyo SS",
            "hy2://hy2pass@[2001:db8::1]:443?sni=hy2.example.com&obfs=salamander&obfs-password=sal#SG Singapore Hy2",
            "hysteria://158.101.158.101:36712?auth=hyauth&upmbps=50&downmbps=150&peer=hy1.example.com#GB London Hy1",
        ])
        # URL-safe unpadded base64 payload
        payload = base64.urlsafe_b64encode(uris.encode("utf-8")).decode("ascii").rstrip("=")
        nodes = subscriptions.parse_subscription_payload(payload, "sub_12345678", sub_name="MultiPool")
        self.assertEqual(len(nodes), 6)
        types = [n["type"] for n in nodes]
        self.assertEqual(types, ["vless", "trojan", "vmess", "shadowsocks", "hysteria2", "hysteria"])
        self.assertEqual([n["country"] for n in nodes], ["NL", "DE", "FI", "JP", "SG", "GB"])
        self.assertTrue(all(n["tag"].startswith("sub-") for n in nodes))
        self.assertEqual(nodes[4]["server"], "2001:db8::1")

    def test_validation_drops_invalid_reality_ss2022_and_xhttp(self) -> None:
        lines = "\n".join([
            f"vless://u1@1.1.1.1:443?security=reality&pbk={SHORT_PUBKEY}&sni=a.com#BadPubkey",
            "vless://u2@1.1.1.2:443?type=xhttp&security=none#BadTransport",
            f"ss://{base64.b64encode(f'2022-blake3-aes-128-gcm:{SS2022_KEY_BAD}'.encode()).decode()}@1.1.1.3:8388#BadSS2022",
            f"ss://{base64.b64encode(f'2022-blake3-aes-128-gcm:{SS2022_KEY_16}'.encode()).decode()}@1.1.1.4:8388#US GoodSS2022",
            f"vless://u3@1.1.1.5:443?security=reality&pbk={VALID_PUBKEY}&sni=ok.com#DE Valid",
        ])
        nodes = subscriptions.parse_subscription_payload(lines, "sub_val")
        self.assertEqual(len(nodes), 2)
        self.assertEqual([n["name"] for n in nodes], ["US GoodSS2022", "DE Valid"])

    def test_parse_json_singbox_and_legacy_formats(self) -> None:
        sb_json = json.dumps({
            "outbounds": [
                {"type": "vless", "tag": "orig", "server": "10.0.0.1", "server_port": 443, "uuid": "u1"},
                {
                    "protocol": "vless",
                    "name": "FR Paris Legacy",
                    "settings": {"address": "10.0.0.2", "port": 443, "id": "u2"},
                    "streamSettings": {"network": "ws", "security": "tls", "tlsSettings": {"serverName": "fr.example.com"}, "wsSettings": {"path": "/ws"}},
                },
            ]
        })
        nodes = subscriptions.parse_subscription_payload(sb_json, "sub_json")
        self.assertEqual(len(nodes), 2)
        self.assertEqual(nodes[1]["country"], "FR")
        self.assertEqual(nodes[1]["outbound"]["transport"], {"type": "ws", "path": "/ws"})

    def test_pure_stdlib_clash_yaml_parser_block_and_flow(self) -> None:
        yaml_text = """
port: 7890
proxies:
  - { name: "US-Flow", type: vless, server: 1.2.3.4, port: 443, uuid: "11111111-1111-1111-1111-111111111111", tls: true, servername: "us.example.com", reality-opts: { public-key: "%s", short-id: "12ab" }, client-fingerprint: chrome } # inline comment
  - name: "DE-Block"
    type: trojan
    server: 5.6.7.8
    port: 443
    password: "pw"
    sni: "de.example.com"
    network: ws
    alpn:
      - h2
      - http/1.1
    ws-opts:
      path: "/chat"
      headers:
        Host: "cdn.de.example.com"
  - name: "RU-Excluded"
    type: vless
    server: 9.9.9.9
    port: 443
    uuid: "22222222-2222-2222-2222-222222222222"
proxy-groups:
  - name: auto
""" % VALID_PUBKEY

        proxies = subscriptions.parse_clash_yaml_proxies(yaml_text)
        self.assertEqual(len(proxies), 3)
        self.assertEqual(proxies[0]["name"], "US-Flow")
        self.assertEqual(proxies[0]["reality-opts"]["short-id"], "12ab")
        self.assertEqual(proxies[1]["ws-opts"]["headers"]["Host"], "cdn.de.example.com")
        self.assertEqual(proxies[1]["alpn"], ["h2", "http/1.1"])

        nodes = subscriptions.parse_subscription_payload(
            yaml_text, "sub_yaml", excluded_countries=["RU"]
        )
        self.assertEqual([n["name"] for n in nodes], ["US-Flow", "DE-Block"])
        self.assertEqual(nodes[0]["country"], "US")
        self.assertEqual(nodes[1]["outbound"]["transport"]["headers"]["Host"], "cdn.de.example.com")

    def test_fetch_subscription_headers_limits_and_scheme_guard(self) -> None:
        title_b64 = "base64:" + base64.b64encode("Мой Провайдер".encode("utf-8")).decode("ascii")
        body = b"vless://u1@1.2.3.4:443?security=none#DE%20Node\n"
        big_body = b"x" * (5 * 1024 * 1024 + 64)
        srv = MockSubHTTPServer({
            "/sub": (
                200,
                {
                    "subscription-userinfo": "upload=100; download=200; total=1000; expire=1800000000",
                    "profile-title": title_b64,
                    "profile-update-interval": "6",
                },
                body,
            ),
            "/disp": (
                200,
                {"Content-Disposition": "attachment; filename=\"EuropePool.yaml\""},
                body,
            ),
            "/oversize": (200, {}, big_body),
        })
        try:
            res = subscriptions.fetch_subscription(srv.url("/sub"))
            self.assertEqual(res.title, "Мой Провайдер")
            self.assertEqual(res.traffic, {"upload": 100, "download": 200, "total": 1000, "expire": 1800000000})
            self.assertEqual(res.update_interval_hours, 6)
            self.assertEqual(srv.requests[0]["user_agent"], "Shluz/2.0")

            res_disp = subscriptions.fetch_subscription(srv.url("/disp"))
            self.assertEqual(res_disp.title, "EuropePool")

            with self.assertRaises(ValueError):
                subscriptions.fetch_subscription(srv.url("/oversize"))
            with self.assertRaises(ValueError):
                subscriptions.fetch_subscription("file:///etc/passwd")
        finally:
            srv.close()

    def test_store_crud_preserves_favorite_and_health_on_refresh(self) -> None:
        v1 = "vless://11111111-1111-1111-1111-111111111111@1.2.3.4:443?security=none#DE Alpha\n"
        v2 = (
            "vless://22222222-2222-2222-2222-222222222222@5.6.7.8:443?security=none#NL Beta\n"
            + v1
        )
        state = {"payload": v1.encode("utf-8")}
        srv = MockSubHTTPServer({
            "/feed": (200, {"profile-title": "TestPool"}, v1.encode("utf-8")),
        })
        try:
            sub, nodes = subscriptions.add_subscription(url=srv.url("/feed"))
            self.assertEqual(len(nodes), 1)
            alpha_tag = nodes[0]["tag"]

            # Mark favorite & health in nodes_cache
            cached = subscriptions.load_nodes_cache()
            cached[0]["favorite"] = True
            cached[0]["health"] = {"status": "ok", "latency_ms": 42, "checked_at": "2026-12-13T09:00:00Z", "error": ""}
            cached[0]["latency"] = 42
            cached[0]["live"] = True
            subscriptions.save_nodes_cache(cached)

            # Update server feed (reordered + added Beta) and refresh
            srv.routes["/feed"] = (200, {"profile-title": "TestPool"}, v2.encode("utf-8"))
            _, count = subscriptions.refresh_subscription(sub["id"])
            self.assertEqual(count, 2)

            after = subscriptions.get_all_nodes()
            alpha = next(n for n in after if n["tag"] == alpha_tag)
            self.assertTrue(alpha["favorite"])
            self.assertEqual(alpha["latency"], 42)
            self.assertTrue(alpha["live"])

            deleted = subscriptions.delete_subscription(sub["id"])
            self.assertEqual(deleted, 2)
            self.assertEqual(subscriptions.get_all_nodes(), [])
        finally:
            srv.close()

    def test_malformed_unclosed_ipv6_uris_do_not_crash_valid_nodes(self) -> None:
        mixed = "\n".join([
            "vless://11111111-1111-1111-1111-111111111111@ok.example:443?security=tls#DE%20OK",
            "vless://22222222-2222-2222-2222-222222222222@[::1:443?security=tls#BadVless",
            "trojan://pw@[::1:443#BadTrojan",
            "vmess://33333333-3333-3333-3333-333333333333@[::1:443?a=1#BadVmess",
            "ss://YWVzLTEyOC1nY206cHc=@[::1:443#BadSS",
            "hy2://pw@[::1:443#BadHy2",
            "hysteria://[::1:443?auth=pw#BadHy1",
        ])
        nodes = subscriptions.parse_subscription_payload(mixed, "sub_badv6")
        self.assertEqual(len(nodes), 1)
        self.assertEqual(nodes[0]["server"], "ok.example")

    def test_pure_stdlib_multiline_clash_yaml_flow_list(self) -> None:
        ml_yaml = (
            "proxies: [\n"
            '  {name: "FlowML1", type: vless, server: 8.8.8.8, port: 443, uuid: "66666666-6666-6666-6666-666666666666", tls: true},\n'
            '  {name: "FlowML2", type: trojan, server: 1.1.1.1, port: 443, password: "pw", sni: "s.example.com"}\n'
            "]\n"
        )
        orig_import = builtins.__import__

        def _block_yaml(name: str, *args, **kwargs):
            if name == "yaml":
                raise ImportError("yaml blocked")
            return orig_import(name, *args, **kwargs)

        builtins.__import__ = _block_yaml  # type: ignore[assignment]
        try:
            proxies = subscriptions.parse_clash_yaml_proxies(ml_yaml)
            self.assertEqual(len(proxies), 2)
            nodes = subscriptions.parse_subscription_payload(ml_yaml, "sub_ml_flow")
            self.assertEqual([n["server"] for n in nodes], ["8.8.8.8", "1.1.1.1"])
        finally:
            builtins.__import__ = orig_import

    def test_concurrent_set_node_favorite_no_lost_updates(self) -> None:
        lines = "\n".join(
            f"vless://11111111-1111-1111-1111-{i:012d}@198.51.100.{(i % 200) + 1}:443?security=none#DE%20N{i}"
            for i in range(15)
        )
        _, nodes = subscriptions.add_subscription(name="FavConc", raw_content=lines)
        tags = [n["tag"] for n in nodes]
        barrier = threading.Barrier(len(tags))
        errs: list[Exception] = []

        def _worker(t: str) -> None:
            try:
                barrier.wait(timeout=3.0)
                subscriptions.set_node_favorite(t, True)
            except Exception as exc:
                errs.append(exc)

        threads = [threading.Thread(target=_worker, args=(t,)) for t in tags]
        for th in threads:
            th.start()
        for th in threads:
            th.join(timeout=5.0)
        self.assertEqual(errs, [])
        cached = subscriptions.load_nodes_cache()
        self.assertEqual(sum(1 for n in cached if n.get("favorite")), len(tags))


if __name__ == "__main__":
    unittest.main()
