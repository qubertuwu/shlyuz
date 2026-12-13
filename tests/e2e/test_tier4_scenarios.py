"""Tier 4 Real-World End-to-End Application Scenarios (>=6 scenarios)."""

from __future__ import annotations

import json
import subprocess
import sys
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


class TestTier4Scenarios(unittest.TestCase):
    def test_t4_scenario1_cold_start_daily_workflow_chromium_and_restart(self) -> None:
        """Scenario 1: Cold start -> inspect Cyrillic overview -> add sub -> check -> favorite fastest -> connect -> restart."""
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            # 1. Inspect cold-start overview in Chromium
            audit = _run_browser_probe(srv.base_url, mode="audit")
            self.assertTrue(audit["ok"], audit)
            self.assertTrue(audit["data"]["overviewMetrics"]["idlePhraseCheck"]["hasSpaced"])
            self.assertFalse(audit["data"]["overviewMetrics"]["idlePhraseCheck"]["hasCollapsed"])

            # 2. Add subscription via UI in Chromium, trigger health check, reload
            sub_ui = _run_browser_probe(
                srv.base_url,
                mode="subscriptions",
                extra_args=["--sub-url", mock.url("/sub/base64"), "--sub-name", "Daily Sub"],
            )
            self.assertTrue(sub_ui["ok"] and sub_ui["data"]["ok"], sub_ui)
            self.assertTrue(sub_ui["data"]["checkTriggered"], sub_ui["data"])
            self.assertTrue(sub_ui["data"]["hasHealthBadges"], sub_ui["data"])

            # 3. Verify health, favorite fastest node, connect fastest
            srv.client.wait_until_idle(timeout=8.0)
            subs = srv.client.get("/api/subscriptions").data["subscriptions"]
            sub_id = subs[0]["id"]
            srv.client.post("/api/nodes/check", {"sub_id": sub_id})
            srv.client.wait_until_idle(timeout=8.0)
            fast = srv.client.post("/api/nodes/connect-fastest", {"sub_id": sub_id})
            self.assertEqual(fast.status, 200, fast.text)
            self.assertTrue(fast.data.get("ok"), fast.data)
            tag = fast.data["tag"]
            srv.client.post("/api/stop")
            srv.client.post(f"/api/nodes/{tag}/favorite", {"favorite": True})

            # 4. Restart server with same SHLUZ_DATA_DIR and confirm full persistence
            srv.restart()
            assert srv.client is not None
            subs = srv.client.get("/api/subscriptions").data["subscriptions"]
            self.assertEqual(len(subs), 1)
            st = srv.client.get("/api/state").data
            self.assertIn(tag, st["settings"].get("favorite_tags", []))
        srv.assert_clean_stderr()

    def test_t4_scenario2_linux_gtk3_webkit2_real_render_audit(self) -> None:
        """Scenario 2: Real Linux GTK3 + WebKit2 4.1 visual & interaction audit."""
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            srv.client.post("/api/stop")
            proc = subprocess.run(
                [sys.executable, str(E2E_DIR / "webkit_probe.py"), "--url", srv.base_url],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}\nstdout={proc.stdout}")
            wk = json.loads(proc.stdout)
            self.assertTrue(wk["ok"], wk)
            d = wk["data"]
            # Cyrillic spacing
            self.assertTrue(d["idlePhraseCheck"]["hasSpaced"], d["idlePhraseCheck"])
            self.assertFalse(d["idlePhraseCheck"]["hasCollapsed"], d["idlePhraseCheck"])
            for g in d["idlePhraseCheck"]["gaps"]:
                self.assertTrue(g["px"] >= 2.5 or g.get("wrapped"), g)
            # Dark custom dropdown / no white <select>
            if d["nodesSelects"]:
                for s in d["nodesSelects"]:
                    self.assertEqual(s["appearance"], "none", s)
                    self.assertLess(s["bgLuminance"], 0.08, s)
                    self.assertGreaterEqual(s["contrast"], 4.5, s)
            else:
                dd = d["nodesDropdown"]
                self.assertIsNotNone(dd, "No custom dropdown found on Серверы in WebKit2")
                ts = dd.get("triggerStyles") or dd
                ms = dd.get("menuStyles")
                self.assertLess(ts["bgLuminance"], 0.08, ts)
                self.assertGreaterEqual(ts["contrast"], 4.5, ts)
                self.assertIsNotNone(ms, f"WebKit2 custom dropdown menu did not open: {dd}")
                self.assertGreaterEqual(ms["optionCount"], 1, ms)
                self.assertLess(ms["bgLuminance"], 0.08, ms)
                self.assertGreaterEqual(ms["contrast"], 4.5, ms)
            # Dark divide borders
            borders = d["rowBorders"] + d["divideBorders"]
            self.assertGreater(len(borders), 0, "Expected WebKit2 row/divide borders")
            for b in borders:
                rgb = b["rgb"]
                self.assertIsNotNone(rgb, b)
                self.assertTrue(rgb["r"] <= 75 and rgb["g"] <= 75 and rgb["b"] <= 75, f"Bright border: {b}")
            # Local Cyrillic+Latin fonts
            self.assertEqual(wk["externalRequests"], [])
            joined_fonts = " ".join(d["loadedFontFamilies"]).lower()
            self.assertTrue("inter" in joined_fonts or "jetbrains" in joined_fonts, d["loadedFontFamilies"])
            # All 5 tabs switch smoothly and stay neutral
            for tab, info in d["tabNav"].items():
                self.assertTrue(info["clicked"] and info["active"], f"{tab}: {info}")
            for tab, txt in d["tabTexts"].items():
                self.assertEqual(find_forbidden_public_tokens(txt), [], f"Leak in {tab}")
        srv.assert_clean_stderr()

    def test_t4_scenario3_multi_format_subscription_ingestion_and_resilience(self) -> None:
        """Scenario 3: Multi-format Base64 + Clash YAML + failing upstream + excluded country + connect fastest."""
        raw_yaml = (SUB_FIXTURES_DIR / "sub_clash.yaml").read_text(encoding="utf-8")
        with MockSubServer() as mock, ServerHandle(demo=False) as srv:
            assert srv.client is not None
            srv.client.post("/api/settings", {"excluded_countries": []})
            r1 = srv.client.post("/api/subscriptions", {"name": "B64", "url": mock.url("/sub/base64")})
            r2 = srv.client.post("/api/subscriptions", {"name": "YAML", "raw_content": raw_yaml})
            r3 = srv.client.post("/api/subscriptions", {"name": "MutLaterFail", "url": mock.url("/sub/mutable")})
            self.assertEqual(r1.status, 200)
            self.assertEqual(r2.status, 200)
            self.assertEqual(r3.status, 200)

            # Now break /sub/mutable upstream before refresh-all
            mock.set_route("/sub/mutable", status=500, body="Upstream 500")
            ref_all = srv.client.post("/api/subscriptions/refresh-all")
            self.assertEqual(ref_all.status, 200, ref_all.text)
            self.assertGreaterEqual(ref_all.data.get("updated", 0), 1)
            self.assertGreaterEqual(len(ref_all.data.get("errors", [])), 1)

            sub_id_b64 = r1.data["subscription"]["id"]
            srv.client.post("/api/nodes/check", {"sub_id": sub_id_b64})
            srv.client.wait_until_idle(timeout=8.0)
            srv.client.post("/api/settings", {"excluded_countries": ["RU", "DE"]})
            fast = srv.client.post("/api/nodes/connect-fastest", {"sub_id": sub_id_b64})
            self.assertEqual(fast.status, 200, fast.text)
            self.assertTrue(fast.data.get("ok"), fast.data)
            nodes = {n["tag"]: n for n in srv.client.get("/api/nodes").data["nodes"]}
            self.assertNotIn(nodes[fast.data["tag"]]["country"], ("RU", "DE"))
            srv.client.post("/api/stop")
        srv.assert_clean_stderr()

    def test_t4_scenario4_backup_export_import_fresh_data_dir_recovery(self) -> None:
        """Scenario 4: Configure settings + sub + favorites -> export backup -> fresh SHLUZ_DATA_DIR -> import."""
        with MockSubServer() as mock:
            with ServerHandle(demo=False) as srv1:
                assert srv1.client is not None
                srv1.client.post(
                    "/api/settings",
                    {"auto_connect": True, "auto_reset_quota": True, "excluded_countries": ["RU", "IR"], "max_tries": 7},
                )
                srv1.client.post("/api/subscriptions", {"name": "RecoverySub", "url": mock.url("/sub/uri-list")})
                tag = srv1.client.get("/api/nodes").data["nodes"][0]["tag"]
                srv1.client.post(f"/api/nodes/{tag}/favorite", {"favorite": True})
                bundle = srv1.client.get("/api/backup/export").data
            srv1.assert_clean_stderr()

            with ServerHandle(demo=False) as srv2:
                assert srv2.client is not None
                imp = srv2.client.post("/api/backup/import", bundle)
                self.assertEqual(imp.status, 200, imp.text)
                self.assertTrue(imp.data.get("ok"), imp.data)
                st = srv2.client.get("/api/state").data
                self.assertTrue(st["settings"]["auto_connect"])
                self.assertTrue(st["settings"]["auto_reset_quota"])
                self.assertEqual(st["settings"]["excluded_countries"], ["RU", "IR"])
                self.assertEqual(st["settings"]["max_tries"], 7)
                self.assertIn(tag, st["settings"]["favorite_tags"])
                self.assertEqual(len(srv2.client.get("/api/subscriptions").data["subscriptions"]), 1)
                sub_nodes = [n for n in srv2.client.get("/api/nodes").data["nodes"] if n.get("source_type") == "subscription"]
                self.assertGreaterEqual(len(sub_nodes), 4)
            srv2.assert_clean_stderr()

    def test_t4_scenario5_error_quota_and_sse_stream_recovery_journey(self) -> None:
        """Scenario 5: Trigger real error state -> verify localized UI -> recover via mode/rotate & SSE with zero errors."""
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            with srv.sse() as sse:
                init_state = sse.next_event("state", timeout=4.0)
                self.assertEqual(init_state.data["app_name"], "Shluz")

                # Trigger invalid requests + real tunnel error state + SSE recovery
                self.assertEqual(srv.client.request("POST", "/api/settings", raw_body=b"{invalid").status, 400)
                self.assertEqual(srv.client.post("/api/settings", {"max_tries": 0}).status, 400)
                self.assertEqual(srv.client.post("/api/rotate", {"nodeTag": "nonexistent-node-tag-e2e"}).status, 200)
                err_state = srv.client.wait_until_idle(timeout=5.0)
                self.assertEqual(err_state["status"], "error", err_state)

                pw_err = _run_browser_probe(srv.base_url, mode="audit")
                self.assertTrue(pw_err["ok"], pw_err)
                ov_main = pw_err["data"]["allMainTexts"]["Обзор"]
                self.assertIn("ошибка туннеля", ov_main.lower())
                self.assertIn("не найден", ov_main.lower())

                # Recover via mode switch & rotate -> connected, then stop cleanly
                self.assertEqual(srv.client.post("/api/mode", {"mode": "warp"}).status, 200)
                self.assertEqual(srv.client.post("/api/rotate", {}).status, 200)
                rec_state = srv.client.wait_until_idle(timeout=5.0)
                self.assertEqual(rec_state["status"], "connected", rec_state)
                self.assertEqual(srv.client.post("/api/stop").status, 200)

                events = sse.collect(duration=1.0)
                state_events = [e.data for e in events if e.event == "state"]
                self.assertGreaterEqual(len(state_events), 1, "SSE stopped emitting after error/mode transitions")

            pw = _run_browser_probe(srv.base_url, mode="audit")
            self.assertTrue(pw["ok"], pw)
        srv.assert_clean_stderr()

    def test_t4_scenario6_repository_docs_banners_and_neutrality_audit(self) -> None:
        """Scenario 6: Full repo docs, 13 monochrome SVGs, distinct hero redesign, PNG screenshots, neutrality."""
        baseline = asset_checks.load_hero_baseline()
        for name, expected_size in asset_checks.EXPECTED_SVGS.items():
            svg_path = asset_checks.ASSETS_DIR / name
            val = asset_checks.validate_svg_file(svg_path, expected_size)
            self.assertTrue(val["ok"], f"{name}: {val['errors']}")
            pal = asset_checks.check_svg_monochrome_palette(svg_path.read_text(encoding="utf-8"))
            self.assertTrue(pal["ok"], f"{name}: {pal['errors']}")
            hits = asset_checks.scan_neutrality(svg_path.read_text(encoding="utf-8"), scope="public")
            self.assertEqual(hits, [], f"{name}: {hits}")

        for hero in ("hero-ru.svg", "hero-en.svg"):
            redesign = asset_checks.check_hero_redesign(
                asset_checks.ASSETS_DIR / hero,
                baseline[hero],
                baseline["v1_forbidden_markers"],
            )
            self.assertTrue(redesign["ok"], f"{hero}: {redesign['errors']}")

        png_res = asset_checks.validate_png_assets(baseline)
        self.assertTrue(png_res["ok"], png_res["errors"])

        doc_res = asset_checks.validate_markdown_docs(ROOT_DIR)
        self.assertTrue(doc_res["ok"], doc_res["errors"])

        for rel in ("README.md", "README.en.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "NOTICE", "docs/ARCHITECTURE.md", "docs/ARCHITECTURE.en.md"):
            hits = asset_checks.scan_neutrality((ROOT_DIR / rel).read_text(encoding="utf-8"), scope="docs")
            self.assertEqual(hits, [], f"Neutrality violation in {rel}: {hits}")
