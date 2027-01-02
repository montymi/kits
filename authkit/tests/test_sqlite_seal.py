"""Display seals must share the lifecycle of their authenticated SQLite handle."""

import json
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from authkit import AppConfig, Identity, Provider, sqlite_sessions
from authkit.seal import parse_seal

OLD = parse_seal("shield-ochre-crescent")
NEW = parse_seal("round-moss-wave")


class SessionSealTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "sessions.sqlite3"
        issuer = "https://identity.example.test"
        self.cfg = AppConfig(
            "ariadne",
            Provider(issuer, issuer + "/a", issuer + "/t", issuer + "/k"),
            "client",
            "fictional-secret",
            "https://ariadne.example.test/callback",
            "project",
            b"s" * 32,
        )
        self.clock = time.time()
        clock = patch.object(sqlite_sessions, "time", SimpleNamespace(time=lambda: self.clock))
        clock.start()
        self.addCleanup(clock.stop)

    def identity(self, seal=OLD, subject="alice"):
        return Identity(subject, frozenset({"player"}), subject + "-sid", "fake-refresh", seal=seal)

    def test_existing_schema_is_preserved_for_older_workers(self):
        fixture = json.loads(
            (Path(__file__).parent / "fixtures/sqlite-session-v1.json").read_text()
        )
        with sqlite3.connect(self.path) as db:
            db.execute(fixture["schema"])
            db.execute(
                "INSERT INTO browser_sessions VALUES (?,?,?,?,?,?,?)",
                ("old-worker", "person", None, b"opaque", self.clock, self.clock + 60, 0),
            )
        store = sqlite_sessions.Sessions(self.path)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(len(db.execute("PRAGMA table_info(browser_sessions)").fetchall()), 7)
            # Legacy workers can continue inserting their original seven columns.
            db.execute(
                "INSERT INTO browser_sessions VALUES (?,?,?,?,?,?,?)",
                ("second-worker", "person", None, b"opaque", self.clock, self.clock + 60, 0),
            )
        handle = store.start(self.cfg, self.identity())
        self.assertEqual(store.profile(self.cfg, handle, "player").seal, OLD)

    def test_real_legacy_credential_remains_readable_and_renews_into_a_seal(self):
        fixture = json.loads(
            (Path(__file__).parent / "fixtures/sqlite-session-v1.json").read_text()
        )
        original = fixture["config"]
        issuer = original["issuer"]
        cfg = AppConfig(
            original["app"],
            Provider(issuer, issuer + "/authorize", issuer + "/token", issuer + "/keys"),
            original["client_id"],
            "fixture-client-secret",
            "https://observation.fixture.test/callback",
            original["project_id"],
            bytes.fromhex(original["state_secret_hex"]),
            org_id=original["org_id"],
        )
        row = fixture["row"]
        self.clock = row["checked"]
        with sqlite3.connect(self.path) as db:
            db.execute(fixture["schema"])
            db.execute(
                "INSERT INTO browser_sessions VALUES (?,?,?,?,?,?,?)",
                (row["digest"], row["subject"], row["sid"], row["credential"].encode(),
                 row["checked"], row["expires"], row["renewing"]),
            )
        store = sqlite_sessions.Sessions(self.path)
        handle = fixture["handle"]
        self.assertEqual(store.profile(cfg, handle, "player").subject, row["subject"])
        self.assertIsNone(store.profile(cfg, handle, "player").seal)

        def renew(_cfg, identity):
            self.assertEqual(identity.refresh_token, fixture["refresh_token"])
            return Identity(row["subject"], frozenset({"player"}), row["sid"], "rotated", seal=NEW)

        self.clock += sqlite_sessions.RECHECK_S
        with patch.object(sqlite_sessions, "renew", renew):
            self.assertEqual(store.profile(cfg, handle, "player").seal, NEW)
        self.assertEqual(
            sqlite_sessions.Sessions(self.path).profile(cfg, handle, "player").seal, NEW
        )

    def test_logout_during_renewal_cannot_recreate_display_record(self):
        for backchannel in (False, True):
            with self.subTest(backchannel=backchannel):
                store = sqlite_sessions.Sessions(self.path)
                other = sqlite_sessions.Sessions(self.path)
                handle = store.start(self.cfg, self.identity())
                self.clock += sqlite_sessions.RECHECK_S
                entered, release = Event(), Event()

                def renew(*_, entered=entered, release=release):
                    entered.set()
                    if not release.wait(5):
                        raise RuntimeError("test timed out")
                    return self.identity(NEW)

                with patch.object(sqlite_sessions, "renew", renew), ThreadPoolExecutor(1) as pool:
                    future = pool.submit(store.profile, self.cfg, handle, "player")
                    try:
                        self.assertTrue(entered.wait(5))
                        if backchannel:
                            other.end(SimpleNamespace(session_id="alice-sid", subject=None))
                        else:
                            other.logout(handle)
                    finally:
                        release.set()
                    self.assertIsNone(future.result(timeout=5))
                with sqlite3.connect(self.path) as db:
                    count = db.execute("SELECT COUNT(*) FROM browser_session_seals").fetchone()[0]
                    self.assertEqual(count, 0)
                self.assertIsNone(other.profile(self.cfg, handle, "player"))

    def test_unrelated_account_and_expired_handle_never_share_display_data(self):
        store = sqlite_sessions.Sessions(self.path)
        alice = store.start(self.cfg, self.identity())
        bob = store.start(self.cfg, self.identity(None, "bob"))
        self.assertIsNone(store.profile(self.cfg, bob, "player").seal)
        self.assertEqual(store.profile(self.cfg, alice, "player").seal, OLD)
        self.clock += sqlite_sessions.TTL_S
        self.assertIsNone(store.profile(self.cfg, alice, "player"))
        with sqlite3.connect(self.path) as db:
            count = db.execute("SELECT COUNT(*) FROM browser_session_seals").fetchone()[0]
            self.assertEqual(count, 0)

    def test_old_worker_logout_is_hidden_and_orphan_discarded_on_new_signin(self):
        store = sqlite_sessions.Sessions(self.path)
        alice = store.start(self.cfg, self.identity())
        with sqlite3.connect(self.path) as db:
            # The prior implementation does not enable foreign-key cascades.
            db.execute("DELETE FROM browser_sessions")
        self.assertIsNone(store.profile(self.cfg, alice, "player"))
        bob = store.start(self.cfg, self.identity(None, "bob"))
        self.assertIsNone(store.profile(self.cfg, bob, "player").seal)
        with sqlite3.connect(self.path) as db:
            count = db.execute("SELECT COUNT(*) FROM browser_session_seals").fetchone()[0]
            self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()
