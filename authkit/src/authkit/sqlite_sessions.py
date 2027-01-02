"""Revocable browser handles. All workers of an app must share its private SQLite file.

Store only a digest of the handle. Seal the refresh credential separately from the login
cookie and bind it to both the handle and the exact registration. Rotation takes a
short lease, never a database lock across HTTP. A logout can therefore win mid-refresh.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

from authkit import Identity, SignInFailed
from authkit.flow import renew
from authkit.seal import format_seal, parse_seal

RECHECK_S = 60
TTL_S = 8 * 60 * 60


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _box(cfg, key: str) -> Fernet:
    registration = [cfg.app, cfg.provider.issuer, cfg.client_id, cfg.project_id, cfg.org_id, key]
    context = b"browser-session-v1:" + json.dumps(registration).encode()
    return Fernet(base64.urlsafe_b64encode(hmac.digest(cfg.state_secret, context, "sha256")))


@dataclass(frozen=True)
class SessionProfile:
    """Only the authenticated subject and their display seal; no credential."""

    subject: str
    seal: dict[str, str] | None


class Sessions:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(self._db()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS browser_sessions (
                digest TEXT PRIMARY KEY, subject TEXT NOT NULL, sid TEXT,
                credential BLOB NOT NULL, checked REAL NOT NULL, expires REAL NOT NULL,
                renewing REAL NOT NULL DEFAULT 0)""")
            # Keep the seven-column table unchanged: older workers use positional inserts.
            db.execute("""CREATE TABLE IF NOT EXISTS browser_session_seals (
                digest TEXT PRIMARY KEY REFERENCES browser_sessions(digest) ON DELETE CASCADE,
                seal TEXT NOT NULL)""")

    def _db(self):
        db = sqlite3.connect(self.path, isolation_level=None)
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def start(self, cfg, identity: Identity) -> str:
        token = secrets.token_urlsafe(32)
        key, now = _digest(token), time.time()
        sealed = _box(cfg, key).encrypt((identity.refresh_token or "").encode())
        with closing(self._db()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM browser_sessions WHERE expires <= ?", (now,))
            # A pre-upgrade worker may have deleted a handle without cascading.
            db.execute(
                "DELETE FROM browser_session_seals WHERE digest NOT IN "
                "(SELECT digest FROM browser_sessions)"
            )
            db.execute(
                "INSERT INTO browser_sessions VALUES (?,?,?,?,?,?,0)",
                (key, identity.subject, identity.session_id, sealed, now, now + TTL_S),
            )
            if identity.seal:
                self._save_seal(db, key, identity.seal)
            db.commit()
        return token

    @staticmethod
    def _save_seal(db, key: str, seal: dict[str, str]) -> None:
        db.execute(
            "INSERT INTO browser_session_seals(digest, seal) VALUES (?,?) "
            "ON CONFLICT(digest) DO UPDATE SET seal = excluded.seal",
            (key, format_seal(seal)),
        )

    def logout(self, token: str | None):
        if token:
            with closing(self._db()) as db:
                db.execute("DELETE FROM browser_sessions WHERE digest = ?", (_digest(token),))

    def end(self, notice):
        with closing(self._db()) as db:
            if notice.session_id:
                db.execute("DELETE FROM browser_sessions WHERE sid = ?", (notice.session_id,))
            elif notice.subject:
                db.execute("DELETE FROM browser_sessions WHERE subject = ?", (notice.subject,))

    def subject(self, cfg, token: str | None, role: str) -> str | None:
        profile = self.profile(cfg, token, role)
        return profile.subject if profile else None

    def profile(self, cfg, token: str | None, role: str) -> SessionProfile | None:
        """Revalidate as for subject(), returning the seal from the very same handle."""
        if cfg is None or not token:
            return None
        key = _digest(token)
        with closing(self._db()) as db:
            row = db.execute(
                "SELECT subject, sid, credential, checked, expires, renewing, p.seal "
                "FROM browser_sessions s LEFT JOIN browser_session_seals p ON p.digest = s.digest "
                "WHERE s.digest = ?",
                (key,),
            ).fetchone()
            if row is None:
                return None
            sub, sid, sealed, checked, expires, busy, seal = row
            now = time.time()
            if not checked <= now < expires:
                self.logout(token)
                return None
            box = _box(cfg, key)
            try:
                refresh = box.decrypt(sealed).decode()
            except InvalidToken:
                return None
            if now - checked < RECHECK_S:
                return SessionProfile(sub, parse_seal(seal))
            if busy:
                # Never retry a rotating credential after a worker died in flight.
                if now - busy >= 30:
                    self.logout(token)
                    return None
                raise HTTPException(503, "Session renewal in progress. Please retry.")
            won = db.execute(
                "UPDATE browser_sessions SET renewing = ? "
                "WHERE digest = ? AND checked = ? AND renewing = 0",
                (now, key, checked),
            ).rowcount
            if not won:
                raise HTTPException(503, "Session changed. Please retry.")
            try:
                fresh = renew(cfg, Identity(sub, frozenset(), sid, refresh or None))
            except SignInFailed:
                self.logout(token)
                return None
            if not fresh.has_role(role) or fresh.subject != sub:
                self.logout(token)
                return None
            rotated = box.encrypt((fresh.refresh_token or "").encode())
            db.execute("BEGIN IMMEDIATE")
            kept = db.execute(
                "UPDATE browser_sessions SET checked = ?, credential = ?, renewing = 0 "
                "WHERE digest = ? AND renewing = ? AND expires > ?",
                (now, rotated, key, now, time.time()),
            ).rowcount
            # Keep the last valid value if the provider temporarily omits or malforms it.
            # This write and credential rotation commit together, and logout cannot be undone.
            if kept and fresh.seal:
                self._save_seal(db, key, fresh.seal)
            db.commit()
            return SessionProfile(sub, fresh.seal or parse_seal(seal)) if kept else None
