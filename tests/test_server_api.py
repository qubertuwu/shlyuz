"""API and Controller integration tests for app/server.py (F2-F6, F12-F17, B2-B15)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import IsolatedEnvMixin, MockSubHTTPServer, ROOT_DIR, ServerClient

import run as core  # noqa: E402
import server  # noqa: E402
import subscriptions  # noqa: E402


class TestServerAPI(IsolatedEnvMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        notify_patcher = mock.patch.object(server.ShluzController, "notify", return_value=None)
        notify_patcher.start()
        self.addCleanup(notify_patcher.stop)
    def test_auth_and_static_token_injection(self) -> None:
        cli = ServerClient(demo=True)
        try:
            code, _ = cli.get("/api/state", auth=False)
            self.assertEqual(code, 401)

            code2, state = cli.get("/api/state", auth=True)
            self.assertEqual(code2, 200)
            self.assertEqual(state["app_name"], "Shluz")
            self.assertIn("core_api_port", state)
            self.assertNotIn("clash_port", state)
            self.assertIn("local_profiles_db", state["paths"])
            self.assertNotIn("throne_db", state["paths"])

            dist_index = ROOT_DIR / "app" / "ui" / "dist" / "index.html"
            if dist_index.is_file():
                code_html, html = cli.get("/", auth=False)
                self.assertEqual(code_html, 200)
                self.assertIn(f'<meta name="shluz-token" content="{cli.token}"', html)
        finally:
            cli.close()

    def test_json_body_limits_and_strict_settings_validation_b14(self) -> None:
        cli = ServerClient(demo=True)
        try:
            # Malformed Content-Length -> 400
            code, err = cli.request(
                "POST", "/api/settings", b"{}", headers={"Content-Length": "abc"}
            )
            self.assertEqual(code, 400)
            self.assertFalse(err["ok"])

            # Invalid JSON -> 400
            code2, _ = cli.request("POST", "/api/settings", b"{broken json")
            self.assertEqual(code2, 400)

            # Bool rejected for int max_tries -> 400
            code3, err3 = cli.post("/api/settings", {"max_tries": True})
            self.assertEqual(code3, 400)
            self.assertFalse(err3["ok"])

            # Valid settings + excluded_countries propagation
            code4, res4 = cli.post("/api/settings", {
                "max_tries": 12,
                "auto_connect": True,
                "auto_reset_quota": False,
                "excluded_countries": ["RU", "NL"],
            })
            self.assertEqual(code4, 200)
            self.assertTrue(res4["ok"])
            self.assertEqual(res4["settings"]["max_tries"], 12)
            self.assertTrue(res4["settings"]["auto_connect"])
            self.assertFalse(res4["settings"]["auto_reset_quota"])

            # Verify excluded_countries filters NL out of connect-fastest and demo /api/nodes
            _, fast_res = cli.post("/api/nodes/connect-fastest", {})
            self.assertTrue(fast_res["ok"])
            self.assertNotEqual(fast_res["tag"], "node-5900")  # node-5900 is NL, excluded!
            _, nodes_res = cli.get("/api/nodes")
            self.assertFalse(any(n["country"] == "NL" for n in nodes_res["nodes"]))

            # > 64 KiB subscription payload succeeds (limit 5 MiB)
            big_comment = "# " + ("A" * 75000) + "\n"
            raw_sub = big_comment + "vless://11111111-1111-1111-1111-111111111111@198.51.100.1:443?security=none#DE%20BigSub\n"
            code5, sub_res = cli.post("/api/subscriptions", {"name": "Big", "raw_content": raw_sub})
            self.assertEqual(code5, 200)
            self.assertTrue(sub_res["ok"])

            # > 5 MiB returns 413 (send via http.client to read 413 response cleanly before socket closes)
            import http.client
            import urllib.parse
            parsed_url = urllib.parse.urlsplit(cli.url)
            conn = http.client.HTTPConnection(parsed_url.hostname, parsed_url.port, timeout=5.0)
            try:
                conn.putrequest("POST", "/api/subscriptions")
                conn.putheader("Authorization", f"Bearer {cli.token}")
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", str(5 * 1024 * 1024 + 100))
                conn.endheaders()
                resp = conn.getresponse()
                self.assertEqual(resp.status, 413)
            finally:
                conn.close()
        finally:
            cli.close()

    def test_demo_node_rotate_from_warp_and_vless_b3(self) -> None:
        cli = ServerClient(demo=True)
        try:
            # Switch to warp mode first
            cli.post("/api/mode", {"mode": "warp"})
            _, st1 = cli.get("/api/state")
            self.assertEqual(st1["active_mode"], "warp")

            # Click specific node while in WARP mode -> atomic switch to vless + node-5900
            code, rot = cli.post("/api/rotate", {"nodeTag": "node-5900"})
            self.assertEqual(code, 200)
            self.assertTrue(rot["ok"])

            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                _, st = cli.get("/api/state")
                if not st["busy"] and st["status"] == "connected":
                    break
                time.sleep(0.05)
            self.assertEqual(st["mode"], "vless")
            self.assertEqual(st["active_mode"], "vless")
            self.assertEqual(st["active_tag"], "node-5900")
            self.assertEqual(st["exit"]["via"], "node-5900")
            self.assertEqual(st["settings"]["last_node_tag"], "node-5900")
        finally:
            cli.close()

    def test_subscription_crud_check_favorite_fastest_and_backup_live_controller(self) -> None:
        # Use real (non-demo) controller with isolated SHLUZ_DATA_DIR & local MockSubHTTPServer
        v1 = (
            "vless://11111111-1111-1111-1111-111111111111@198.51.100.10:443?security=none#DE%20Alpha\n"
            "vless://22222222-2222-2222-2222-222222222222@198.51.100.11:443?security=none#NL%20Offline\n"
        ).encode("utf-8")
        srv = MockSubHTTPServer({"/sub": (200, {"profile-title": "LiveTestPool"}, v1)})
        cli = ServerClient(demo=False)
        try:
            # 1. Add subscription via URL
            code, add_res = cli.post("/api/subscriptions", {"url": srv.url("/sub")})
            self.assertEqual(code, 200)
            sub_id = add_res["subscription"]["id"]
            self.assertEqual(add_res["added_nodes"], 2)

            # 2. Check nodes (uses SHLUZ_MOCK_PROBES=1)
            code_chk, chk_res = cli.post("/api/nodes/check", {"sub_id": sub_id})
            self.assertEqual(code_chk, 200)
            self.assertTrue(chk_res["ok"])
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                _, st = cli.get("/api/state")
                if not st["busy"]:
                    break
                time.sleep(0.05)

            _, nodes_res = cli.get("/api/nodes")
            self.assertEqual(nodes_res["total"], 2)  # Offline node retained!
            by_name = {n["name"]: n for n in nodes_res["nodes"]}
            self.assertTrue(by_name["DE Alpha"]["live"])
            self.assertFalse(by_name["NL Offline"]["live"])
            self.assertEqual(by_name["NL Offline"]["health"]["status"], "timeout")

            alpha_tag = by_name["DE Alpha"]["tag"]

            # 3. Toggle favorite
            code_fav, fav_res = cli.post(f"/api/nodes/{alpha_tag}/favorite", {})
            self.assertEqual(code_fav, 200)
            self.assertTrue(fav_res["favorite"])

            # 4. PATCH disable subscription -> nodes hidden; re-enable -> visible
            code_p, patch_res = cli.patch(f"/api/subscriptions/{sub_id}", {"enabled": False, "name": "RenamedPool"})
            self.assertEqual(code_p, 200)
            self.assertEqual(patch_res["subscription"]["name"], "RenamedPool")
            _, nodes_disabled = cli.get("/api/nodes")
            self.assertEqual(nodes_disabled["total"], 0)
            cli.patch(f"/api/subscriptions/{sub_id}", {"enabled": True})

            # 5. Refresh single & refresh-all
            code_ref, _ = cli.post(f"/api/subscriptions/{sub_id}/refresh", {})
            self.assertEqual(code_ref, 200)
            code_ra, ra_res = cli.post("/api/subscriptions/refresh-all", {})
            self.assertEqual(code_ra, 200)
            self.assertEqual(ra_res["updated"], 1)

            # 6. Export & Import backup round-trip
            code_exp, bundle = cli.get("/api/backup/export")
            self.assertEqual(code_exp, 200)
            self.assertEqual(bundle["version"], 1)
            self.assertEqual(len(bundle["subscriptions"]), 1)

            # 7. Delete subscription
            code_del, del_res = cli.delete(f"/api/subscriptions/{sub_id}")
            self.assertEqual(code_del, 200)
            self.assertEqual(del_res["deleted_nodes"], 2)

            # Restore via backup import
            code_imp, imp_res = cli.post("/api/backup/import", bundle)
            self.assertEqual(code_imp, 200)
            self.assertTrue(imp_res["ok"])
            _, subs_after = cli.get("/api/subscriptions")
            self.assertEqual(len(subs_after["subscriptions"]), 1)

            # Persistence across controller restart
            ctrl2 = server.ShluzController(demo=False)
            try:
                self.assertEqual(len(ctrl2.get_subscriptions()["subscriptions"]), 1)
                self.assertIn(alpha_tag, ctrl2.settings["favorite_tags"])
            finally:
                ctrl2.shutdown()
        finally:
            cli.close()
            srv.close()

    def test_connect_fastest_picks_lowest_latency_node(self) -> None:
        cli = ServerClient(demo=True)
        try:
            code, res = cli.post("/api/nodes/connect-fastest", {})
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            self.assertEqual(res["tag"], "node-5900")  # 87ms < 94ms < 114ms < 126ms
        finally:
            cli.close()

    def test_live_rotator_b2_b3_b4_b10_and_pkexec_b5(self) -> None:
        ctrl = server.ShluzController(demo=False)
        try:
            # B5: pkexec command passes SHLUZ_DATA_DIR
            with mock.patch("os.geteuid", return_value=1000):
                mode_res = ctrl.action_mode(tun=True)
                self.assertFalse(mode_res["ok"])
                self.assertTrue(mode_res["requires_pkexec"])
                self.assertIn("SHLUZ_DATA_DIR=", mode_res["command"])

            # Add one raw subscription node
            ctrl.action_add_subscription(
                name="Test",
                raw_content="vless://11111111-1111-1111-1111-111111111111@198.51.100.55:443?security=none#DE%20Live",
            )
            tag = ctrl.get_nodes()["nodes"][0]["tag"]

            # B2 & B3: action_rotate(node_tag=...) when active_mode == "vless" and sing-box running
            fake_rot = mock.MagicMock()
            fake_rot.active_mode = "vless"
            fake_rot.requested_mode = "vless"
            fake_rot.last_quota = ("capacity", "busy")
            fake_rot.pm.procs = {"sing-box": mock.MagicMock()}
            fake_rot.vless_entries = [{"tag": tag, "name": "DE Live", "outbound": {"tag": tag}}]
            fake_rot.cli_bin = None
            fake_rot.app_bin = None
            fake_rot.use_tun = False
            ctrl.rotator = fake_rot
            ctrl.mode = "vless"
            ctrl.active_mode = "vless"

            exit_obj = core.ExitInfo(ip="198.51.100.55", block="198.51.100.55", colo="FRA", loc="DE", warp="off", via=tag)
            with (
                mock.patch.object(core, "core_api_request", return_value=(204, "")) as api_mock,
                mock.patch.object(core, "drop_connections"),
                mock.patch.object(core, "get_exit_info", return_value=exit_obj),
                mock.patch.object(core, "measure_rtt_ms", return_value=42),
            ):
                ctrl.action_rotate(node_tag=tag)
                deadline = time.monotonic() + 3.0
                while ctrl.busy and time.monotonic() < deadline:
                    time.sleep(0.02)

                # Verify lowercase /proxies/proxy (B2)
                api_mock.assert_called_with("PUT", "/proxies/proxy", {"name": tag}, timeout=3.0)
                self.assertEqual(ctrl.status, "connected")
                self.assertEqual(ctrl.quota["status"], "capacity")  # B4

            # B4: all 5 test_quota() states in action_check()
            for q_state, exp_status in (
                ("quota", "quota-exhausted"),
                ("abuse", "quota-exhausted"),
                ("error", "error"),
                ("capacity", "connected"),
                ("ok", "connected"),
            ):
                with (
                    mock.patch.object(core, "test_quota", return_value=(q_state, f"detail-{q_state}")),
                    mock.patch.object(core, "measure_rtt_ms", return_value=42),
                ):
                    ctrl.action_check()
                    deadline = time.monotonic() + 3.0
                    while ctrl.busy and time.monotonic() < deadline:
                        time.sleep(0.02)
                    self.assertEqual(ctrl.status, exp_status, f"Failed for q_state={q_state}")
                    self.assertEqual(ctrl.quota["status"], q_state)

            # B10: auto mode resets active_mode to warp on stop and reconnect
            ctrl.mode = "auto"
            ctrl.active_mode = "vless"
            ctrl.action_stop()
            self.assertEqual(ctrl.active_mode, "warp")
            self.assertEqual(fake_rot.active_mode, "warp")
        finally:
            ctrl.shutdown()

    def test_sse_burst_does_not_silently_drop_subscriber_b8(self) -> None:
        cli = ServerClient(demo=True)
        try:
            resp = cli.open_sse(use_query_token=True)
            try:
                # Read retry + initial events
                first_chunk = resp.read1(1024).decode("utf-8", errors="ignore")
                self.assertIn("retry: 2000", first_chunk)

                # Burst > 300 events (exceeds Queue maxsize=256)
                ctrl = cli.httpd.controller
                for i in range(320):
                    ctrl._broadcast("log", {"ts": "00:00:00", "tag": "[burst]", "text": f"msg-{i}", "tone": "muted"})

                # Subscriber must remain in _subscribers (not silently evicted!)
                with ctrl._lock:
                    self.assertGreaterEqual(len(ctrl._subscribers), 1)
            finally:
                resp.close()
        finally:
            cli.close()

    def test_bounded_log_tail_b13(self) -> None:
        ctrl = server.ShluzController(demo=False)
        try:
            logs_dir = self.data_dir / "logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            rot_log = logs_dir / "rotator.log"
            # Write > 300 KiB log (> 256 KiB tail window)
            lines = [f"[00:00:00] line-{i:06d} " + ("x" * 60) for i in range(5000)]
            rot_log.write_text("\n".join(lines) + "\n", encoding="utf-8")

            res = ctrl.get_log_stream("rotator", lines=25)
            self.assertEqual(len(res["lines"]), 25)
            self.assertIn("line-004999", res["lines"][-1])

            # Clamp > 1000
            res_clamped = ctrl.get_log_stream("rotator", lines=99999)
            self.assertLessEqual(len(res_clamped["lines"]), 1000)

            # Traversal stream normalized on direct call
            norm = ctrl.get_log_stream("../../etc/passwd", lines=10)
            self.assertEqual(norm["stream"], "rotator")
            self.assertNotIn("etc/passwd", norm["path"])
        finally:
            ctrl.shutdown()

    def test_input_validation_subscriptions_rotate_nodes_check_and_logs(self) -> None:
        cli = ServerClient(demo=True)
        try:
            # Non-string fields on POST /api/subscriptions -> 400 (no socket drop)
            for bad_body in (
                {"url": 123},
                {"name": ["bad"], "raw_content": "vless://u@1.1.1.1:443?security=none#OK"},
                {"raw_content": {"not": "str"}},
                {"raw_content": "vless://u@1.1.1.1:443?security=none#OK", "check_health": "yes"},
            ):
                code, res = cli.post("/api/subscriptions", bad_body)
                self.assertEqual(code, 400, f"Expected 400 for {bad_body}, got {code}: {res}")
                self.assertFalse(res["ok"])

            # POST /api/nodes/check with tags: [] checks 0 nodes
            code_chk, res_chk = cli.post("/api/nodes/check", {"tags": []})
            self.assertEqual(code_chk, 200)
            self.assertTrue(res_chk["ok"])
            self.assertFalse(res_chk["busy"])
            self.assertEqual(res_chk["checked_count"], 0)

            # POST /api/rotate with non-string nodeTag -> 400
            code_rot_bad, res_rot_bad = cli.post("/api/rotate", {"nodeTag": 123})
            self.assertEqual(code_rot_bad, 400)
            self.assertFalse(res_rot_bad["ok"])

            # POST /api/rotate with unknown nodeTag preserves configured mode ("auto")
            cli.post("/api/mode", {"mode": "auto"})
            code_unk, _ = cli.post("/api/rotate", {"nodeTag": "unknown-nonexistent-tag"})
            self.assertEqual(code_unk, 200)
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                _, st = cli.get("/api/state")
                if not st["busy"]:
                    break
                time.sleep(0.03)
            self.assertEqual(st["mode"], "auto")
            self.assertEqual(st["status"], "error")

            # GET /api/logs?stream=../../etc/passwd -> 400 and no traversal echo
            code_log, res_log = cli.get("/api/logs?stream=../../etc/passwd")
            self.assertEqual(code_log, 400)
            self.assertNotIn("etc/passwd", json.dumps(res_log))
        finally:
            cli.close()

    def test_sse_overflow_sentinel_closes_socket_cleanly_b8(self) -> None:
        cli = ServerClient(demo=True)
        try:
            resp = cli.open_sse(use_query_token=True)
            try:
                # Drain initial retry + 4 initial events (state, metrics, nodes, subscriptions)
                buf = ""
                deadline = time.monotonic() + 2.0
                while "event: subscriptions\n" not in buf and time.monotonic() < deadline:
                    chunk = resp.read1(4096).decode("utf-8", errors="ignore")
                    if not chunk:
                        break
                    buf += chunk
                self.assertIn("retry: 2000", buf)
                self.assertIn("event: subscriptions\n", buf)

                # Push None sentinel directly to simulate queue overflow eviction
                ctrl = cli.httpd.controller
                with ctrl._lock:
                    subs = list(ctrl._subscribers)
                self.assertGreaterEqual(len(subs), 1)
                for q in subs:
                    q.put_nowait(None)

                t0 = time.monotonic()
                rest = resp.read()
                elapsed = time.monotonic() - t0
                self.assertEqual(rest, b"")
                self.assertLess(elapsed, 2.0)
            finally:
                resp.close()
        finally:
            cli.close()

    def test_nonblocking_nodes_during_slow_subscription_refresh(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        gate = threading.Event()
        payload = b"vless://11111111-1111-1111-1111-111111111111@198.51.100.20:443?security=none#DE%20Slow\n"

        class _SlowHandler(BaseHTTPRequestHandler):
            serve_slow = False

            def log_message(self, fmt: str, *args) -> None:
                return

            def do_GET(self) -> None:
                if _SlowHandler.serve_slow:
                    gate.wait(timeout=4.0)
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _SlowHandler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        sub_url = f"http://127.0.0.1:{httpd.server_address[1]}/feed"
        cli = ServerClient(demo=False)
        try:
            code, add_res = cli.post("/api/subscriptions", {"name": "SlowRefresh", "url": sub_url})
            self.assertEqual(code, 200)
            sub_id = add_res["subscription"]["id"]

            _SlowHandler.serve_slow = True
            ref_holder: dict[str, tuple[int, object]] = {}

            def _do_refresh() -> None:
                ref_holder["res"] = cli.post(f"/api/subscriptions/{sub_id}/refresh", {})

            t = threading.Thread(target=_do_refresh, daemon=True)
            t.start()
            time.sleep(0.15)

            t0 = time.monotonic()
            code_nodes, nodes_res = cli.get("/api/nodes")
            elapsed = time.monotonic() - t0
            self.assertEqual(code_nodes, 200)
            self.assertEqual(nodes_res["total"], 1)
            self.assertLess(elapsed, 0.5)

            gate.set()
            t.join(timeout=4.0)
            self.assertEqual(ref_holder["res"][0], 200)
        finally:
            gate.set()
            cli.close()
            httpd.shutdown()
            httpd.server_close()

    def test_concurrent_25_favorites_preserve_all_settings_and_cache_b9(self) -> None:
        raw_lines = "\n".join(
            f"vless://11111111-1111-1111-1111-{i:012d}@198.51.100.{(i % 200) + 1}:443?security=none#DE%20Node{i}"
            for i in range(25)
        )
        cli = ServerClient(demo=False)
        try:
            code, add_res = cli.post("/api/subscriptions", {"name": "BurstFavs", "raw_content": raw_lines})
            self.assertEqual(code, 200)
            self.assertEqual(add_res["added_nodes"], 25)
            _, nodes_res = cli.get("/api/nodes")
            tags = [n["tag"] for n in nodes_res["nodes"]]
            self.assertEqual(len(tags), 25)

            barrier = threading.Barrier(25)
            results: list[tuple[int, object]] = []
            res_lock = threading.Lock()

            def _toggle(tag: str) -> None:
                barrier.wait(timeout=4.0)
                c, p = cli.post(f"/api/nodes/{tag}/favorite", {"favorite": True})
                with res_lock:
                    results.append((c, p))

            threads = [threading.Thread(target=_toggle, args=(t,)) for t in tags]
            for th in threads:
                th.start()
            for th in threads:
                th.join(timeout=6.0)

            self.assertEqual(len(results), 25)
            self.assertTrue(all(c == 200 and p.get("favorite") is True for c, p in results))
            _, st = cli.get("/api/state")
            self.assertEqual(len(st["settings"]["favorite_tags"]), 25)
            cached = subscriptions.load_nodes_cache()
            self.assertEqual(sum(1 for n in cached if n.get("favorite")), 25)
        finally:
            cli.close()

    def test_live_auto_reset_calls_startup_after_error_and_unknown_tag_preserves_mode_b3_b10(self) -> None:
        cli = ServerClient(demo=False)
        try:
            ctrl = cli.httpd.controller
            fake_rot = mock.MagicMock()
            fake_rot.active_mode = "vless"
            fake_rot.requested_mode = "auto"
            fake_rot.last_quota = ("ok", "200 OK")
            fake_rot.pm.procs = {"sing-box": mock.MagicMock()}
            fake_rot.vless_entries = []
            fake_rot.cli_bin = None
            fake_rot.app_bin = None
            fake_rot.use_tun = False
            fake_rot.startup.return_value = core.ExitInfo(
                ip="2a09::1", block="2a09::1", colo="AMS", loc="NL", warp="on", via="direct"
            )
            ctrl.rotator = fake_rot
            ctrl.mode = "auto"
            ctrl.active_mode = "vless"
            ctrl.started_at = time.time() - 10

            with mock.patch.object(core, "measure_rtt_ms", return_value=42):
                # Unknown nodeTag in live mode must NOT corrupt ctrl.mode ("auto")
                code_unk, _ = cli.post("/api/rotate", {"nodeTag": "nonexistent-live-tag"})
                self.assertEqual(code_unk, 200)
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    _, st = cli.get("/api/state")
                    if not st["busy"]:
                        break
                    time.sleep(0.03)
                self.assertEqual(st["mode"], "auto")
                self.assertEqual(st["status"], "error")

                # B10: Rotate after error in auto mode with sing-box still in pm.procs MUST call startup()
                code_rot, _ = cli.post("/api/rotate", {})
                self.assertEqual(code_rot, 200)
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    _, st = cli.get("/api/state")
                    if not st["busy"]:
                        break
                    time.sleep(0.03)
            fake_rot.startup.assert_called_once()
            fake_rot.rotate_until_quota.assert_not_called()
            self.assertEqual(st["status"], "connected")

            # action_mode() while running & busy returns busy without mutating mode
            ctrl.busy = True
            mode_busy = ctrl.action_mode(new_mode="vless")
            self.assertEqual(mode_busy, {"ok": False, "busy": True})
            self.assertEqual(ctrl.mode, "auto")
            ctrl.busy = False
        finally:
            cli.close()

    def test_live_action_check_nodes_emits_checking_status_in_sse(self) -> None:
        cli = ServerClient(demo=False)
        try:
            cli.post(
                "/api/subscriptions",
                {"name": "ChkSSE", "raw_content": "vless://11111111-1111-1111-1111-111111111111@198.51.100.99:443?security=none#DE%20SSE"},
            )
            q = cli.httpd.controller.subscribe()
            try:
                gate = threading.Event()

                def _slow_check(nodes, **_kwargs):
                    gate.wait(timeout=3.0)
                    return [
                        {
                            "tag": nodes[0]["tag"],
                            "health": {"status": "ok", "latency_ms": 50, "checked_at": "2026-12-13T10:00:00Z", "error": "", "probe_type": "mock"},
                            "latency": 50,
                            "live": True,
                        }
                    ]

                with mock.patch.object(server.health_check, "check_nodes", side_effect=_slow_check):
                    code, res = cli.post("/api/nodes/check", {})
                    self.assertEqual(code, 200)
                    self.assertTrue(res["ok"])

                    saw_checking = False
                    deadline = time.monotonic() + 2.0
                    while time.monotonic() < deadline:
                        try:
                            msg = q.get(timeout=0.2)
                        except queue.Empty:
                            continue
                        if msg and msg.startswith("event: nodes\n") and '"status": "checking"' in msg:
                            saw_checking = True
                            break
                    gate.set()
                    self.assertTrue(saw_checking, "Expected SSE 'nodes' event with status='checking' during probe")
                    while cli.httpd.controller.busy:
                        time.sleep(0.02)
            finally:
                cli.httpd.controller.unsubscribe(q)
        finally:
            cli.close()


    def test_new_settings_validation_and_entries_cache(self) -> None:
        cli = ServerClient(demo=True)
        try:
            code, res = cli.post("/api/settings", {
                "max_nodes": 500,
                "auto_refresh_hops": False,
                "hop_refresh_minutes": 60,
                "quota_recheck_minutes": 30,
            })
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            self.assertEqual(res["settings"]["max_nodes"], 500)
            self.assertFalse(res["settings"]["auto_refresh_hops"])
            self.assertEqual(res["settings"]["hop_refresh_minutes"], 60)
            self.assertEqual(res["settings"]["quota_recheck_minutes"], 30)

            for bad in (
                {"max_nodes": 50},
                {"max_nodes": True},
                {"hop_refresh_minutes": 5},
                {"quota_recheck_minutes": 2000},
                {"auto_refresh_hops": "yes"},
            ):
                code_b, err = cli.post("/api/settings", bad)
                self.assertEqual(code_b, 400, bad)
                self.assertFalse(err["ok"])
                self.assertIn("error", err)
        finally:
            cli.close()

        ctrl = server.ShluzController(demo=False)
        try:
            with mock.patch.object(ctrl, "_build_combined_entries", return_value=[]) as build_mock:
                ctrl._load_combined_entries()
                ctrl._load_combined_entries()
                self.assertEqual(build_mock.call_count, 1)
                ctrl._invalidate_entries_cache()
                ctrl._load_combined_entries()
                self.assertEqual(build_mock.call_count, 2)
                ctrl.settings["max_nodes"] = 600
                ctrl._load_combined_entries()
                self.assertEqual(build_mock.call_count, 3)
        finally:
            ctrl.shutdown()

    def test_hops_check_and_refresh_all_endpoints(self) -> None:
        cli = ServerClient(demo=True)
        try:
            ctrl = cli.httpd.controller
            ctrl.exit_info["via"] = "http://20.235.56.94:8080"
            fake_socket = mock.MagicMock()
            fake_socket.create_connection.side_effect = OSError("refused")
            with mock.patch.object(server, "socket", fake_socket):
                code, res = cli.post("/api/hops/check", {})
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            self.assertEqual(res["total"], 2)
            self.assertEqual(res["alive"], 1)
            current = next(h for h in res["hops"] if h["endpoint"] == "20.235.56.94:8080")
            self.assertTrue(current["ok"])
            self.assertEqual(current["note"], "используется сейчас")
        finally:
            cli.close()

        cli = ServerClient(demo=False)
        try:
            ctrl = cli.httpd.controller
            code_empty, empty = cli.post("/api/hops/check", {})
            self.assertEqual(code_empty, 200)
            self.assertFalse(empty["ok"])
            self.assertEqual(empty["error"], "Список хопов пуст")

            fake_rot = mock.MagicMock()
            fake_rot.refresh_hops.return_value = True
            checked: list[int] = []
            with (
                mock.patch.object(ctrl, "_ensure_rotator", return_value=fake_rot),
                mock.patch.object(
                    ctrl, "action_hops_check",
                    side_effect=lambda: checked.append(1) or {"ok": True},
                ),
            ):
                code, res = cli.post("/api/hops/refresh-all", {})
                self.assertEqual(code, 200)
                self.assertTrue(res["ok"])
                self.assertFalse(res["busy"])
                deadline = time.monotonic() + 2.0
                while ctrl.busy and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertFalse(ctrl.busy)
                fake_rot.refresh_hops.assert_called_once()
                self.assertEqual(len(checked), 1)
        finally:
            cli.close()


if __name__ == "__main__":
    unittest.main()
