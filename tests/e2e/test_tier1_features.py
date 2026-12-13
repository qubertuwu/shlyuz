"""Tier 1 E2E Feature Coverage Tests (E2E-F1 .. E2E-F10, >=50 tests)."""

from __future__ import annotations

import json
import subprocess
import sys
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
        raise AssertionError(f"browser_probe produced empty stdout (rc={proc.returncode}): {proc.stderr}")
    return json.loads(proc.stdout)


def _run_webkit_probe(url: str) -> dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, str(E2E_DIR / "webkit_probe.py"), "--url", url],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if not proc.stdout.strip():
        raise AssertionError(f"webkit_probe produced empty stdout (rc={proc.returncode}): {proc.stderr}")
    return json.loads(proc.stdout)


def _is_dark_rgb(rgb: dict[str, Any] | None, max_chan: int = 75) -> bool:
    if not rgb:
        return False
    return rgb["r"] <= max_chan and rgb["g"] <= max_chan and rgb["b"] <= max_chan


# ---------------------------------------------------------------------------
# E2E-F1 .. E2E-F5 + E2E-F8 (Browser & WebKit2 Audit Snapshot in --demo mode)
# ---------------------------------------------------------------------------
class TestTier1UiAndTypography(unittest.TestCase):
    server: ServerHandle
    pw: dict[str, Any]
    pw_rm: dict[str, Any]
    wk: dict[str, Any]

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ServerHandle(demo=True).start()
        try:
            assert cls.server.client is not None
            # Run reduced-motion probe while connected so continuous .dot-live animation is mounted
            cls.pw_rm = _run_browser_probe(cls.server.base_url, mode="reduced-motion", extra_args=["--reduced-motion"])
            # Put demo server in idle state so Overview displays idle Russian status & placeholder
            cls.server.client.post("/api/stop")
            cls.server.client.wait_until_idle(timeout=5.0)
            cls.pw = _run_browser_probe(cls.server.base_url, mode="audit")
            cls.wk = _run_webkit_probe(cls.server.base_url)
        except Exception:
            cls.server.stop()
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    # E2E-F1 (UI navigation)
    def test_f1_browser_five_tabs_navigation(self) -> None:
        self.assertTrue(self.pw["ok"], self.pw)
        tabs = self.pw["data"]["tabsReport"]
        self.assertEqual(len(tabs), 5)
        for entry in tabs:
            self.assertTrue(entry.get("clicked", True), f"Tab click failed: {entry}")
            self.assertTrue(entry["ariaCurrentMatched"], f"aria-current mismatch: {entry}")

    # E2E-F2 (Cyrillic Text & Status Integrity)
    def test_f2_chromium_idle_phrase_not_collapsed(self) -> None:
        chk = self.pw["data"]["overviewMetrics"]["idlePhraseCheck"]
        self.assertFalse(chk["hasCollapsed"], "Collapsed 'Нетактивноговыхода' found in Chromium DOM")
        self.assertTrue(chk["hasSpaced"], "Spaced 'Нет активного выхода' missing from Overview")
        self.assertGreaterEqual(len(chk["gaps"]), 2, chk)
        for gap in chk["gaps"]:
            if not gap.get("wrapped"):
                self.assertGreaterEqual(gap["px"], 2.5, f"Collapsed word gap in Chromium: {gap}")

    def test_f2_webkit2_idle_phrase_not_collapsed(self) -> None:
        self.assertTrue(self.wk["ok"], self.wk)
        chk = self.wk["data"]["idlePhraseCheck"]
        self.assertFalse(chk["hasCollapsed"], "Collapsed 'Нетактивноговыхода' found in WebKit2 DOM")
        self.assertTrue(chk["hasSpaced"], "Spaced 'Нет активного выхода' missing in WebKit2")
        self.assertGreaterEqual(len(chk["gaps"]), 2, chk)
        for gap in chk["gaps"]:
            if not gap.get("wrapped"):
                self.assertGreaterEqual(gap["px"], 2.5, f"Collapsed word gap in WebKit2: {gap}")

    def test_f2_no_raw_shortcut_backticks_in_ui(self) -> None:
        for tab, metrics in self.pw["data"]["tabMetrics"].items():
            self.assertFalse(metrics["hasBacktickShortcut"], f"Literal (`U`) backticks in {tab}")

    def test_f2_cyrillic_labels_across_all_tabs(self) -> None:
        all_main = self.pw["data"]["allMainTexts"]
        expected_main_markers = {
            "Обзор": ("Квота", "События"),
            "Серверы": ("Серверы", "Прозвонить"),
            "WARP Хопы": ("WARP Хопы", "Обновить хопы"),
            "Журнал": ("rotator.log", "Копировать"),
            "Настройки": ("Настройки", "Пути окружения"),
        }
        for tab, markers in expected_main_markers.items():
            self.assertIn(tab, all_main)
            main_txt = all_main[tab]
            main_low = main_txt.lower()
            for marker in markers:
                self.assertIn(marker.lower(), main_low, f"Missing <main> marker {marker!r} on tab {tab!r}: {main_txt!r}")

    def test_f2_localized_status_text_no_raw_english_tokens(self) -> None:
        overview_text = self.pw["data"]["allMainTexts"]["Обзор"]
        self.assertIn("отключено", overview_text.lower())
        self.assertNotIn("quota-exhausted", overview_text.lower())

    # E2E-F3 (Dark Graphite Styling & Custom Dropdowns)
    def test_f3_chromium_no_white_select_on_servers(self) -> None:
        dd = self.pw["data"]["dropdownCheck"]
        self.assertNotEqual(dd["kind"], "none_found", f"No dropdown found on Серверы: {dd}")
        if dd["kind"] == "native_select":
            for s in dd.get("selects") or [dd]:
                self.assertEqual(s["appearance"], "none", f"Unstyled native <select>: {s}")
                self.assertIsNotNone(s["bgLuminance"])
                self.assertLess(s["bgLuminance"], 0.08, f"Bright <select> background: {s}")
                self.assertIsNotNone(s.get("contrast"))
                self.assertGreaterEqual(s["contrast"], 4.5, f"Low contrast <select>: {s}")
        else:
            self.assertEqual(dd["kind"], "custom_dropdown", f"Expected custom dropdown on Серверы: {dd}")
            ts = dd.get("triggerStyles")
            self.assertIsNotNone(ts, f"Missing triggerStyles: {dd}")
            self.assertIsNotNone(ts["bgLuminance"])
            self.assertLess(ts["bgLuminance"], 0.08, f"Bright custom dropdown trigger: {ts}")
            self.assertIsNotNone(ts.get("contrast"))
            self.assertGreaterEqual(ts["contrast"], 4.5, f"Low contrast custom dropdown trigger: {ts}")
            ms = dd.get("menuStyles")
            self.assertIsNotNone(ms, "Custom dropdown menu failed to open")
            self.assertGreaterEqual(ms["optionCount"], 1)
            self.assertIsNotNone(ms["bgLuminance"])
            self.assertLess(ms["bgLuminance"], 0.08, f"Bright custom dropdown menu: {ms}")
            self.assertIsNotNone(ms.get("contrast"))
            self.assertGreaterEqual(ms["contrast"], 4.5, f"Low contrast custom dropdown menu: {ms}")
            if ms.get("optionBgLuminance") is not None:
                self.assertLess(ms["optionBgLuminance"], 0.08, f"Bright dropdown option bg: {ms}")
            if ms.get("optionContrast") is not None:
                self.assertGreaterEqual(ms["optionContrast"], 4.5, f"Low contrast dropdown option: {ms}")

    def test_f3_webkit2_no_white_select_on_servers(self) -> None:
        selects = self.wk["data"]["nodesSelects"]
        if selects:
            for s in selects:
                self.assertEqual(s["appearance"], "none", f"WebKit2 native <select> appearance!=none: {s}")
                self.assertIsNotNone(s["bgLuminance"])
                self.assertLess(s["bgLuminance"], 0.08, f"WebKit2 bright <select>: {s}")
                self.assertIsNotNone(s.get("contrast"))
                self.assertGreaterEqual(s["contrast"], 4.5, f"WebKit2 low contrast <select>: {s}")
        else:
            dd = self.wk["data"]["nodesDropdown"]
            self.assertIsNotNone(dd, "No custom dropdown trigger found on Серверы in WebKit2")
            ts = dd.get("triggerStyles") or dd
            self.assertIsNotNone(ts.get("bgLuminance"))
            self.assertLess(ts["bgLuminance"], 0.08, f"WebKit2 dropdown trigger too bright: {ts}")
            self.assertIsNotNone(ts.get("contrast"))
            self.assertGreaterEqual(ts["contrast"], 4.5, f"WebKit2 dropdown trigger low contrast: {ts}")
            ms = dd.get("menuStyles")
            self.assertIsNotNone(ms, f"WebKit2 custom dropdown menu failed to open: {dd}")
            self.assertGreaterEqual(ms["optionCount"], 1)
            self.assertIsNotNone(ms.get("bgLuminance"))
            self.assertLess(ms["bgLuminance"], 0.08, f"WebKit2 dropdown menu too bright: {ms}")
            self.assertIsNotNone(ms.get("contrast"))
            self.assertGreaterEqual(ms["contrast"], 4.5, f"WebKit2 dropdown menu low contrast: {ms}")

    def test_f3_chromium_dark_divide_borders(self) -> None:
        checked = 0
        for tab, metrics in self.pw["data"]["tabMetrics"].items():
            for row in metrics["rowBorders"] + metrics["divideChildren"]:
                checked += 1
                self.assertTrue(_is_dark_rgb(row["rgb"]), f"Bright divider border on {tab}: {row}")
        self.assertGreater(checked, 0, "Expected at least one table/settings divider row to inspect")

    def test_f3_webkit2_dark_divide_borders(self) -> None:
        borders = self.wk["data"]["rowBorders"] + self.wk["data"]["divideBorders"]
        self.assertGreater(len(borders), 0, "Expected WebKit2 divider rows to inspect")
        for row in borders:
            self.assertTrue(_is_dark_rgb(row["rgb"]), f"WebKit2 bright divider border: {row}")

    def test_f3_dark_graphite_canvas_and_color_scheme(self) -> None:
        ov = self.pw["data"]["overviewMetrics"]
        self.assertIn("dark", ov["colorScheme"].lower(), f"Expected color-scheme: dark, got {ov['colorScheme']!r}")
        self.assertEqual(ov["bodyBackgroundColor"], "rgb(10, 10, 12)")

    # E2E-F4 (Cyrillic + Latin Typography)
    def test_f4_chromium_bundled_cyrillic_latin_fonts_loaded(self) -> None:
        families = self.pw["data"]["overviewMetrics"]["loadedFontFamilies"]
        self.assertGreater(len(families), 0, "No loaded fonts in Chromium")
        joined = " ".join(families).lower()
        self.assertTrue("inter" in joined or "jetbrains" in joined, f"Expected R2 Inter/JetBrains Mono fonts, got {families}")

    def test_f4_webkit2_bundled_fonts_loaded(self) -> None:
        families = self.wk["data"]["loadedFontFamilies"]
        self.assertGreater(len(families), 0, "No loaded fonts in WebKit2")
        joined = " ".join(families).lower()
        self.assertTrue("inter" in joined or "jetbrains" in joined, f"Expected R2 Inter/JetBrains Mono in WebKit2, got {families}")

    def test_f4_zero_external_cdn_requests(self) -> None:
        self.assertEqual(self.pw["externalRequests"], [])
        self.assertEqual(self.wk["externalRequests"], [])

    def test_f4_cyrillic_and_latin_glyph_bounding_boxes(self) -> None:
        ov = self.pw["data"]["overviewMetrics"]
        self.assertTrue(ov["latinBox"]["found"])
        self.assertGreater(ov["latinBox"]["width"], 10)
        self.assertGreater(ov["latinBox"]["height"], 8)
        self.assertTrue(ov["cyrillicBox"]["found"])
        self.assertGreater(ov["cyrillicBox"]["width"], 10)
        self.assertGreater(ov["cyrillicBox"]["height"], 8)

    def test_f4_ui_dist_contains_cyrillic_font_assets(self) -> None:
        assets_dir = ROOT_DIR / "app" / "ui" / "dist" / "assets"
        woffs = [p.name.lower() for p in assets_dir.glob("*.woff2")]
        self.assertGreater(len(woffs), 0, "No bundled .woff2 files in app/ui/dist/assets")
        self.assertTrue(any("inter" in w or "jetbrains" in w for w in woffs), f"Expected Inter/JetBrains woff2, got {woffs}")

    # E2E-F5 (Smooth Transitions & Motion Accessibility)
    def test_f5_tab_switch_completes_under_500ms(self) -> None:
        for entry in self.pw["data"]["tabsReport"]:
            self.assertLess(entry["elapsedMs"], 500, f"Slow tab switch: {entry}")

    def test_f5_reduced_motion_media_query_respected(self) -> None:
        self.assertTrue(self.pw_rm["ok"], self.pw_rm)
        self.assertTrue(self.pw_rm["data"]["reducedMotionMatches"])
        self.assertTrue(self.pw_rm["data"]["switch1"]["ariaCurrentMatched"])
        self.assertTrue(self.pw_rm["data"]["switch2"]["ariaCurrentMatched"])

    def test_f5_reduced_motion_disables_continuous_animations(self) -> None:
        unreduced = self.pw_rm["data"]["animCheck"]["unreducedStyles"]
        reduced = self.pw_rm["data"]["animCheck"]["styles"]
        continuous_keys = ("dot-live", "orb-spinner", "skeleton-box")
        animated_unreduced = [
            st
            for st in unreduced
            if any(k in st["cls"] for k in continuous_keys)
            and st["animationName"] != "none"
            and st["animationDuration"] != "0s"
        ]
        self.assertGreater(
            len(animated_unreduced),
            0,
            f"Expected actively animated continuous elements under no-preference, got {unreduced}",
        )
        matched_reduced = [st for st in reduced if any(k in st["cls"] for k in continuous_keys)]
        self.assertGreater(len(matched_reduced), 0, f"Expected continuous elements under reduce, got {reduced}")
        for st in reduced:
            if any(k in st["cls"] for k in (*continuous_keys, "flap-char")):
                self.assertTrue(
                    st["animationName"] == "none" or st["animationDuration"] == "0s",
                    f"Animation not disabled under reducedMotion: {st}",
                )

    def test_f5_zero_horizontal_overflow_across_tabs(self) -> None:
        for tab, metrics in self.pw["data"]["tabMetrics"].items():
            self.assertFalse(metrics["overflowX"], f"Horizontal overflow on {tab}: {metrics['scrollWidth']} > {metrics['innerWidth']}")

    def test_f5_dropdown_open_close_without_layout_shift(self) -> None:
        dd = self.pw["data"]["dropdownCheck"]
        self.assertEqual(dd["kind"], "custom_dropdown", f"Expected custom dropdown on Серверы: {dd}")
        self.assertTrue(dd.get("menuVisibleBeforeEscape"), f"Dropdown menu did not open: {dd}")
        self.assertTrue(dd.get("menuClosedAfterEscape"), f"Escape did not close dropdown menu: {dd}")
        self.assertEqual(dd.get("maxScrollWidthDelta"), 0, f"scrollWidth changed during dropdown toggle: {dd}")
        self.assertLessEqual(dd.get("containerDeltaPx", 999), 2.0, f"Container layout shifted during dropdown toggle: {dd}")
        self.assertEqual(self.pw["consoleErrors"], [])
        self.assertEqual(self.pw["pageErrors"], [])

    # E2E-F8 (UI Neutrality slices)
    def test_f8_chromium_dom_all_tabs_neutral(self) -> None:
        for tab, txt in self.pw["data"]["allTexts"].items():
            hits = find_forbidden_public_tokens(txt, include_bare_clash=True)
            self.assertEqual(hits, [], f"Forbidden tokens in Chromium {tab}: {hits}")
        aria_hits = find_forbidden_public_tokens(" ".join(self.pw["data"]["allAria"]), include_bare_clash=True)
        self.assertEqual(aria_hits, [], f"Forbidden tokens in aria-labels: {aria_hits}")

    def test_f8_webkit2_dom_neutral(self) -> None:
        for tab, txt in self.wk["data"]["tabTexts"].items():
            hits = find_forbidden_public_tokens(txt, include_bare_clash=True)
            self.assertEqual(hits, [], f"Forbidden tokens in WebKit2 {tab}: {hits}")

    # E2E-F9 (QoL UI presence)
    def test_f9_qol_ui_controls_present_in_browser(self) -> None:
        qol = _run_browser_probe(self.server.base_url, mode="qol")
        self.assertTrue(qol["ok"], qol)
        d = qol["data"]
        self.assertTrue(d["hasCopyBtn"], "Missing copy button on Обзор/Серверы")
        self.assertTrue(d["hasFastestBtn"], "Missing 'Быстрейший узел' button on Обзор/Серверы")
        self.assertTrue(d["favoriteToggled"], "Failed to find/toggle favorite star button on Серверы")
        self.assertTrue(d["hasAutoConnect"], "Missing auto_connect setting in Настройки")
        self.assertTrue(d["hasBackup"], "Missing backup export/import in Настройки")


# ---------------------------------------------------------------------------
# E2E-F1, F6, F7, F8, F9 (Backend API, Subscriptions, Health, QoL, Persistence)
# ---------------------------------------------------------------------------
class TestTier1ApiAndPersistence(unittest.TestCase):
    # E2E-F1 (Backend lifecycle & API)
    def test_f1_index_injects_token_and_no_cache(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            raw = srv.client.get_raw("/")
            self.assertEqual(raw.status, 200)
            self.assertIn('name="shluz-token"', raw.text)
            self.assertIn("no-cache", raw.headers.get("cache-control", "").lower())
            spa = srv.client.get_raw("/nonexistent-spa-route")
            self.assertEqual(spa.status, 200)
            self.assertIn('name="shluz-token"', spa.text)

    def test_f1_api_and_sse_auth_enforced(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            self.assertEqual(srv.client.get("/api/state", token=None).status, 401)
            self.assertEqual(srv.client.post("/api/mode", {"mode": "auto"}, token=None).status, 401)
            sse_no_auth = srv.sse(token=None).connect()
            self.assertEqual(sse_no_auth.http_status, 401)
            self.assertEqual(srv.client.get("/api/state").status, 200)

    def test_f1_state_schema_and_demo_lifecycle(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            st = srv.client.get("/api/state").data
            self.assertEqual(st["app_name"], "Shluz")
            for key in ("version", "mode", "status", "busy", "settings", "paths", "proxy_port", "core_api_port"):
                self.assertIn(key, st, f"Missing state key {key}")
            self.assertIn("local_profiles_db", st["paths"])

    def test_f1_mode_switch_and_sse_broadcast(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            with srv.sse() as sse:
                _ = sse.next_event("state", timeout=4.0)
                r = srv.client.post("/api/mode", {"mode": "warp"})
                self.assertEqual(r.status, 200)
                self.assertTrue(r.data.get("ok"))
                ev = sse.next_event("state", timeout=4.0)
                self.assertEqual(ev.data["mode"], "warp")
        srv.assert_clean_stderr()

    def test_f1_rotate_check_stop_lifecycle(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            self.assertEqual(srv.client.post("/api/check").status, 200)
            self.assertEqual(srv.client.post("/api/rotate", {}).status, 200)
            self.assertEqual(srv.client.post("/api/stop").status, 200)
        srv.assert_clean_stderr()

    # E2E-F6 (Subscription CRUD & Persistence)
    def test_f6_add_subscription_from_mock_url_base64(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/settings", {"excluded_countries": []})
            r = srv.client.post("/api/subscriptions", {"name": "Base64 Sub", "url": mock.url("/sub/base64")})
            self.assertEqual(r.status, 200, r.text)
            self.assertTrue(r.data.get("ok"), r.data)
            self.assertGreaterEqual(r.data.get("added_nodes", 0), 5)
            subs = srv.client.get("/api/subscriptions").data["subscriptions"]
            self.assertEqual(len(subs), 1)
            self.assertIsNotNone(subs[0].get("traffic"))
            sub_nodes = [n for n in srv.client.get("/api/nodes").data["nodes"] if n.get("source_type") == "subscription"]
            self.assertGreaterEqual(len(sub_nodes), 5)
        srv.assert_clean_stderr()

    def test_f6_add_subscription_raw_uri_list(self) -> None:
        raw_uris = (SUB_FIXTURES_DIR / "sub_uri_list.txt").read_text(encoding="utf-8")
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/settings", {"excluded_countries": []})
            r = srv.client.post("/api/subscriptions", {"name": "Raw URIs", "raw_content": raw_uris})
            self.assertEqual(r.status, 200, r.text)
            self.assertTrue(r.data.get("ok"), r.data)
            self.assertEqual(r.data.get("added_nodes"), 5)
            sub_nodes = [n for n in srv.client.get("/api/nodes").data["nodes"] if n.get("source_type") == "subscription"]
            protos = {n["proto"].split("/")[0].strip().lower() for n in sub_nodes}
            self.assertTrue({"vless", "trojan", "vmess"}.issubset(protos), protos)
        srv.assert_clean_stderr()

    def test_f6_add_subscription_json_and_clash_yaml(self) -> None:
        raw_json = (SUB_FIXTURES_DIR / "sub_json.json").read_text(encoding="utf-8")
        raw_yaml = (SUB_FIXTURES_DIR / "sub_clash.yaml").read_text(encoding="utf-8")
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            r1 = srv.client.post("/api/subscriptions", {"name": "JSON Sub", "raw_content": raw_json})
            r2 = srv.client.post("/api/subscriptions", {"name": "YAML Sub", "raw_content": raw_yaml})
            self.assertEqual(r1.status, 200, r1.text)
            self.assertEqual(r2.status, 200, r2.text)
            self.assertEqual(r1.data.get("added_nodes"), 3)
            self.assertEqual(r2.data.get("added_nodes"), 5)
            sub_nodes = [n for n in srv.client.get("/api/nodes").data["nodes"] if n.get("source_type") == "subscription"]
            self.assertEqual(len(sub_nodes), 8)
        srv.assert_clean_stderr()

    def test_f6_refresh_single_and_all_mutable_subscription(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            mock.mutable_version = 1
            add = srv.client.post("/api/subscriptions", {"name": "Mut", "url": mock.url("/sub/mutable")})
            self.assertEqual(add.status, 200, add.text)
            sub_id = add.data["subscription"]["id"]
            names_v1 = {n["name"] for n in srv.client.get("/api/nodes").data["nodes"] if n.get("sub_id") == sub_id}
            self.assertIn("NL Mutable Beta", " ".join(names_v1))

            mock.mutable_version = 3
            ref = srv.client.post(f"/api/subscriptions/{sub_id}/refresh")
            self.assertEqual(ref.status, 200, ref.text)
            self.assertEqual(ref.data["added_nodes"], 4)

            mock.mutable_version = 2
            ref_all = srv.client.post("/api/subscriptions/refresh-all")
            self.assertEqual(ref_all.status, 200, ref_all.text)
            self.assertGreaterEqual(ref_all.data["updated"], 1)
            names_v2 = " ".join(n["name"] for n in srv.client.get("/api/nodes").data["nodes"] if n.get("sub_id") == sub_id)
            self.assertIn("FI Mutable Gamma", names_v2)
        srv.assert_clean_stderr()

    def test_f6_patch_and_delete_subscription(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/settings", {"excluded_countries": []})
            add = srv.client.post("/api/subscriptions", {"name": "Old Name", "url": mock.url("/sub/uri-list")})
            self.assertEqual(add.status, 200, add.text)
            sub_id = add.data["subscription"]["id"]

            patched = srv.client.patch(
                f"/api/subscriptions/{sub_id}",
                {"name": "Renamed Sub", "enabled": False, "auto_update_hours": 12},
            )
            self.assertEqual(patched.status, 200, patched.text)
            self.assertEqual(patched.data["subscription"]["name"], "Renamed Sub")
            self.assertFalse(patched.data["subscription"]["enabled"])

            deleted = srv.client.delete(f"/api/subscriptions/{sub_id}")
            self.assertEqual(deleted.status, 200, deleted.text)
            self.assertGreaterEqual(deleted.data.get("deleted_nodes", 0), 5)
            self.assertEqual(srv.client.get("/api/subscriptions").data["subscriptions"], [])
            sub_nodes = [n for n in srv.client.get("/api/nodes").data["nodes"] if n.get("source_type") == "subscription"]
            self.assertEqual(sub_nodes, [])
        srv.assert_clean_stderr()

    def test_f6_subscriptions_and_nodes_persist_across_restart(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            r = srv.client.post("/api/subscriptions", {"name": "Persist Sub", "url": mock.url("/sub/base64")})
            self.assertEqual(r.status, 200, r.text)
            before_nodes = srv.client.get("/api/nodes").data["total"]
            srv.restart()
            assert srv.client is not None
            subs = srv.client.get("/api/subscriptions").data["subscriptions"]
            self.assertEqual(len(subs), 1)
            self.assertEqual(subs[0]["name"], "Persist Sub")
            self.assertEqual(srv.client.get("/api/nodes").data["total"], before_nodes)
        srv.assert_clean_stderr()

    # E2E-F7 (Node Health & Latency Verification)
    def test_f7_batch_health_check_updates_status_and_latency(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            add = srv.client.post("/api/subscriptions", {"name": "H1", "url": mock.url("/sub/base64")})
            self.assertEqual(add.status, 200, add.text)
            sub_id = add.data["subscription"]["id"]
            chk = srv.client.post("/api/nodes/check", {"sub_id": sub_id})
            self.assertEqual(chk.status, 200, chk.text)
            srv.client.wait_until_idle(timeout=8.0)
            nodes_data = srv.client.get("/api/nodes").data
            sub_nodes = [n for n in nodes_data["nodes"] if n.get("sub_id") == sub_id]
            checked = [n for n in sub_nodes if n.get("health", {}).get("status") in ("ok", "timeout", "error")]
            self.assertEqual(len(checked), len(sub_nodes))
            ok_nodes = [n for n in checked if n["health"]["status"] == "ok"]
            self.assertGreater(len(ok_nodes), 0)
            for n in ok_nodes:
                self.assertGreater(n["health"]["latency_ms"], 0)
                self.assertTrue(n["health"]["checked_at"])
        srv.assert_clean_stderr()

    def test_f7_targeted_health_check_by_sub_id_and_tags(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            s1 = srv.client.post("/api/subscriptions", {"name": "S1", "url": mock.url("/sub/json")}).data["subscription"]["id"]
            s2 = srv.client.post("/api/subscriptions", {"name": "S2", "url": mock.url("/sub/uri-list")}).data["subscription"]["id"]
            self.assertNotEqual(s1, s2)
            r = srv.client.post("/api/nodes/check", {"sub_id": s1})
            self.assertEqual(r.status, 200, r.text)
            srv.client.wait_until_idle(timeout=8.0)
            nodes = srv.client.get("/api/nodes").data["nodes"]
            s1_nodes = [n for n in nodes if n.get("sub_id") == s1]
            s2_nodes = [n for n in nodes if n.get("sub_id") == s2]
            self.assertTrue(all(n["health"]["status"] != "untested" for n in s1_nodes))
            self.assertTrue(all(n["health"]["status"] == "untested" for n in s2_nodes))

            target_tag = s2_nodes[0]["tag"]
            r2 = srv.client.post("/api/nodes/check", {"tags": [target_tag]})
            self.assertEqual(r2.status, 200, r2.text)
            srv.client.wait_until_idle(timeout=8.0)
            updated = {n["tag"]: n for n in srv.client.get("/api/nodes").data["nodes"]}
            self.assertNotEqual(updated[target_tag]["health"]["status"], "untested")
        srv.assert_clean_stderr()

    def test_f7_offline_nodes_retained_with_accurate_live_count(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/settings", {"excluded_countries": []})
            add = srv.client.post("/api/subscriptions", {"name": "Mix", "url": mock.url("/sub/uri-list")})
            sub_id = add.data["subscription"]["id"]
            srv.client.post("/api/nodes/check", {"sub_id": sub_id})
            srv.client.wait_until_idle(timeout=8.0)
            nodes_data = srv.client.get("/api/nodes").data
            sub_nodes = [n for n in nodes_data["nodes"] if n.get("sub_id") == sub_id]
            self.assertEqual(len(sub_nodes), 5)
            actual_ok = sum(1 for n in nodes_data["nodes"] if n.get("health", {}).get("status") == "ok")
            self.assertEqual(nodes_data["live_count"], actual_ok)
        srv.assert_clean_stderr()

    def test_f7_sse_emits_health_and_state_events(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/subscriptions", {"name": "SSECheck", "url": mock.url("/sub/json")})
            with srv.sse() as sse:
                _ = sse.next_event("state", timeout=4.0)
                srv.client.post("/api/nodes/check", {})
                events = sse.collect(duration=1.5)
                names = {e.event for e in events}
                self.assertTrue("node_health" in names or "nodes" in names, f"Expected health SSE event, got {names}")
                self.assertIn("state", names)
        srv.assert_clean_stderr()

    def test_f7_subscriptions_live_count_updated_after_check(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/subscriptions", {"name": "LiveCount", "url": mock.url("/sub/json")})
            srv.client.post("/api/nodes/check", {})
            srv.client.wait_until_idle(timeout=8.0)
            subs = srv.client.get("/api/subscriptions").data["subscriptions"]
            self.assertEqual(len(subs), 1)
            self.assertGreater(subs[0]["live_count"], 0)
        srv.assert_clean_stderr()

    # E2E-F8 (Neutral Public Naming — API, Docs, Modules)
    def test_f8_rest_api_payloads_neutral(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/subscriptions", {"name": "NeutralTest", "url": mock.url("/sub/json")})
            for ep in ("/api/state", "/api/nodes", "/api/subscriptions", "/api/hops", "/api/logs?stream=rotator", "/api/backup/export"):
                resp = srv.client.get(ep)
                self.assertEqual(resp.status, 200, f"{ep} -> {resp.status}: {resp.text}")
                sanitized = resp.text.replace(str(ROOT_DIR), "<ROOT>")
                hits = find_forbidden_public_tokens(sanitized, include_bare_clash=True)
                self.assertEqual(hits, [], f"Forbidden tokens in {ep}: {hits}")

    def test_f8_svgs_and_markdown_docs_neutral(self) -> None:
        for svg_name in asset_checks.EXPECTED_SVGS:
            p = asset_checks.ASSETS_DIR / svg_name
            self.assertTrue(p.is_file(), f"Missing {p}")
            hits = asset_checks.scan_neutrality(p.read_text(encoding="utf-8"), scope="public")
            self.assertEqual(hits, [], f"Forbidden tokens in {svg_name}: {hits}")
        for rel in ("README.md", "README.en.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "NOTICE", "docs/ARCHITECTURE.md", "docs/ARCHITECTURE.en.md"):
            p = ROOT_DIR / rel
            self.assertTrue(p.is_file(), f"Missing {rel}")
            hits = asset_checks.scan_neutrality(p.read_text(encoding="utf-8"), scope="docs")
            self.assertEqual(hits, [], f"Forbidden tokens in {rel}: {hits}")

    def test_f8_legacy_throne_module_removed_and_neutral_modules_present(self) -> None:
        scripts = ROOT_DIR / "warp" / "scripts"
        self.assertFalse((scripts / "throne_vless.py").exists(), "Legacy throne_vless.py must not exist")
        for mod in ("profile_store.py", "subscriptions.py", "health_check.py"):
            self.assertTrue((scripts / mod).is_file(), f"Missing neutral module {mod}")

    # E2E-F9 (Daily QoL Features — API & Persistence)
    def test_f9_favorite_pin_and_persist(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/subscriptions", {"name": "FavSub", "url": mock.url("/sub/json")})
            tag = srv.client.get("/api/nodes").data["nodes"][0]["tag"]
            fav = srv.client.post(f"/api/nodes/{tag}/favorite", {"favorite": True})
            self.assertEqual(fav.status, 200, fav.text)
            self.assertTrue(fav.data["favorite"])
            srv.restart()
            assert srv.client is not None
            nodes = srv.client.get("/api/nodes").data["nodes"]
            self.assertTrue(any(n["tag"] == tag and n.get("favorite") for n in nodes))
            self.assertIn(tag, srv.client.get("/api/state").data["settings"].get("favorite_tags", []))
        srv.assert_clean_stderr()

    def test_f9_connect_fastest_picks_lowest_latency_live_node(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/subscriptions", {"name": "FastSub", "url": mock.url("/sub/base64")})
            srv.client.post("/api/nodes/check", {})
            srv.client.wait_until_idle(timeout=8.0)
            nodes = srv.client.get("/api/nodes").data["nodes"]
            live = [n for n in nodes if n.get("health", {}).get("status") == "ok"]
            self.assertGreater(len(live), 0)
            expected_fastest = min(live, key=lambda n: n["health"]["latency_ms"])["tag"]
            res = srv.client.post("/api/nodes/connect-fastest", {})
            self.assertEqual(res.status, 200, res.text)
            self.assertTrue(res.data.get("ok"), res.data)
            self.assertEqual(res.data.get("tag"), expected_fastest)
        srv.assert_clean_stderr()

    def test_f9_settings_daily_fields_persist_across_restart(self) -> None:
        with ServerHandle(demo=False) as srv:
            assert srv.client is not None
            payload = {
                "auto_connect": True,
                "auto_reset_quota": False,
                "excluded_countries": ["RU", "BY"],
                "max_tries": 9,
                "minimize_to_tray": False,
                "notifications": False,
            }
            r = srv.client.post("/api/settings", payload)
            self.assertEqual(r.status, 200, r.text)
            srv.restart()
            assert srv.client is not None
            s = srv.client.get("/api/state").data["settings"]
            self.assertTrue(s.get("auto_connect"))
            self.assertFalse(s.get("auto_reset_quota"))
            self.assertEqual(s.get("excluded_countries"), ["RU", "BY"])
            self.assertEqual(s.get("max_tries"), 9)
            self.assertFalse(s.get("minimize_to_tray"))
            self.assertFalse(s.get("notifications"))
        srv.assert_clean_stderr()

    def test_f9_backup_export_and_import_roundtrip(self) -> None:
        with MockSubServer() as mock:
            with ServerHandle(demo=False) as srv1:
                assert srv1.client is not None
                srv1.client.post("/api/settings", {"auto_connect": True, "excluded_countries": ["RU", "CN"]})
                srv1.client.post("/api/subscriptions", {"name": "BackupSub", "url": mock.url("/sub/json")})
                tag = srv1.client.get("/api/nodes").data["nodes"][0]["tag"]
                srv1.client.post(f"/api/nodes/{tag}/favorite", {"favorite": True})
                exp = srv1.client.get("/api/backup/export")
                self.assertEqual(exp.status, 200, exp.text)
                bundle = exp.data
                for k in ("version", "exported_at", "settings", "subscriptions"):
                    self.assertIn(k, bundle)

            with ServerHandle(demo=False) as srv2:
                assert srv2.client is not None
                imp = srv2.client.post("/api/backup/import", bundle)
                self.assertEqual(imp.status, 200, imp.text)
                self.assertTrue(imp.data.get("ok"), imp.data)
                self.assertEqual(len(srv2.client.get("/api/subscriptions").data["subscriptions"]), 1)
                self.assertTrue(srv2.client.get("/api/state").data["settings"].get("auto_connect"))
                self.assertIn(tag, srv2.client.get("/api/state").data["settings"].get("favorite_tags", []))


# ---------------------------------------------------------------------------
# E2E-F10 (Repo Docs, Redesigned Banners & Assets)
# ---------------------------------------------------------------------------
class TestTier1DocsAndAssets(unittest.TestCase):
    def test_f10_all_13_svgs_xml_and_rasterizable(self) -> None:
        for name, expected_size in asset_checks.EXPECTED_SVGS.items():
            res = asset_checks.validate_svg_file(asset_checks.ASSETS_DIR / name, expected_size)
            self.assertTrue(res["ok"], f"{name}: {res['errors']}")

    def test_f10_all_13_svgs_monochrome_graphite(self) -> None:
        for name in asset_checks.EXPECTED_SVGS:
            txt = (asset_checks.ASSETS_DIR / name).read_text(encoding="utf-8")
            pal = asset_checks.check_svg_monochrome_palette(txt)
            self.assertTrue(pal["ok"], f"{name}: {pal['errors']}")

    def test_f10_hero_banners_genuinely_redesigned(self) -> None:
        baseline = asset_checks.load_hero_baseline()
        for name in ("hero-ru.svg", "hero-en.svg"):
            res = asset_checks.check_hero_redesign(
                asset_checks.ASSETS_DIR / name,
                baseline[name],
                baseline["v1_forbidden_markers"],
            )
            self.assertTrue(res["ok"], f"{name}: {res['errors']}")

    def test_f10_social_preview_and_screenshots_valid_and_refreshed(self) -> None:
        res = asset_checks.validate_png_assets()
        self.assertTrue(res["ok"], res["errors"])

    def test_f10_markdown_links_badges_and_r1_r5_docs(self) -> None:
        res = asset_checks.validate_markdown_docs()
        self.assertTrue(res["ok"], res["errors"])
