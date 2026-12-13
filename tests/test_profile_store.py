"""Unit tests for warp/scripts/profile_store.py (F1, F15, B1, B7)."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import sqlite3
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import IsolatedEnvMixin

import profile_store  # noqa: E402

VALID_PUBKEY = base64.urlsafe_b64encode(b"A" * 32).decode("ascii").rstrip("=")
SHORT_PUBKEY = base64.urlsafe_b64encode(b"B" * 16).decode("ascii").rstrip("=")


def _create_profiles_db(path: Path, rows: list[tuple[int, str, str, int, str, str]]) -> None:
    con = sqlite3.connect(str(path))
    con.execute(
        "CREATE TABLE profiles (id INTEGER PRIMARY KEY, type TEXT, name TEXT, latency INTEGER, test_country TEXT, outbound_json TEXT)"
    )
    con.executemany(
        "INSERT INTO profiles (id, type, name, latency, test_country, outbound_json) VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )
    con.commit()
    con.close()


class TestProfileStore(IsolatedEnvMixin, unittest.TestCase):
    def test_load_local_profiles_max_items_and_neutral_tags(self) -> None:
        db_path = self.data_dir / "local-profiles.db"
        vless_1 = json.dumps({
            "type": "vless",
            "server": "1.2.3.4",
            "server_port": 443,
            "uuid": "11111111-1111-1111-1111-111111111111",
            "domain_strategy": "prefer_ipv4",
            "tls": {"enabled": True, "server_name": "edge.example.com", "reality": {"enabled": True, "public_key": VALID_PUBKEY}},
        })
        vless_2 = json.dumps({
            "type": "vless",
            "server": "1.2.3.5",
            "server_port": 443,
            "uuid": "22222222-2222-2222-2222-222222222222",
        })
        trojan_1 = json.dumps({
            "type": "trojan",
            "server": "1.2.3.6",
            "server_port": 443,
            "password": "secret",
        })
        _create_profiles_db(
            db_path,
            [
                (10, "vless", "DE Edge", 85, "DE", vless_1),
                (11, "vless", "NL Edge", 120, "NL", vless_2),
                (12, "trojan", "JP Trojan", 95, "JP", trojan_1),
            ],
        )

        # B1: max_items keyword works cleanly
        entries = profile_store.load_local_profiles(db_path, vless_only=False, max_items=2, shuffle=False)
        self.assertEqual(len(entries), 2)
        for e in entries:
            self.assertTrue(e["tag"].startswith("local-"))
            self.assertEqual(e["outbound"]["tag"], e["tag"])
            self.assertNotIn("throne", e["tag"].lower())
            self.assertNotIn("domain_strategy", e["outbound"])
            self.assertEqual(e["source_type"], "local_db")

    def test_latency_tier_ordering_before_dedup(self) -> None:
        db_path = self.data_dir / "dedup.db"
        same_ep = json.dumps({
            "type": "vless",
            "server": "9.9.9.9",
            "server_port": 443,
            "uuid": "11111111-1111-1111-1111-111111111111",
        })
        _create_profiles_db(
            db_path,
            [
                (1, "vless", "Dead row", -1, "US", same_ep),
                (2, "vless", "Untested row", 0, "US", same_ep),
                (3, "vless", "Working row", 75, "US", same_ep),
            ],
        )
        entries = profile_store.load_local_profiles(db_path, max_items=10, shuffle=False)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["id"], 3)
        self.assertEqual(entries[0]["latency"], 75)
        self.assertTrue(entries[0]["live"])

    def test_dynamic_excluded_countries(self) -> None:
        db_path = self.data_dir / "countries.db"
        ru_out = json.dumps({"type": "vless", "server": "1.1.1.1", "server_port": 443, "uuid": "u1"})
        de_out = json.dumps({"type": "vless", "server": "2.2.2.2", "server_port": 443, "uuid": "u2"})
        nl_out = json.dumps({"type": "vless", "server": "3.3.3.3", "server_port": 443, "uuid": "u3"})
        _create_profiles_db(
            db_path,
            [
                (1, "vless", "Moscow RU", 50, "RU", ru_out),
                (2, "vless", "Frankfurt DE", 60, "DE", de_out),
                (3, "vless", "Amsterdam NL", 70, "NL", nl_out),
            ],
        )
        default_res = profile_store.load_local_profiles(db_path, shuffle=False)
        self.assertEqual([e["country"] for e in default_res], ["DE", "NL"])

        custom_res = profile_store.load_local_profiles(db_path, excluded_countries=["DE"], shuffle=False)
        self.assertEqual([e["country"] for e in custom_res], ["RU", "NL"])

        none_excl = profile_store.load_local_profiles(db_path, excluded_countries=[], shuffle=False)
        self.assertEqual(len(none_excl), 3)

    def test_legacy_json_vless_conversion_and_validation(self) -> None:
        valid_obj = {
            "protocol": "vless",
            "settings": {"address": "edge.example.com", "port": 443, "id": "uuid-1", "flow": "xtls-rprx-vision"},
            "streamSettings": {
                "network": "raw",
                "security": "reality",
                "realitySettings": {"publicKey": VALID_PUBKEY, "serverName": "cdn.example.com", "shortId": "abcd"},
            },
        }
        out = profile_store.convert_legacy_json_vless(valid_obj, "local-42")
        self.assertIsNotNone(out)
        assert out is not None
        self.assertEqual(out["tag"], "local-42")
        self.assertEqual(out["tls"]["reality"]["public_key"], VALID_PUBKEY)
        self.assertEqual(out["flow"], "xtls-rprx-vision")

        bad_key_obj = {
            "protocol": "vless",
            "settings": {"address": "edge.example.com", "port": 443, "id": "uuid-1"},
            "streamSettings": {
                "network": "tcp",
                "security": "reality",
                "realitySettings": {"publicKey": SHORT_PUBKEY, "serverName": "cdn.example.com"},
            },
        }
        self.assertIsNone(profile_store.convert_legacy_json_vless(bad_key_obj, "local-43"))

        bad_transport_obj = {
            "protocol": "vless",
            "settings": {"address": "edge.example.com", "port": 443, "id": "uuid-1"},
            "streamSettings": {"network": "xhttp", "security": "none"},
        }
        self.assertIsNone(profile_store.convert_legacy_json_vless(bad_transport_obj, "local-44"))

    def test_missing_or_corrupt_db_returns_empty(self) -> None:
        self.assertEqual(profile_store.load_local_profiles(self.data_dir / "missing.db"), [])
        corrupt = self.data_dir / "corrupt.db"
        corrupt.write_text("not sqlite", encoding="utf-8")
        self.assertEqual(profile_store.load_local_profiles(corrupt), [])

    def test_find_local_profiles_db_env_and_data_dir(self) -> None:
        db_local = self.data_dir / "local-profiles.db"
        db_local.write_bytes(b"")
        found, is_legacy = profile_store.find_local_profiles_db(real_home=self.tmp_dir, data_dir=self.data_dir)
        self.assertEqual(found, db_local)
        self.assertFalse(is_legacy)

        env_db = self.tmp_dir / "custom.db"
        env_db.write_bytes(b"")
        os.environ["SHLUZ_LOCAL_PROFILES_DB"] = str(env_db)
        found2, is_legacy2 = profile_store.find_local_profiles_db(real_home=self.tmp_dir, data_dir=self.data_dir)
        self.assertEqual(found2, env_db)
        self.assertFalse(is_legacy2)


if __name__ == "__main__":
    unittest.main()
