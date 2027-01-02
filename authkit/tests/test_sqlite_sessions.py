"""Persisted handles and worker coordination keep the pre-package SQLite contract."""

from __future__ import annotations

import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from authkit import AppConfig, Identity, Provider, SignInFailed, sqlite_sessions

FIXTURE = Path(__file__).with_name("fixtures") / "sqlite-session-v1.json"
COLUMNS = ("digest", "subject", "sid", "credential", "checked", "expires", "renewing")


def _row(path):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        found = db.execute("SELECT * FROM browser_sessions").fetchone()
        return dict(found) if found is not None else None


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    # This row was produced by the original immutable app module, not by the implementation
    # under test. Keep the fixed credential bytes to catch persisted-format changes.
    original = json.loads(FIXTURE.read_text())
    assert original["source"]["git_blob"] == "7efe66fb534c65e62d59123928233bc554ec3f25"
    settings = original["config"]
    issuer = settings["issuer"]
    cfg = AppConfig(
        app=settings["app"],
        provider=Provider(
            issuer=issuer,
            authorization_endpoint=issuer + "/authorize",
            token_endpoint=issuer + "/token",
            jwks_uri=issuer + "/keys",
        ),
        client_id=settings["client_id"],
        client_secret="fixture-client-secret",
        redirect_uri="https://observation.fixture.test/callback",
        project_id=settings["project_id"],
        org_id=settings["org_id"],
        state_secret=bytes.fromhex(settings["state_secret_hex"]),
    )
    path = tmp_path / "sessions.sqlite3"
    row = {**original["row"], "credential": original["row"]["credential"].encode("ascii")}
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute(original["schema"])
        db.execute(
            "INSERT INTO browser_sessions VALUES (?,?,?,?,?,?,?)", tuple(row[k] for k in COLUMNS)
        )
    clock = SimpleNamespace(now=row["checked"])
    monkeypatch.setattr(sqlite_sessions, "time", SimpleNamespace(time=lambda: clock.now))
    return SimpleNamespace(
        cfg=cfg, path=path, token=original["handle"], row=row,
        refresh=original["refresh_token"], clock=clock, store=sqlite_sessions.Sessions(path),
    )


def _identity(legacy, refresh="rotated-refresh", *, subject=None, roles=frozenset({"admin"})):
    return Identity(subject or legacy.row["subject"], roles, legacy.row["sid"], refresh)


def test_fixed_old_row_remains_readable_after_restart(legacy, monkeypatch):
    assert sqlite_sessions.TTL_S == 8 * 60 * 60
    assert sqlite_sessions.RECHECK_S == 60
    monkeypatch.setattr(sqlite_sessions, "renew", lambda *_: pytest.fail("renewed before 60s"))
    legacy.clock.now += 59
    assert legacy.store.subject(legacy.cfg, legacy.token, "admin") == legacy.row["subject"]
    reopened = sqlite_sessions.Sessions(legacy.path)
    assert reopened.subject(legacy.cfg, legacy.token, "admin") == legacy.row["subject"]
    assert _row(legacy.path) == legacy.row


def test_old_row_rotates_at_sixty_seconds_without_extending_expiry(legacy, monkeypatch):
    received = []

    def renew(_cfg, identity):
        received.append(identity.refresh_token)
        return _identity(legacy, f"rotated-{len(received)}")

    monkeypatch.setattr(sqlite_sessions, "renew", renew)
    for count in (1, 2):
        legacy.clock.now = legacy.row["checked"] + count * 60
        assert legacy.store.subject(legacy.cfg, legacy.token, "admin") == legacy.row["subject"]
        current = _row(legacy.path)
        assert current["checked"] == legacy.clock.now
        assert current["expires"] == legacy.row["expires"]
        assert current["renewing"] == 0
        assert current["credential"] != legacy.row["credential"]
    assert received == [legacy.refresh, "rotated-1"]


def test_new_handles_keep_the_schema_and_shared_logout(legacy, tmp_path):
    path = tmp_path / "new" / "sessions.sqlite3"
    store = sqlite_sessions.Sessions(path)
    token = store.start(legacy.cfg, _identity(legacy, "new-refresh-credential"))
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)
    row = _row(path)
    assert tuple(row) == COLUMNS
    assert row["checked"] == legacy.clock.now
    assert row["expires"] == legacy.clock.now + sqlite_sessions.TTL_S
    assert row["renewing"] == 0
    assert token.encode() not in path.read_bytes()
    assert b"new-refresh-credential" not in path.read_bytes()
    reopened = sqlite_sessions.Sessions(path)
    assert reopened.subject(legacy.cfg, token, "admin") == legacy.row["subject"]
    reopened.logout(token)
    assert store.subject(legacy.cfg, token, "admin") is None


@pytest.mark.parametrize("by_session", [True, False])
def test_verified_logout_notice_keeps_session_or_subject_scope(legacy, tmp_path, by_session):
    store = sqlite_sessions.Sessions(tmp_path / "notices.sqlite3")
    tokens = [
        store.start(legacy.cfg, Identity("person-a", frozenset({"admin"}), "sid-a", "rt-a")),
        store.start(legacy.cfg, Identity("person-a", frozenset({"admin"}), "sid-b", "rt-b")),
        store.start(legacy.cfg, Identity("person-b", frozenset({"admin"}), "sid-c", "rt-c")),
    ]
    store.end(SimpleNamespace(session_id="sid-a" if by_session else None, subject="person-a"))
    assert store.subject(legacy.cfg, tokens[0], "admin") is None
    assert store.subject(legacy.cfg, tokens[1], "admin") == ("person-a" if by_session else None)
    assert store.subject(legacy.cfg, tokens[2], "admin") == "person-b"


@pytest.mark.parametrize("offset", [-1, 8 * 60 * 60])
def test_future_checked_or_expired_legacy_rows_are_removed(legacy, offset):
    legacy.clock.now = legacy.row["checked"] + offset
    assert legacy.store.subject(legacy.cfg, legacy.token, "admin") is None
    assert _row(legacy.path) is None


def test_missing_config_or_handle_does_not_remove_an_existing_row(legacy):
    assert legacy.store.subject(None, legacy.token, "admin") is None
    assert legacy.store.subject(legacy.cfg, None, "admin") is None
    assert _row(legacy.path) == legacy.row


@pytest.mark.parametrize(
    "field", ["app", "issuer", "client_id", "project_id", "org_id", "state_secret"]
)
def test_persisted_credentials_keep_the_original_registration_context(legacy, field):
    if field == "issuer":
        changed = replace(legacy.cfg, provider=replace(legacy.cfg.provider, issuer="https://other.test"))
    elif field == "state_secret":
        changed = replace(legacy.cfg, state_secret=b"another-fixture-secret-0000000000")
    else:
        changed = replace(legacy.cfg, **{field: "another-registration"})
    assert legacy.store.subject(changed, legacy.token, "admin") is None
    assert _row(legacy.path) == legacy.row
    assert legacy.store.subject(legacy.cfg, legacy.token, "admin") == legacy.row["subject"]


@pytest.mark.parametrize("age", [29, 30])
def test_existing_renewal_lease_retries_then_ends_at_thirty_seconds(legacy, age):
    legacy.clock.now += 60
    with closing(sqlite3.connect(legacy.path, isolation_level=None)) as db:
        db.execute("UPDATE browser_sessions SET renewing = ?", (legacy.clock.now - age,))
    if age < 30:
        with pytest.raises(HTTPException) as error:
            legacy.store.subject(legacy.cfg, legacy.token, "admin")
        assert error.value.status_code == 503
        assert _row(legacy.path) is not None
    else:
        assert legacy.store.subject(legacy.cfg, legacy.token, "admin") is None
        assert _row(legacy.path) is None


@contextmanager
def _renewal_in_flight(legacy, monkeypatch):
    entered, release = Event(), Event()
    calls = []

    def renew(_cfg, identity):
        calls.append(identity.refresh_token)
        entered.set()
        if not release.wait(timeout=5):
            raise RuntimeError("test did not release renewal")
        return _identity(legacy)

    monkeypatch.setattr(sqlite_sessions, "renew", renew)
    legacy.clock.now += 60
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(legacy.store.subject, legacy.cfg, legacy.token, "admin")
        try:
            assert entered.wait(timeout=5), "renewal never started"
            yield future, release, calls
        finally:
            release.set()


def test_only_one_worker_uses_the_rotating_credential(legacy, monkeypatch):
    other = sqlite_sessions.Sessions(legacy.path)
    with _renewal_in_flight(legacy, monkeypatch) as (future, release, calls):
        with pytest.raises(HTTPException) as error:
            other.subject(legacy.cfg, legacy.token, "admin")
        assert error.value.status_code == 503
        assert calls == [legacy.refresh]
        release.set()
        assert future.result(timeout=5) == legacy.row["subject"]
    assert _row(legacy.path)["renewing"] == 0
    assert other.subject(legacy.cfg, legacy.token, "admin") == legacy.row["subject"]


@pytest.mark.parametrize("backchannel", [False, True])
def test_logout_in_another_worker_wins_against_in_flight_renewal(legacy, monkeypatch, backchannel):
    other = sqlite_sessions.Sessions(legacy.path)
    with _renewal_in_flight(legacy, monkeypatch) as (future, release, _calls):
        if backchannel:
            other.end(SimpleNamespace(session_id=legacy.row["sid"], subject=None))
        else:
            other.logout(legacy.token)
        assert _row(legacy.path) is None
        release.set()
        assert future.result(timeout=5) is None
    assert _row(legacy.path) is None


@pytest.mark.parametrize("outcome", ["refused", "role-removed", "subject-changed"])
def test_failed_renewal_ends_the_existing_session(legacy, monkeypatch, outcome):
    def renew(_cfg, _identity_before):
        if outcome == "refused":
            raise SignInFailed("failed")
        if outcome == "role-removed":
            return _identity(legacy, roles=frozenset())
        return _identity(legacy, subject="another-subject")

    monkeypatch.setattr(sqlite_sessions, "renew", renew)
    legacy.clock.now += 60
    assert legacy.store.subject(legacy.cfg, legacy.token, "admin") is None
    assert _row(legacy.path) is None


def test_expiry_during_renewal_cannot_extend_the_session(legacy, monkeypatch):
    legacy.clock.now = legacy.row["expires"] - 1

    def renew(_cfg, _identity_before):
        legacy.clock.now = legacy.row["expires"]
        return _identity(legacy)

    monkeypatch.setattr(sqlite_sessions, "renew", renew)
    assert legacy.store.subject(legacy.cfg, legacy.token, "admin") is None
    assert legacy.store.subject(legacy.cfg, legacy.token, "admin") is None
    assert _row(legacy.path) is None


def test_interrupted_renewal_never_retries_the_credential(legacy, monkeypatch):
    calls = []

    def renew(_cfg, identity):
        calls.append(identity.refresh_token)
        raise RuntimeError("connection interrupted")

    monkeypatch.setattr(sqlite_sessions, "renew", renew)
    legacy.clock.now += 60
    with pytest.raises(RuntimeError, match="connection interrupted"):
        legacy.store.subject(legacy.cfg, legacy.token, "admin")
    with pytest.raises(HTTPException) as error:
        legacy.store.subject(legacy.cfg, legacy.token, "admin")
    assert error.value.status_code == 503
    legacy.clock.now += 30
    assert legacy.store.subject(legacy.cfg, legacy.token, "admin") is None
    assert calls == [legacy.refresh]
    assert _row(legacy.path) is None
