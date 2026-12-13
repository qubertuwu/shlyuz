"""Harness self-verification suite (--self-check)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.e2e import asset_checks
from tests.e2e.helpers import (
    E2E_DIR,
    FIXTURES_DIR,
    SUB_FIXTURES_DIR,
    ApiClient,
    MockSubServer,
    ServerHandle,
)


class TestHarnessSelfCheck(unittest.TestCase):
    def test_fixtures_present_and_valid(self) -> None:
        self.assertTrue((FIXTURES_DIR / "hero_baseline.json").is_file())
        baseline = asset_checks.load_hero_baseline()
        self.assertIn("hero-ru.svg", baseline)
        self.assertIn("hero-en.svg", baseline)
        for name in (
            "sub_uri_list.txt",
            "sub_base64.txt",
            "sub_base64_unpadded.txt",
            "sub_json.json",
            "sub_clash.yaml",
            "sub_malformed.txt",
            "sub_empty.txt",
        ):
            self.assertTrue((SUB_FIXTURES_DIR / name).is_file(), f"Missing fixture {name}")

    def test_mock_sub_server_routes_and_headers(self) -> None:
        with MockSubServer() as mock:
            client = ApiClient(mock.base_url, "")
            for route in ("/sub/base64", "/sub/uri-list", "/sub/json", "/sub/clash-yaml", "/sub/empty", "/sub/malformed"):
                resp = client.get_raw(route)
                self.assertEqual(resp.status, 200, route)
            b64_resp = client.get_raw("/sub/base64")
            self.assertIn("subscription-userinfo", b64_resp.headers)
            self.assertIn("profile-title", b64_resp.headers)
            self.assertEqual(client.get_raw("/sub/500").status, 500)
            self.assertEqual(client.get_raw("/sub/404").status, 404)
            over = client.get_raw("/sub/oversized")
            self.assertEqual(over.status, 200)
            self.assertGreater(len(over.text), 5 * 1024 * 1024)
            mock.mutable_version = 1
            v1 = client.get_raw("/sub/mutable").text
            mock.mutable_version = 2
            v2 = client.get_raw("/sub/mutable").text
            self.assertNotEqual(v1, v2)
            self.assertGreaterEqual(len(mock.requests), 10)

    def test_demo_server_lifecycle_auth_and_sse(self) -> None:
        with ServerHandle(demo=True) as srv:
            assert srv.client is not None
            self.assertTrue(srv.token)
            unauth = srv.client.get("/api/state", token=None)
            self.assertEqual(unauth.status, 401)
            auth = srv.client.get("/api/state")
            self.assertEqual(auth.status, 200)
            self.assertIsInstance(auth.data, dict)
            with srv.sse() as sse:
                ev1 = sse.next_event("state", timeout=4.0)
                ev2 = sse.next_event("metrics", timeout=4.0)
                self.assertIsInstance(ev1.data, dict)
                self.assertIsInstance(ev2.data, dict)
        srv.assert_clean_stderr()

    def test_browser_probe_self_check(self) -> None:
        with ServerHandle(demo=True) as srv:
            proc = subprocess.run(
                ["node", str(E2E_DIR / "browser_probe.mjs"), "--url", srv.base_url, "--self-check"],
                capture_output=True,
                text=True,
                timeout=45,
            )
            self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}\nstdout={proc.stdout}")
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["ok"], payload)
            self.assertEqual(payload["data"]["tabsVisited"], 5)
            self.assertTrue(payload["data"]["reducedMotionOk"])
        srv.assert_clean_stderr()

    def test_webkit_probe_self_check(self) -> None:
        with ServerHandle(demo=True) as srv:
            proc = subprocess.run(
                [sys.executable, str(E2E_DIR / "webkit_probe.py"), "--url", srv.base_url, "--self-check"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}\nstdout={proc.stdout}")
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["ok"], payload)
            self.assertIn("2.", payload["webkitVersion"])
        srv.assert_clean_stderr()

    def test_asset_checks_self_check(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(E2E_DIR / "asset_checks.py"), "--self-check"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}\nstdout={proc.stdout}")
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"], payload)
        self.assertTrue(payload["synthetic_color_swap_rejected"])
        self.assertTrue(payload["neutrality_selftest"])
