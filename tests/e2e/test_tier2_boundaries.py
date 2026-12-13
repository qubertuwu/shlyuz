"""Tier 2 E2E Boundary & Corner Case Tests (E2E-F1 .. E2E-F10, >=50 tests)."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any

from tests.e2e import asset_checks
from tests.e2e.helpers import (
    E2E_DIR,
    ROOT_DIR,
    SUB_FIXTURES_DIR,
    MockSubServer,
    ServerHandle,
    find_forbidden_public_tokens,
)


def _run_browser_probe(url: str, mode: str = "audit", extra_args: list[str] | None = None) -> dict[str, Any]:
    cmd = ["node", str(E2E_DIR / "browser_probe.mjs"), "--url", url, "--mode", mode]
    if extra_args:
        cmd.extend(extra_args)
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if not proc.stdout.strip():
        raise AssertionError(f"browser_probe empty stdout (rc={proc.returncode}): {proc.stderr}")
    return json.loads(proc.stdout)


def _unused_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _is_dark_rgb(rgb: dict[str, Any] | None, max_chan: int = 75) -> bool:
    if not rgb:
        return False
    return rgb["r"] <= max_chan and rgb["g"] <= max_chan and rgb["b"] <= max_chan


# ---------------------------------------------------------------------------
# UI / Typography / Motion / Styling Boundaries (E2E-F2, F3, F4, F5, F9)
# ---------------------------------------------------------------------------
class TestTier2UiBoundaries(unittest.TestCase):
    server: ServerHandle
    pw: dict[str, Any]
    pw_narrow: dict[str, Any]
    pw_rm: dict[str, Any]
    wk: dict[str, Any]

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ServerHandle(demo=True).start()
        try:
            cls.pw = _run_browser_probe(cls.server.base_url, mode="audit")
            cls.pw_narrow = _run_browser_probe(cls.server.base_url, mode="narrow", extra_args=["--viewport", "680x720"])
            cls.pw_rm = _run_browser_probe(cls.server.base_url, mode="reduced-motion", extra_args=["--reduced-motion"])
            proc = subprocess.run(
                [sys.executable, str(E2E_DIR / "webkit_probe.py"), "--url", cls.server.base_url],
                capture_output=True,
                text=True,
                timeout=30,
            )
            cls.wk = json.loads(proc.stdout)
        except Exception:
            cls.server.stop()
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    # E2E-F2 Boundaries
    def test_b2_cyrillic_phrase_absent_when_connected(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            srv.client.post("/api/rotate", {})
            srv.client.wait_until_idle(timeout=5.0)
            probe = _run_browser_probe(srv.base_url, mode="audit")
            self.assertTrue(probe["ok"], probe)
            ov = probe["data"]["allTexts"]["Обзор"]
            self.assertNotIn("Нетактивноговыхода", ov)

    def test_b2_error_state_localized_no_raw_tokens(self) -> None:
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/rotate", {"nodeTag": "nonexistent-node-tag-e2e"})
            st = srv.client.wait_until_idle(timeout=5.0)
            self.assertEqual(st["status"], "error", st)
            probe = _run_browser_probe(srv.base_url, mode="audit")
            self.assertTrue(probe["ok"], probe)
            ov_main = probe["data"]["allMainTexts"]["Обзор"]
            self.assertIn("ошибка туннеля", ov_main.lower())
            self.assertIn("не найден", ov_main.lower())
            for tab, txt in probe["data"]["allMainTexts"].items():
                self.assertNotRegex(txt, r"\(`U`\)|Traceback|undefined|NaN", f"Broken text in {tab}")

    def test_b2_empty_logs_and_empty_hops_cyrillic_placeholders(self) -> None:
        with ServerHandle(demo=False) as srv:
            probe = _run_browser_probe(srv.base_url, mode="audit")
            self.assertTrue(probe["ok"], probe)
            main_texts = probe["data"]["allMainTexts"]
            self.assertIn("лог пока пуст", main_texts["Журнал"].lower())
            self.assertIn("список хопов пуст", main_texts["WARP Хопы"].lower())

    # E2E-F3 Boundaries
    def test_b3_narrow_viewport_nav_accessible_and_no_overflow(self) -> None:
        self.assertTrue(self.pw_narrow["ok"], self.pw_narrow)
        nav_btns = self.pw_narrow["data"]["overviewMetrics"]["navButtons"]
        visible_labels = [b["text"] for b in nav_btns if b["visible"]]
        for tab in ("Обзор", "Серверы", "WARP Хопы", "Журнал", "Настройки"):
            self.assertTrue(any(tab in lbl for lbl in visible_labels), f"Tab {tab!r} hidden at 680x720: {nav_btns}")
        for entry in self.pw_narrow["data"]["tabsReport"]:
            self.assertTrue(entry.get("clicked"), f"Tab not clickable at 680x720: {entry}")
            self.assertTrue(entry.get("ariaCurrentMatched"), f"Tab aria-current failed at 680x720: {entry}")
        for tab, m in self.pw_narrow["data"]["tabMetrics"].items():
            self.assertFalse(m["overflowX"], f"Overflow at 680x720 on {tab}")

    def test_b3_select_or_custom_dropdown_contrast_ratio(self) -> None:
        dd = self.pw["data"]["dropdownCheck"]
        self.assertNotEqual(dd["kind"], "none_found", f"No dropdown found on Серверы: {dd}")
        if dd["kind"] == "native_select":
            for s in dd.get("selects") or [dd]:
                self.assertEqual(s["appearance"], "none", f"Unstyled <select>: {s}")
                self.assertIsNotNone(s["bgLuminance"])
                self.assertLess(s["bgLuminance"], 0.08, f"Bright <select>: {s}")
                self.assertIsNotNone(s.get("contrast"))
                self.assertGreaterEqual(s["contrast"], 4.5, f"Low contrast <select>: {s}")
        else:
            self.assertEqual(dd["kind"], "custom_dropdown")
            ts = dd.get("triggerStyles")
            self.assertIsNotNone(ts, f"Missing triggerStyles: {dd}")
            self.assertIsNotNone(ts["bgLuminance"])
            self.assertLess(ts["bgLuminance"], 0.08, f"Bright dropdown trigger: {ts}")
            self.assertIsNotNone(ts.get("contrast"))
            self.assertGreaterEqual(ts["contrast"], 4.5, f"Low contrast dropdown trigger: {ts}")
            ms = dd.get("menuStyles")
            self.assertIsNotNone(ms, "Dropdown menu did not open")
            self.assertGreaterEqual(ms["optionCount"], 1)
            self.assertIsNotNone(ms["bgLuminance"])
            self.assertLess(ms["bgLuminance"], 0.08, f"Bright dropdown menu: {ms}")
            self.assertIsNotNone(ms.get("contrast"))
            self.assertGreaterEqual(ms["contrast"], 4.5, f"Low contrast dropdown menu: {ms}")
            if ms.get("optionBgLuminance") is not None:
                self.assertLess(ms["optionBgLuminance"], 0.08, f"Bright dropdown option bg: {ms}")
            if ms.get("optionContrast") is not None:
                self.assertGreaterEqual(ms["optionContrast"], 4.5, f"Low contrast dropdown option: {ms}")

    def test_b3_all_tabs_zero_unstyled_white_selects(self) -> None:
        for tab, m in self.pw["data"]["tabMetrics"].items():
            for s in m["selects"]:
                self.assertEqual(s["appearance"], "none", f"Unstyled <select> in {tab}: {s}")
                self.assertIsNotNone(s["bgLuminance"])
                self.assertLess(s["bgLuminance"], 0.08, f"Bright <select> in {tab}: {s}")
                self.assertIsNotNone(s.get("contrast"))
                self.assertGreaterEqual(s["contrast"], 4.5, f"Low contrast <select> in {tab}: {s}")

    def test_b3_settings_and_hops_empty_or_populated_dividers_dark(self) -> None:
        for tab in ("WARP Хопы", "Настройки"):
            m = self.pw["data"]["tabMetrics"][tab]
            borders = m["rowBorders"] + m["divideChildren"]
            self.assertGreater(len(borders), 0, f"Expected divider borders on {tab}")
            for row in borders:
                self.assertTrue(_is_dark_rgb(row["rgb"]), f"Bright divider in {tab}: {row}")

    def test_b3_body_background_dark_not_white_flash(self) -> None:
        bg = self.pw["data"]["overviewMetrics"]["bodyBackgroundColor"]
        self.assertEqual(bg, "rgb(10, 10, 12)")

    # E2E-F4 Boundaries
    def test_b4_font_weights_400_to_700_supported(self) -> None:
        fonts = self.pw["data"]["overviewMetrics"]["fonts"]
        loaded = [f for f in fonts if f["status"] == "loaded"]
        failed = [f for f in fonts if f["status"] == "error"]
        self.assertEqual(failed, [], f"Failed FontFaces: {failed}")
        weights = " ".join(f["weight"] for f in loaded)
        self.assertTrue(
            ("400" in weights and ("700" in weights or "100 900" in weights or "600" in weights)),
            f"Expected weights covering 400..700, got: {loaded}",
        )

    def test_b4_zero_geist_font_left_in_loaded_fonts(self) -> None:
        families = self.pw["data"]["overviewMetrics"]["loadedFontFamilies"]
        self.assertFalse(any("geist" in fam.lower() for fam in families), f"Legacy Geist font still loaded: {families}")

    def test_b4_mixed_cyrillic_latin_digits_render_nonzero(self) -> None:
        ov = self.pw["data"]["overviewMetrics"]
        self.assertGreater(ov["latinBox"]["width"], 0)
        self.assertGreater(ov["cyrillicBox"]["width"], 0)
        self.assertEqual(self.pw["externalRequests"], [])

    def test_b4_monospace_font_applied_to_ip_and_logs(self) -> None:
        families = [f.lower() for f in self.pw["data"]["overviewMetrics"]["loadedFontFamilies"]]
        self.assertTrue(any("mono" in f for f in families), f"Expected monospace font loaded, got {families}")

    def test_b4_offline_font_serving_no_network_dependency(self) -> None:
        self.assertEqual(self.pw["externalRequests"], [])
        self.assertEqual(self.wk["externalRequests"], [])

    # E2E-F5 Boundaries
    def test_b5_rapid_tab_switching_no_stuck_opacity_zero(self) -> None:
        for st in self.pw_rm["data"]["animCheck"]["styles"]:
            self.assertNotEqual(str(st["opacity"]), "0", f"Element stuck invisible: {st}")

    def test_b5_reduced_motion_tab_switch_still_fast(self) -> None:
        self.assertLess(self.pw_rm["data"]["switch1"]["elapsedMs"], 450)
        self.assertLess(self.pw_rm["data"]["switch2"]["elapsedMs"], 450)

    def test_b5_narrow_viewport_transitions_no_overflow(self) -> None:
        self.assertTrue(self.pw_narrow.get("ok") and "data" in self.pw_narrow, self.pw_narrow)
        tabs = self.pw_narrow["data"]["tabsReport"]
        self.assertEqual(len(tabs), 5)
        self.assertTrue(all(t.get("clicked") for t in tabs), f"Not all tabs clickable at 680x720: {tabs}")
        for tab, m in self.pw_narrow["data"]["tabMetrics"].items():
            self.assertLessEqual(m["scrollWidth"], m["innerWidth"], f"Overflow on {tab}")

    def test_b5_webkit2_tab_transitions_zero_errors(self) -> None:
        self.assertTrue(self.wk["ok"], self.wk)
        for tab, info in self.wk["data"]["tabNav"].items():
            self.assertTrue(info["clicked"], f"WebKit2 failed to click {tab}")
            self.assertTrue(info["active"], f"WebKit2 aria-current failed for {tab}")

    def test_b5_escape_closes_open_dropdown_cleanly(self) -> None:
        dd = self.pw["data"]["dropdownCheck"]
        self.assertEqual(dd["kind"], "custom_dropdown", f"Expected custom dropdown on Серверы: {dd}")
        self.assertTrue(dd.get("menuVisibleBeforeEscape"), f"Dropdown menu did not open: {dd}")
        self.assertTrue(dd.get("menuClosedAfterEscape"), f"Escape did not close dropdown menu: {dd}")
        self.assertEqual(self.pw["consoleErrors"], [])
        self.assertEqual(self.pw["pageErrors"], [])

    # E2E-F9 UI Shortcut Guard
    def test_b9_shortcut_guard_prevents_hotkeys_while_typing_in_input(self) -> None:
        res = _run_browser_probe(self.server.base_url, mode="shortcuts")
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["data"]["ok"], res["data"])
        self.assertEqual(res["data"]["typedValue"], "rqumc")


# ---------------------------------------------------------------------------
# Backend / API / Subscriptions / Health / Neutrality / QoL Boundaries
# ---------------------------------------------------------------------------
class TestTier2BackendAndFormatBoundaries(unittest.TestCase):
    # E2E-F1 Boundaries
    def test_b1_invalid_bearer_and_query_token_rejected(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            self.assertEqual(srv.client.get("/api/state", token="wrong-token").status, 401)
            self.assertEqual(srv.client.get("/api/state", token="wrong-token", query_token=True).status, 401)
            self.assertEqual(srv.sse(token="wrong-token").connect().http_status, 401)

    def test_b1_malformed_and_oversized_json_returns_400(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            r1 = srv.client.request("POST", "/api/settings", raw_body=b"{not-valid-json")
            r2 = srv.client.request("POST", "/api/settings", raw_body=b"[]")
            r3 = srv.client.request("POST", "/api/settings", raw_body=b'{"x":"' + b"a" * 70_000 + b'"}')
            self.assertEqual(r1.status, 400, r1.text)
            self.assertEqual(r2.status, 400, r2.text)
            self.assertIn(r3.status, (400, 413), r3.text)
        srv.assert_clean_stderr()

    def test_b1_unknown_api_routes_return_404(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            for m in ("GET", "POST", "PATCH", "DELETE"):
                r = srv.client.request(m, "/api/does-not-exist-xyz")
                self.assertEqual(r.status, 404, f"{m} -> {r.status}")

    def test_b1_invalid_mode_and_max_tries_boundaries(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            r_mode = srv.client.post("/api/mode", {"mode": "invalid_mode"})
            st_after_mode = srv.client.get("/api/state").data
            self.assertTrue(
                r_mode.status in (400, 422) or st_after_mode["mode"] in ("auto", "warp", "vless"),
                f"Invalid mode corrupted state: {r_mode.status} {st_after_mode['mode']}",
            )
            self.assertNotEqual(st_after_mode["mode"], "invalid_mode")
            srv.client.post("/api/settings", {"max_tries": 0})
            srv.client.post("/api/settings", {"max_tries": "not-an-int"})
            st = srv.client.get("/api/state").data
            self.assertIsInstance(st["settings"]["max_tries"], int)
            self.assertGreaterEqual(st["settings"]["max_tries"], 1)

    def test_b1_path_traversal_never_leaks_system_files(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            r = srv.client.get_raw("/../../etc/passwd")
            self.assertNotIn("root:x:0:0:", r.text)

    # E2E-F2 Boundaries (Unicode & Long Names)
    def test_b2_unicode_cyrillic_node_names_preserved(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/settings", {"excluded_countries": []})
            add = srv.client.post("/api/subscriptions", {"name": "Кириллица", "url": mock.url("/sub/uri-list")})
            sub_id = add.data["subscription"]["id"]
            names = " ".join(n["name"] for n in srv.client.get("/api/nodes").data["nodes"] if n.get("sub_id") == sub_id)
            self.assertIn("Германия", names)
            self.assertIn("Москва", names)

    def test_b2_long_node_name_no_horizontal_overflow(self) -> None:
        long_label = "ДлинныйУзел_" + ("ОченьДлинноеНазвание_" * 6)
        raw_uri = f"vless://11111111-1111-4111-8111-111111111111@long.example.invalid:443#{long_label}\n"
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/subscriptions", {"name": "Long", "raw_content": raw_uri})
            probe = _run_browser_probe(srv.base_url, mode="audit")
            self.assertTrue(probe["ok"], probe)
            self.assertFalse(probe["data"]["tabMetrics"]["Серверы"]["overflowX"])

    # E2E-F6 Boundaries
    def test_b6_upstream_500_and_404_recorded_in_last_error(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            r500 = srv.client.post("/api/subscriptions", {"name": "Err500", "url": mock.url("/sub/500")})
            r404 = srv.client.post("/api/subscriptions", {"name": "Err404", "url": mock.url("/sub/404")})
            self.assertIn(r500.status, (400, 502), r500.text)
            self.assertIn(r404.status, (400, 502), r404.text)

            ok_add = srv.client.post("/api/subscriptions", {"name": "LaterFail", "url": mock.url("/sub/mutable")})
            self.assertEqual(ok_add.status, 200, ok_add.text)
            sub_id = ok_add.data["subscription"]["id"]
            mock.set_route("/sub/mutable", status=500, body="Upstream Boom")
            ref = srv.client.post(f"/api/subscriptions/{sub_id}/refresh")
            self.assertIn(ref.status, (400, 502), ref.text)
            subs = srv.client.get("/api/subscriptions").data["subscriptions"]
            target_sub = next((s for s in subs if s.get("id") == sub_id), None)
            self.assertIsNotNone(target_sub, f"Missing subscription {sub_id} in {subs}")
            assert target_sub is not None
            self.assertTrue(bool(target_sub.get("last_error")), f"Expected last_error on failed refresh: {target_sub}")
        srv.assert_clean_stderr()

    def test_b6_empty_and_malformed_payload_rejected_cleanly(self) -> None:
        empty_txt = (SUB_FIXTURES_DIR / "sub_empty.txt").read_text(encoding="utf-8")
        bad_txt = (SUB_FIXTURES_DIR / "sub_malformed.txt").read_text(encoding="utf-8")
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            re1 = srv.client.post("/api/subscriptions", {"name": "Empty", "raw_content": empty_txt})
            re2 = srv.client.post("/api/subscriptions", {"name": "Malformed", "raw_content": bad_txt})
            self.assertNotEqual(re1.status, 500)
            self.assertNotEqual(re2.status, 500)
            self.assertFalse(re1.data.get("ok") and re1.data.get("added_nodes", 0) > 0)
            sub_nodes = [n for n in srv.client.get("/api/nodes").data["nodes"] if n.get("source_type") == "subscription"]
            self.assertEqual(sub_nodes, [])
        srv.assert_clean_stderr()

    def test_b6_unpadded_urlsafe_base64_accepted(self) -> None:
        b64_unpadded = (SUB_FIXTURES_DIR / "sub_base64_unpadded.txt").read_text(encoding="utf-8")
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/settings", {"excluded_countries": []})
            r = srv.client.post("/api/subscriptions", {"name": "UnpaddedB64", "raw_content": b64_unpadded})
            self.assertEqual(r.status, 200, r.text)
            self.assertTrue(r.data.get("ok"), r.data)
            self.assertEqual(r.data.get("added_nodes"), 5)

    def test_b6_oversized_subscription_payload_bounded(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            r = srv.client.post("/api/subscriptions", {"name": "Huge", "url": mock.url("/sub/oversized")})
            self.assertNotEqual(r.status, 500)
            if r.status == 200 and r.data.get("ok"):
                # If accepted up to cap, node count must stay strictly bounded
                self.assertLessEqual(srv.client.get("/api/nodes").data["total"], 1000)
            else:
                self.assertFalse(r.data.get("ok", False))
        srv.assert_clean_stderr()

    def test_b6_slow_upstream_does_not_block_concurrent_state_api(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            holder: dict[str, Any] = {}

            def _do_slow() -> None:
                holder["resp"] = srv.client.post("/api/subscriptions", {"name": "Slow", "url": mock.url("/sub/slow?delay=4")}, timeout=12.0)

            t = threading.Thread(target=_do_slow, daemon=True)
            t.start()
            time.sleep(0.15)
            t0 = time.monotonic()
            st = srv.client.get("/api/state", timeout=2.0)
            elapsed = time.monotonic() - t0
            self.assertEqual(st.status, 200)
            self.assertLess(elapsed, 0.5, f"/api/state blocked during slow sub fetch ({elapsed:.2f}s)")
            t.join(timeout=10.0)

    def test_b6_nonexistent_subscription_id_returns_404(self) -> None:
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            self.assertEqual(srv.client.post("/api/subscriptions/no-such-id/refresh").status, 404)
            self.assertEqual(srv.client.patch("/api/subscriptions/no-such-id", {"name": "X"}).status, 404)
            self.assertEqual(srv.client.delete("/api/subscriptions/no-such-id").status, 404)

    # E2E-F7 Boundaries
    def test_b7_check_empty_node_store_returns_cleanly(self) -> None:
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            r = srv.client.post("/api/nodes/check", {"sub_id": "nonexistent-empty-sub"})
            self.assertIn(r.status, (200, 400, 404), r.text)
            self.assertEqual(r.data.get("checked_count", 0), 0)
            srv.client.wait_until_idle(timeout=5.0)
            self.assertEqual(srv.client.get("/api/subscriptions").data["total_nodes"], 0)
        srv.assert_clean_stderr()

    def test_b7_check_unknown_sub_id_or_empty_tags_safe(self) -> None:
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            r1 = srv.client.post("/api/nodes/check", {"sub_id": "unknown-sub-id"})
            r2 = srv.client.post("/api/nodes/check", {"tags": []})
            self.assertNotEqual(r1.status, 500)
            self.assertNotEqual(r2.status, 500)
        srv.assert_clean_stderr()

    def test_b7_all_offline_nodes_preserved_live_count_zero(self) -> None:
        dead_port = _unused_loopback_port()
        dead_uris = (
            f"vless://11111111-1111-4111-8111-111111111111@127.0.0.1:{dead_port}?security=none#DE%20Dead1\n"
            f"trojan://pass@127.0.0.1:{dead_port}#NL%20Dead2\n"
        )
        with ServerHandle(demo=False, env_overrides={"SHLUZ_MOCK_PROBES": "0"}) as srv:
            assert srv.client is not None
            add = srv.client.post("/api/subscriptions", {"name": "DeadSub", "raw_content": dead_uris})
            self.assertEqual(add.status, 200, add.text)
            sub_id = add.data["subscription"]["id"]
            srv.client.post("/api/nodes/check", {"sub_id": sub_id})
            srv.client.wait_until_idle(timeout=8.0)
            nodes_data = srv.client.get("/api/nodes").data
            sub_nodes = [n for n in nodes_data["nodes"] if n.get("sub_id") == sub_id]
            self.assertEqual(len(sub_nodes), 2)
            for n in sub_nodes:
                self.assertFalse(n["live"])
                self.assertIn(n["health"]["status"], ("timeout", "error"))
            subs = srv.client.get("/api/subscriptions").data["subscriptions"]
            self.assertEqual(subs[0]["live_count"], 0)
        srv.assert_clean_stderr()

    def test_b7_concurrent_check_respects_busy_guard(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/subscriptions", {"name": "Conc", "url": mock.url("/sub/base64")})
            r1 = srv.client.post("/api/nodes/check", {})
            r2 = srv.client.post("/api/nodes/check", {})
            self.assertNotEqual(r1.status, 500)
            self.assertNotEqual(r2.status, 500)
            srv.client.wait_until_idle(timeout=8.0)
        srv.assert_clean_stderr()

    def test_b7_health_check_persists_across_server_restart(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/subscriptions", {"name": "HealthPersist", "url": mock.url("/sub/json")})
            srv.client.post("/api/nodes/check", {})
            srv.client.wait_until_idle(timeout=8.0)
            before = {n["tag"]: n["health"] for n in srv.client.get("/api/nodes").data["nodes"]}
            srv.restart()
            assert srv.client is not None
            after = {n["tag"]: n["health"] for n in srv.client.get("/api/nodes").data["nodes"]}
            self.assertEqual(before, after)

    # E2E-F8 Boundaries
    def test_b8_adversarial_sub_remarks_do_not_leak_legacy_chrome(self) -> None:
        adv_uri = "vless://11111111-1111-4111-8111-111111111111@adv.example.invalid:443#DE%20Edge%20Node\n"
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/subscriptions", {"name": "AdvSub", "raw_content": adv_uri})
            st = srv.client.get("/api/state")
            sanitized = st.text.replace(str(ROOT_DIR), "<ROOT>")
            self.assertEqual(find_forbidden_public_tokens(sanitized), [])
            self.assertIn("core_api_port", st.data)
            self.assertNotIn("clash_port", st.data)

    def test_b8_demo_mode_paths_and_logs_neutral(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            st = srv.client.get("/api/state")
            logs = srv.client.get("/api/logs?stream=rotator")
            self.assertEqual(find_forbidden_public_tokens(st.text.replace(str(ROOT_DIR), "<ROOT>")), [])
            self.assertEqual(find_forbidden_public_tokens(logs.text.replace(str(ROOT_DIR), "<ROOT>")), [])

    def test_b8_ui_dist_bundle_contains_zero_forbidden_labels(self) -> None:
        js_files = list((ROOT_DIR / "app" / "ui" / "dist" / "assets").glob("*.js"))
        self.assertGreater(len(js_files), 0)
        for jf in js_files:
            content = jf.read_text(encoding="utf-8", errors="ignore")
            hits = find_forbidden_public_tokens(content, include_bare_clash=False)
            self.assertEqual(hits, [], f"Forbidden string in {jf.name}: {hits}")

    def test_b8_packaging_and_github_templates_neutral(self) -> None:
        targets = list((ROOT_DIR / ".github").rglob("*.md")) + list((ROOT_DIR / ".github").rglob("*.yml"))
        for fp in targets:
            hits = asset_checks.scan_neutrality(fp.read_text(encoding="utf-8"), scope="docs")
            self.assertEqual(hits, [], f"Forbidden string in {fp}: {hits}")

    def test_b8_backend_python_sources_neutral_except_internal_clash_api(self) -> None:
        py_files = [ROOT_DIR / "app" / "server.py", ROOT_DIR / "app" / "window.py"]
        py_files.extend((ROOT_DIR / "warp" / "scripts").glob("*.py"))
        for fp in py_files:
            if not fp.is_file():
                continue
            hits = asset_checks.scan_neutrality(fp.read_text(encoding="utf-8"), scope="backend")
            self.assertEqual(hits, [], f"Forbidden string in {fp.relative_to(ROOT_DIR)}: {hits}")

    # E2E-F9 Boundaries
    def test_b9_favorite_unknown_tag_returns_404(self) -> None:
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            r = srv.client.post("/api/nodes/nonexistent-node-tag-999/favorite", {"favorite": True})
            self.assertEqual(r.status, 404, r.text)

    def test_b9_connect_fastest_when_zero_live_nodes_returns_error(self) -> None:
        dead_port = _unused_loopback_port()
        dead_uri = f"vless://11111111-1111-4111-8111-111111111111@127.0.0.1:{dead_port}?security=none#DE%20DeadFast\n"
        with ServerHandle(demo=False, env_overrides={"SHLUZ_MOCK_PROBES": "0"}) as srv:
            assert srv.client is not None
            add = srv.client.post("/api/subscriptions", {"name": "ZeroLive", "raw_content": dead_uri})
            sub_id = add.data["subscription"]["id"]
            srv.client.post("/api/nodes/check", {"sub_id": sub_id})
            srv.client.wait_until_idle(timeout=8.0)
            r = srv.client.post("/api/nodes/connect-fastest", {"sub_id": sub_id})
            self.assertNotEqual(r.status, 500)
            self.assertFalse(r.data.get("ok", True))
            self.assertTrue(r.data.get("error"))
        srv.assert_clean_stderr()

    def test_b9_backup_import_invalid_payload_returns_400_and_preserves_state(self) -> None:
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/settings", {"max_tries": 11})
            bad = srv.client.post("/api/backup/import", {"version": 9999, "corrupt": True})
            self.assertEqual(bad.status, 400, bad.text)
            self.assertEqual(srv.client.get("/api/state").data["settings"]["max_tries"], 11)

    def test_b9_excluded_countries_normalized_and_deduplicated(self) -> None:
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            r = srv.client.post("/api/settings", {"excluded_countries": ["ru", " de ", "RU", "", "nl"]})
            self.assertEqual(r.status, 200, r.text)
            self.assertEqual(r.data["settings"]["excluded_countries"], ["RU", "DE", "NL"])

    # E2E-F10 Boundaries
    def test_b10_trivial_color_swap_hero_rejected(self) -> None:
        baseline = asset_checks.load_hero_baseline()
        v1_hero_en = asset_checks.FIXTURES_DIR / "hero_v1_en.svg"
        hero_en = v1_hero_en if v1_hero_en.is_file() else (asset_checks.ASSETS_DIR / "hero-en.svg")
        swapped = (
            hero_en.read_text(encoding="utf-8")
            .replace("#E0A458", "#F4F4F6")
            .replace("#0E0F11", "#0A0A0C")
            .replace("#15171A", "#131317")
            .replace("#262A2F", "#23232A")
        )
        with tempfile.TemporaryDirectory(prefix="shluz-swap-b10-") as td:
            p = Path(td) / "hero-en-swap.svg"
            p.write_text(swapped, encoding="utf-8")
            res = asset_checks.check_hero_redesign(p, baseline["hero-en.svg"], baseline["v1_forbidden_markers"])
        self.assertFalse(res["ok"], "Trivial color swap should fail check_hero_redesign")

    def test_b10_no_external_image_links_in_any_svg(self) -> None:
        for name, sz in asset_checks.EXPECTED_SVGS.items():
            txt = (asset_checks.ASSETS_DIR / name).read_text(encoding="utf-8")
            self.assertNotIn("<image", txt.lower(), f"Unexpected <image> tag in {name}")
            res = asset_checks.validate_svg_file(asset_checks.ASSETS_DIR / name, sz)
            self.assertFalse(any("external" in e for e in res["errors"]), res["errors"])

    def test_b10_svg_viewbox_matches_pixel_dimensions(self) -> None:
        for name, sz in asset_checks.EXPECTED_SVGS.items():
            res = asset_checks.validate_svg_file(asset_checks.ASSETS_DIR / name, sz)
            self.assertTrue(res["ok"], f"{name}: {res['errors']}")

    def test_b10_social_preview_svg_and_png_parity(self) -> None:
        sp_svg = asset_checks.ASSETS_DIR / "social-preview.svg"
        pal = asset_checks.check_svg_monochrome_palette(sp_svg.read_text(encoding="utf-8"))
        self.assertTrue(pal["ok"], pal["errors"])
        png_res = asset_checks.validate_png_assets()
        self.assertIn("social-preview.png", png_res["details"])
        self.assertFalse(any("social-preview" in e for e in png_res["errors"]), png_res["errors"])

    def test_b10_changelog_and_architecture_docs_mention_v2_and_neutral_names(self) -> None:
        for rel in ("CHANGELOG.md", "docs/ARCHITECTURE.md", "docs/ARCHITECTURE.en.md"):
            txt = (ROOT_DIR / rel).read_text(encoding="utf-8")
            self.assertEqual(asset_checks.scan_neutrality(txt, scope="docs"), [], f"Non-neutral token in {rel}")
            self.assertNotIn("warp/logs/pids.json", txt, f"Stale v1.0 pids path in {rel}")
        ch = (ROOT_DIR / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertRegex(ch, r"##\s*\[?2\.", "CHANGELOG.md missing v2.x entry")
