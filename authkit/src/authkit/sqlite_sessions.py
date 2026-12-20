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
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

from authkit import Identity, SignInFailed
from authkit.flow import renew

RECHECK_S = 60
TTL_S = 8 * 60 * 60


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _box(cfg, key: str) -> Fernet:
    registration = [cfg.app, cfg.provider.issuer, cfg.client_id, cfg.project_id, cfg.org_id, key]
    context = b"browser-session-v1:" + json.dumps(registration).encode()
    return Fernet(base64.urlsafe_b64encode(hmac.digest(cfg.state_secret, context, "sha256")))


class Sessions:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(self._db()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS browser_sessions (
                digest TEXT PRIMARY KEY, subject TEXT NOT NULL, sid TEXT,
                credential BLOB NOT NULL, checked REAL NOT NULL, expires REAL NOT NULL,
                renewing REAL NOT NULL DEFAULT 0)""")

    def _db(self):
        return sqlite3.connect(self.path, isolation_level=None)

    def start(self, cfg, identity: Identity) -> str:
        token = secrets.token_urlsafe(32)
        key, now = _digest(token), time.time()
        sealed = _box(cfg, key).encrypt((identity.refresh_token or "").encode())
        with closing(self._db()) as db:
            db.execute("DELETE FROM browser_sessions WHERE expires <= ?", (now,))
            db.execute(
                "INSERT INTO browser_sessions VALUES (?,?,?,?,?,?,0)",
                (key, identity.subject, identity.session_id, sealed, now, now + TTL_S),
            )
        return token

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
        if cfg is None or not token:
            return None
        key = _digest(token)
        with closing(self._db()) as db:
            row = db.execute(
                "SELECT subject, sid, credential, checked, expires, renewing "
                "FROM browser_sessions WHERE digest = ?",
                (key,),
            ).fetchone()
            if row is None:
                return None
            sub, sid, sealed, checked, expires, busy = row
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
                return sub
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
            kept = db.execute(
                "UPDATE browser_sessions SET checked = ?, credential = ?, renewing = 0 "
                "WHERE digest = ? AND renewing = ? AND expires > ?",
                (now, rotated, key, now, time.time()),
            ).rowcount
            return sub if kept else None
