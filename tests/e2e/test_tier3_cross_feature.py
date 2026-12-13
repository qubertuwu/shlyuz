"""Tier 3 E2E Cross-Feature Pairwise Combination Tests (>=10 tests)."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import unittest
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


class TestTier3CrossFeature(unittest.TestCase):
    def test_t3_01_sub_crud_x_excluded_countries_x_connect_fastest(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/settings", {"excluded_countries": []})
            add = srv.client.post("/api/subscriptions", {"name": "MultiCC", "url": mock.url("/sub/uri-list")})
            sub_id = add.data["subscription"]["id"]
            srv.client.post("/api/nodes/check", {"sub_id": sub_id})
            srv.client.wait_until_idle(timeout=8.0)
            srv.client.post("/api/settings", {"excluded_countries": ["RU", "DE"]})
            res = srv.client.post("/api/nodes/connect-fastest", {"sub_id": sub_id})
            self.assertEqual(res.status, 200, res.text)
            self.assertTrue(res.data.get("ok"), res.data)
            nodes = {n["tag"]: n for n in srv.client.get("/api/nodes").data["nodes"]}
            chosen = nodes[res.data["tag"]]
            self.assertNotIn(chosen["country"], ("RU", "DE"))
            srv.client.post("/api/stop")
        srv.assert_clean_stderr()

    def test_t3_02_sub_refresh_x_favorites_preservation(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            mock.mutable_version = 1
            add = srv.client.post("/api/subscriptions", {"name": "MutFav", "url": mock.url("/sub/mutable")})
            sub_id = add.data["subscription"]["id"]
            nodes_v1 = srv.client.get("/api/nodes").data["nodes"]
            de_node = next(n for n in nodes_v1 if "Alpha" in n["name"])
            srv.client.post(f"/api/nodes/{de_node['tag']}/favorite", {"favorite": True})

            mock.mutable_version = 2
            srv.client.post(f"/api/subscriptions/{sub_id}/refresh")
            nodes_v2 = srv.client.get("/api/nodes").data["nodes"]
            surviving = next(n for n in nodes_v2 if n["tag"] == de_node["tag"])
            self.assertTrue(surviving.get("favorite"), "Favorite flag lost after subscription refresh")
            self.assertTrue(any("Gamma" in n["name"] for n in nodes_v2))
        srv.assert_clean_stderr()

    def test_t3_03_health_check_x_fastest_x_restart_persistence(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            add = srv.client.post("/api/subscriptions", {"name": "PersistAll", "url": mock.url("/sub/base64")})
            sub_id = add.data["subscription"]["id"]
            srv.client.post("/api/nodes/check", {"sub_id": sub_id})
            srv.client.wait_until_idle(timeout=8.0)
            fast = srv.client.post("/api/nodes/connect-fastest", {"sub_id": sub_id})
            self.assertTrue(fast.data.get("ok"), fast.data)
            chosen_tag = fast.data["tag"]
            srv.client.post("/api/stop")
            srv.client.post(f"/api/nodes/{chosen_tag}/favorite", {"favorite": True})
            srv.restart()
            assert srv.client is not None
            st = srv.client.get("/api/state").data
            self.assertIn(chosen_tag, st["settings"].get("favorite_tags", []))
            nodes = {n["tag"]: n for n in srv.client.get("/api/nodes").data["nodes"]}
            self.assertEqual(nodes[chosen_tag]["health"]["status"], "ok")
        srv.assert_clean_stderr()

    def test_t3_04_backup_import_x_sse_broadcast(self) -> None:
        raw_json = (SUB_FIXTURES_DIR / "sub_json.json").read_text(encoding="utf-8")
        with ServerHandle(demo=False) as srv1:
            assert srv1.client is not None
            srv1.client.post("/api/subscriptions", {"name": "SSESub", "raw_content": raw_json})
            bundle = srv1.client.get("/api/backup/export").data

        with ServerHandle(demo=False) as srv2:
            assert srv2.client is not None
            with srv2.sse() as sse:
                _ = sse.next_event("state", timeout=4.0)
                imp = srv2.client.post("/api/backup/import", bundle)
                self.assertEqual(imp.status, 200, imp.text)
                events = sse.collect(duration=1.2)
                names = {e.event for e in events}
                self.assertTrue("subscriptions" in names or "nodes" in names or "state" in names, names)
        srv2.assert_clean_stderr()

    def test_t3_05_slow_upstream_refresh_x_concurrent_telemetry_api(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            results: list[int] = []

            def _slow_add() -> None:
                r = srv.client.post("/api/subscriptions", {"name": "SlowT3", "url": mock.url("/sub/slow?delay=3")}, timeout=10.0)
                results.append(r.status)

            t = threading.Thread(target=_slow_add, daemon=True)
            t.start()
            time.sleep(0.1)
            t0 = time.monotonic()
            st = srv.client.get("/api/state", timeout=2.0)
            mt = srv.client.get("/api/metrics", timeout=2.0)
            dt = time.monotonic() - t0
            self.assertEqual(st.status, 200)
            self.assertEqual(mt.status, 200)
            self.assertLess(dt, 0.5)
            t.join(timeout=8.0)
            self.assertEqual(len(results), 1)
        srv.assert_clean_stderr()

    def test_t3_06_chromium_subscriptions_ui_x_health_x_persistence(self) -> None:
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            res = _run_browser_probe(
                srv.base_url,
                mode="subscriptions",
                extra_args=["--sub-url", mock.url("/sub/uri-list"), "--sub-name", "UI Sub", "--delete-after"],
            )
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["data"]["ok"], res["data"])
            self.assertTrue(res["data"]["checkTriggered"], "Health check button not found/triggered")
            self.assertTrue(res["data"]["hasHealthBadges"], "Health check badges (Живой/Офлайн/ms) missing in UI")
            self.assertTrue(res["data"]["refreshTriggered"], "Subscription refresh button not found/triggered in UI")
            self.assertIn("Германия", res["data"]["afterReloadText"])
            self.assertTrue(res["data"]["deleteTriggered"], "Subscription delete button not found/triggered in UI")
            self.assertEqual(srv.client.get("/api/subscriptions").data["subscriptions"], [])
        srv.assert_clean_stderr()

    def test_t3_07_sub_import_x_health_check_x_neutral_ui_and_api(self) -> None:
        raw_yaml = (SUB_FIXTURES_DIR / "sub_clash.yaml").read_text(encoding="utf-8")
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/subscriptions", {"name": "Base64", "url": mock.url("/sub/base64")})
            srv.client.post("/api/subscriptions", {"name": "YAML", "raw_content": raw_yaml})
            srv.client.post("/api/nodes/check", {})
            srv.client.wait_until_idle(timeout=8.0)
            nodes_txt = srv.client.get("/api/nodes").text.replace(str(ROOT_DIR), "<ROOT>")
            self.assertEqual(find_forbidden_public_tokens(nodes_txt), [])
            pw = _run_browser_probe(srv.base_url, mode="audit")
            self.assertTrue(pw["ok"], pw)
            for tab, txt in pw["data"]["allTexts"].items():
                self.assertEqual(find_forbidden_public_tokens(txt), [], f"Leak on {tab}")
        srv.assert_clean_stderr()

    def test_t3_08_cyrillic_typography_x_reduced_motion_x_dark_controls(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            pw_rm = _run_browser_probe(srv.base_url, mode="reduced-motion", extra_args=["--reduced-motion"])
            srv.client.post("/api/stop")
            srv.client.wait_until_idle(timeout=5.0)
            pw = _run_browser_probe(srv.base_url, mode="audit")
            self.assertTrue(pw["ok"] and pw_rm["ok"])
            self.assertFalse(pw["data"]["overviewMetrics"]["idlePhraseCheck"]["hasCollapsed"])
            self.assertTrue(pw_rm["data"]["reducedMotionMatches"])
            dd = pw["data"]["dropdownCheck"]
            self.assertNotEqual(dd.get("kind"), "none_found", f"No dropdown found on Серверы: {dd}")
            if dd["kind"] == "native_select":
                for s in dd.get("selects") or [dd]:
                    self.assertEqual(s.get("appearance"), "none", s)
                    self.assertLess(s["bgLuminance"], 0.08, s)
                    self.assertGreaterEqual(s["contrast"], 4.5, s)
            else:
                self.assertEqual(dd["kind"], "custom_dropdown", dd)
                ts = dd.get("triggerStyles")
                ms = dd.get("menuStyles")
                self.assertIsNotNone(ts, dd)
                self.assertIsNotNone(ms, dd)
                self.assertLess(ts["bgLuminance"], 0.08, ts)
                self.assertGreaterEqual(ts["contrast"], 4.5, ts)
                self.assertLess(ms["bgLuminance"], 0.08, ms)
                self.assertGreaterEqual(ms["contrast"], 4.5, ms)

    def test_t3_09_webkit2_typography_x_cyrillic_spacing_x_dark_borders(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            srv.client.post("/api/stop")
            srv.client.wait_until_idle(timeout=5.0)
            proc = subprocess.run(
                [sys.executable, str(E2E_DIR / "webkit_probe.py"), "--url", srv.base_url],
                capture_output=True,
                text=True,
                timeout=30,
            )
            wk = json.loads(proc.stdout)
            self.assertTrue(wk["ok"], wk)
            chk = wk["data"]["idlePhraseCheck"]
            self.assertTrue(chk["hasSpaced"] and not chk["hasCollapsed"], chk)
            self.assertTrue(all(g["px"] >= 2.5 or g.get("wrapped") for g in chk["gaps"]), chk)
            selects = wk["data"]["nodesSelects"]
            if selects:
                for s in selects:
                    self.assertEqual(s["appearance"], "none", s)
                    self.assertLess(s["bgLuminance"], 0.08, s)
                    self.assertGreaterEqual(s["contrast"], 4.5, s)
            else:
                dd = wk["data"]["nodesDropdown"]
                self.assertIsNotNone(dd, "No custom dropdown found on Серверы in WebKit2")
                ts = dd.get("triggerStyles") or dd
                ms = dd.get("menuStyles")
                self.assertLess(ts["bgLuminance"], 0.08, ts)
                self.assertGreaterEqual(ts["contrast"], 4.5, ts)
                self.assertIsNotNone(ms, f"WebKit2 dropdown menu did not open: {dd}")
                self.assertLess(ms["bgLuminance"], 0.08, ms)
                self.assertGreaterEqual(ms["contrast"], 4.5, ms)
            borders = wk["data"]["rowBorders"] + wk["data"]["divideBorders"]
            self.assertGreater(len(borders), 0, "Expected WebKit2 row/divide borders")
            for b in borders:
                rgb = b["rgb"]
                self.assertIsNotNone(rgb, b)
                self.assertTrue(rgb["r"] <= 75 and rgb["g"] <= 75 and rgb["b"] <= 75, f"Bright border: {b}")

    def test_t3_10_qol_controls_x_shortcut_guard_x_dark_theme(self) -> None:
        with ServerHandle(demo=True) as srv:
            qol = _run_browser_probe(srv.base_url, mode="qol")
            sc = _run_browser_probe(srv.base_url, mode="shortcuts")
            self.assertTrue(qol["ok"] and qol["data"]["ok"], qol)
            self.assertTrue(sc["ok"] and sc["data"]["ok"], sc)
            self.assertEqual(sc["data"]["typedValue"], "rqumc")
        srv.assert_clean_stderr()
