"""Unit & static regression tests for warp/run.py, paths.py, warp/scripts/*, and app/window.py."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import APP_DIR, IsolatedEnvMixin, ROOT_DIR, SCRIPTS_DIR, WARP_DIR

import api_relay  # noqa: E402
import paths  # noqa: E402
import run as core  # noqa: E402
import window  # noqa: E402


class TestRotatorFixes(IsolatedEnvMixin, unittest.TestCase):
    def test_resolve_data_dir_precedence_and_root_guard_b5(self) -> None:
        # 1. SHLUZ_DATA_DIR wins
        self.assertEqual(paths.resolve_data_dir(), self.data_dir.resolve())

        # 2. XDG_DATA_HOME wins when SHLUZ_DATA_DIR unset
        os.environ.pop("SHLUZ_DATA_DIR", None)
        xdg = self.tmp_dir / "xdg_data"
        os.environ["XDG_DATA_HOME"] = str(xdg)
        self.assertEqual(paths.resolve_data_dir(), (xdg / "shluz").resolve())

        # 3. Root-owned /usr/lib/shluz guard: never fooled by euid == 0
        self.assertFalse(paths._is_dir_writable_by_real_user(Path("/usr/lib/shluz/warp")))

        fake_stat = mock.MagicMock()
        fake_stat.st_uid = 0
        fake_stat.st_gid = 0
        fake_stat.st_mode = 0o755
        with (
            mock.patch("os.geteuid", return_value=0),
            mock.patch.object(paths, "resolve_real_user", return_value=("qubert", self.tmp_dir, 1000, 1000)),
            mock.patch.object(Path, "stat", return_value=fake_stat),
            mock.patch.object(Path, "is_dir", return_value=True),
            mock.patch.object(Path, "exists", return_value=True),
        ):
            self.assertFalse(paths._is_dir_writable_by_real_user(self.tmp_dir))

    def test_process_manager_fd_cleanup_windows_stop_and_stale_pids_b12(self) -> None:
        pm = core.ProcessManager()
        log_file = self.data_dir / "logs" / "pm-test.log"

        # If Popen fails, stdout_f must still be closed (no fd leak)
        with mock.patch("subprocess.Popen", side_effect=OSError("spawn failed")):
            with self.assertRaises(OSError):
                pm.start("bad", ["nonexistent"], log_path=log_file)

        # Windows stop() branch must not raise AttributeError when os.killpg is absent
        fake_proc = mock.MagicMock()
        fake_proc.pid = 999999
        fake_proc.poll.return_value = None
        fake_proc.wait.return_value = 0
        pm.procs["winproc"] = fake_proc
        with mock.patch.object(core, "IS_WINDOWS", True):
            pm.stop("winproc")
        fake_proc.terminate.assert_called_once()

        # cleanup_stale_pids does not kill unrelated PIDs (e.g. current python test runner)
        pid_file = paths.build_paths()["PID_FILE"]
        paths.atomic_write_json(pid_file, {"bogus": os.getpid()})
        with mock.patch("os.kill") as kill_mock:
            pm.cleanup_stale_pids()
            kill_mock.assert_not_called()
        self.assertFalse(pid_file.exists())

    def test_wait_tcp_port_fails_fast_on_dead_proc_and_boot_warp_aborts_b11(self) -> None:
        dead_proc = mock.MagicMock()
        dead_proc.poll.return_value = 1
        t0 = time.monotonic()
        ok = core.wait_tcp_port(59999, seconds=5.0, proc=dead_proc)
        self.assertFalse(ok)
        self.assertLess(time.monotonic() - t0, 1.0)

        rot = core.Rotator(mode="warp", use_tun=False, max_tries=2, check_quota=False)
        usque_cfg = paths.build_paths()["USQUE_CFG"]
        paths.atomic_write_json(usque_cfg, {"dummy": True})
        with (
            mock.patch.object(rot, "ensure_hops_fresh"),
            mock.patch.object(rot, "start_warp_relay", return_value=True),
            mock.patch.object(rot, "start_usque", return_value=False),
            mock.patch.object(rot, "start_singbox") as sb_mock,
            mock.patch.object(rot.pm, "stop") as stop_mock,
        ):
            rot.relay_hops = ["direct"]
            self.assertFalse(rot.boot_warp())
            sb_mock.assert_not_called()
            stop_mock.assert_any_call("warp_relay")

    def test_build_singbox_config_selector_default_and_absolute_log_b2(self) -> None:
        entries = [
            {"tag": "n1", "outbound": {"type": "vless", "tag": "n1", "server": "1.1.1.1", "server_port": 443, "uuid": "u1"}},
            {"tag": "n2", "outbound": {"type": "vless", "tag": "n2", "server": "2.2.2.2", "server_port": 443, "uuid": "u2"}},
            # Duplicate tag should be deduplicated
            {"tag": "n2", "outbound": {"type": "vless", "tag": "n2", "server": "2.2.2.2", "server_port": 443, "uuid": "u2"}},
        ]
        cfg = core.build_singbox_config(mode="vless", use_tun=False, vless_entries=entries, default_tag="n2")
        selector = next(ob for ob in cfg["outbounds"] if ob.get("tag") == "proxy")
        self.assertEqual(selector["outbounds"], ["n1", "n2"])
        self.assertEqual(selector["default"], "n2")
        self.assertEqual(cfg["log"]["output"], str(paths.build_paths()["LOGS_DIR"] / "sing-box.log"))
        self.assertEqual([ib["type"] for ib in cfg["inbounds"]], ["mixed"])

    def test_rotator_excluded_countries_and_sweep_retention_b6_b7_b10(self) -> None:
        rot = core.Rotator(
            mode="auto",
            use_tun=False,
            max_tries=2,
            check_quota=False,
            excluded_countries=["FR"],
        )
        self.assertEqual(rot.excluded_countries, {"FR"})

        # B6: _sweep_live_vless retains offline nodes & records latencies
        nodes = [
            {"tag": "a", "name": "Node A", "outbound": {"type": "vless", "tag": "a", "server": "1.1.1.1", "server_port": 443, "uuid": "u1"}},
            {"tag": "b-timeout", "name": "Timeout B", "outbound": {"type": "vless", "tag": "b-timeout", "server": "2.2.2.2", "server_port": 443, "uuid": "u2"}},
        ]
        swept = rot._sweep_live_vless(nodes)
        self.assertEqual(len(swept), 2)
        self.assertTrue(swept[0]["live"])
        self.assertGreater(swept[0]["latency"], 0)
        self.assertFalse(swept[1]["live"])
        self.assertEqual(swept[1]["latency"], -1)
        self.assertEqual(swept[1]["health"]["status"], "timeout")

        # B10: auto mode resets active_mode to warp on startup() even after prior fallback
        rot.active_mode = "vless"
        with (
            mock.patch.object(rot, "boot_warp", return_value=False),
            mock.patch.object(rot, "has_proxy_nodes", return_value=True),
            mock.patch.object(rot, "load_proxy_entries", return_value=[]),
        ):
            rot.startup()
            self.assertEqual(rot.active_mode, "vless")

        # Next startup resets back to warp first
        with (
            mock.patch.object(rot, "boot_warp", return_value=True) as bw_mock,
            mock.patch.object(rot, "wait_warp_tunnel", return_value=core.ExitInfo("2a09::1", "2a09::1", "AMS", "NL", "on")),
        ):
            info = rot.startup()
            bw_mock.assert_called_once()
            self.assertIsNotNone(info)
            self.assertEqual(rot.active_mode, "warp")

    def test_log_rotation_and_api_relay_import_b13(self) -> None:
        log_path = self.data_dir / "logs" / "rotate-test.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("A" * 2048, encoding="utf-8")
        rotated = paths.rotate_log_if_needed(log_path, max_bytes=1024)
        self.assertTrue(rotated)
        self.assertFalse(log_path.exists())
        self.assertTrue(log_path.with_name("rotate-test.log.1").is_file())
        self.assertIsNone(api_relay.SERVER_CTX)

    def test_window_tray_bg_helper_b16(self) -> None:
        caller_tid = threading.get_ident()
        worker_tid: list[int] = []
        done = threading.Event()

        def _fn() -> None:
            worker_tid.append(threading.get_ident())
            done.set()

        t = window._run_tray_bg(_fn)
        self.assertTrue(done.wait(timeout=2.0))
        t.join(timeout=1.0)
        self.assertNotEqual(worker_tid[0], caller_tid)

    def test_dead_exit_memory_persists_and_prunes_expired(self) -> None:
        store = paths.build_paths()["CFGS_DIR"] / "dead-exits.json"
        core.mark_dead_exit("198.51.100.0/24", "quota", ttl=3600)
        self.assertGreater(core.dead_exit_until("198.51.100.0/24"), time.time())
        self.assertEqual(core.dead_exit_until(""), 0.0)
        summary = core.dead_exits_summary()
        self.assertEqual(summary["count"], 1)
        self.assertEqual(summary["items"]["198.51.100.0/24"]["reason"], "quota")
        self.assertTrue(store.is_file())

        data = json.loads(store.read_text(encoding="utf-8"))
        data["expired-block"] = {"until": time.time() - 10, "reason": "quota"}
        store.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(core.dead_exit_until("expired-block"), 0.0)
        self.assertEqual(core.dead_exits_summary()["count"], 1)
        self.assertEqual(core.clear_dead_exits(), 1)
        self.assertEqual(core.dead_exit_until("198.51.100.0/24"), 0.0)
        self.assertEqual(core.dead_exits_summary()["count"], 0)

    def test_tunnel_probe_and_measure_rtt_ms_helpers(self) -> None:
        with (
            mock.patch.object(core, "IS_WINDOWS", False),
            mock.patch("shutil.which", return_value="/usr/bin/curl"),
            mock.patch("subprocess.run", return_value=mock.MagicMock(stdout="204\n", returncode=0)) as run_mock,
        ):
            self.assertTrue(core.tunnel_probe(timeout=3))
            args = run_mock.call_args.args[0]
            self.assertIn("https://opencode.ai/zen/v1/models", args)
            self.assertIn("-x", args)
        with (
            mock.patch.object(core, "IS_WINDOWS", False),
            mock.patch("shutil.which", return_value="/usr/bin/curl"),
            mock.patch("subprocess.run", return_value=mock.MagicMock(stdout="000", returncode=0)),
        ):
            self.assertFalse(core.tunnel_probe())
        with (
            mock.patch.object(core, "IS_WINDOWS", False),
            mock.patch("shutil.which", return_value="/usr/bin/curl"),
            mock.patch("subprocess.run", return_value=mock.MagicMock(stdout="0.123\n", returncode=0)),
        ):
            self.assertEqual(core.measure_rtt_ms(), 123)
        with (
            mock.patch.object(core, "IS_WINDOWS", False),
            mock.patch("shutil.which", return_value="/usr/bin/curl"),
            mock.patch("subprocess.run", side_effect=OSError("no curl")),
        ):
            self.assertIsNone(core.measure_rtt_ms())

    def test_rotate_warp_skips_burned_exit_and_marks_quota_failure(self) -> None:
        rot = core.Rotator(mode="warp", use_tun=False, max_tries=1, check_quota=True)
        rot.relay_hops = ["direct"]
        rot.relay_idx = -1
        info = core.ExitInfo("203.0.113.7", "203.0.113.0", "FRA", "DE", "on", "direct")
        with (
            mock.patch.object(rot, "start_warp_relay", return_value=True),
            mock.patch.object(rot, "start_usque", return_value=True),
            mock.patch.object(rot, "wait_warp_tunnel", return_value=info),
            mock.patch.object(core, "drop_connections"),
            mock.patch.object(core, "test_quota", return_value=("quota", "free allowance spent")) as q_mock,
        ):
            self.assertIsNone(rot.rotate_warp())
            self.assertEqual(q_mock.call_count, 1)
            self.assertGreater(core.dead_exit_until("203.0.113.0"), time.time())
            # The burned /64 is skipped cheaply on the next rotation without probing.
            self.assertIsNone(rot.rotate_warp())
            self.assertEqual(q_mock.call_count, 1)

    def test_refresh_hops_uses_preproxy_only_when_tunnel_live(self) -> None:
        rot = core.Rotator(mode="warp", use_tun=False, max_tries=1, check_quota=False)
        fake_proc = mock.MagicMock()
        fake_proc.poll.return_value = 0
        fake_proc.communicate.return_value = ("", "")
        fake_proc.returncode = 0
        captured_env: list[dict[str, str]] = []

        def _fake_popen(_cmd, **kwargs):
            captured_env.append(kwargs.get("env") or {})
            return fake_proc

        with (
            mock.patch.object(core.subprocess, "Popen", side_effect=_fake_popen),
            mock.patch.object(rot, "load_relay_hops"),
        ):
            rot.pm.procs["sing-box"] = mock.MagicMock()
            with mock.patch.object(core, "tunnel_probe", return_value=True):
                self.assertTrue(rot.refresh_hops())
            self.assertEqual(captured_env[-1].get("SHLUZ_PREPROXY"), core.PROXY_URL)
            self.assertEqual(captured_env[-1].get("HTTPS_PROXY"), core.PROXY_URL)
            with mock.patch.object(core, "tunnel_probe", return_value=False):
                self.assertTrue(rot.refresh_hops())
            self.assertNotIn("SHLUZ_PREPROXY", captured_env[-1])
            self.assertNotIn("HTTPS_PROXY", captured_env[-1])

    def test_neutral_naming_audit_f15(self) -> None:
        self.assertFalse((SCRIPTS_DIR / "throne_vless.py").exists())
        forbidden_re = re.compile(
            r"Throne|throne_vless|throne_db|throne-[0-9]|agvpn|Shlyuz|OpenCode-WARP|Clash API|clash_port"
        )
        targets = [
            APP_DIR / "server.py",
            APP_DIR / "window.py",
            WARP_DIR / "run.py",
            *sorted(SCRIPTS_DIR.glob("*.py")),
        ]
        for path in targets:
            text = path.read_text(encoding="utf-8")
            m = forbidden_re.search(text)
            if m is not None:
                self.fail(f"Forbidden token {m.group(0)!r} found in {path}")


if __name__ == "__main__":
    unittest.main()
