"""SQLite: each person's notes and the browser sessions. The sqlite3 surface and `?` placeholders
only, so PostgreSQL can come in behind the same `connect`."""

from __future__ import annotations

import os
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field

from coachkit.store import SCHEMA as COACH_SCHEMA
from coachkit.store import CoachStore

from langkit import SQLKeys

Connect = Callable[[], AbstractContextManager[sqlite3.Connection]]

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    note_id    TEXT PRIMARY KEY,
    owner      TEXT NOT NULL,
    body       TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_owner ON notes (owner, created_at);

-- A browser's sign-in: the cookie holds a random token, this holds its hash, who it is and their
-- roles here, and the auth service's refresh token (a credential: never sent to the browser).
CREATE TABLE IF NOT EXISTS web_sessions (
    token_hash    TEXT PRIMARY KEY,
    subject       TEXT NOT NULL,
    roles         TEXT NOT NULL,
    session_id    TEXT,
    refresh_token TEXT,
    renewed_at    REAL NOT NULL,
    created_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_web_sessions_subject ON web_sessions (subject);
"""

MAX_BODY = 2000


@dataclass(frozen=True)
class WebSession:
    token_hash: str
    subject: str
    roles: frozenset[str]
    session_id: str | None
    refresh_token: str | None = field(repr=False)
    renewed_at: float = 0.0


@dataclass(frozen=True)
class Note:
    note_id: str
    body: str
    created_at: float


def sqlite_connect(path: str | os.PathLike[str]) -> Connect:
    @contextmanager
    def connect() -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    with connect() as conn:
        # langkit keeps its idempotency keys in the app's database, beside the app's own tables.
        conn.executescript(
            ";\n".join((SCHEMA, SQLKeys.SCHEMA["sqlite"], COACH_SCHEMA["sqlite"]))
        )
        conn.commit()
    return connect


class Store:
    """Notes, and the four methods authkit's `SessionStore` asks for, and the idempotency keys
    langkit keeps through `connect`."""

    def __init__(self, connect: Connect) -> None:
        self._connect = connect
        self.connect = connect  # public for langkit's idempotency keys
        self.coach = CoachStore(connect)  # coachkit's tables sit in the same database

    # --- notes -----------------------------------------------------------------------

    def notes(self, owner: str) -> list[Note]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT note_id, body, created_at FROM notes WHERE owner = ? "
                "ORDER BY created_at DESC, note_id",
                (owner,),
            ).fetchall()
        return [Note(r["note_id"], r["body"], r["created_at"]) for r in rows]

    def add_note(self, owner: str, body: str) -> Note:
        now, note_id = time.time(), uuid.uuid4().hex[:12]
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO notes VALUES (?,?,?,?)", (note_id, owner, body, now)
            )
            conn.commit()
        return Note(note_id, body, now)

    def mark(self, owner: str) -> str:
        """Changes whenever anything a sentence can change does: a langkit write is bound to it."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) || ':' || COALESCE(MAX(created_at), 0) FROM notes WHERE owner = ?",
                (owner,),
            ).fetchone()
        return str(row[0])

    # --- browser sessions (authkit.sessions.SessionStore) -----------------------------

    def start_web_session(
        self, token_hash, subject, roles, session_id, refresh_token
    ) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO web_sessions VALUES (?,?,?,?,?,?,?)",
                (
                    token_hash,
                    subject,
                    ",".join(sorted(roles)),
                    session_id,
                    refresh_token,
                    now,
                    now,
                ),
            )
            conn.commit()

    def web_session(self, token_hash: str) -> WebSession | None:
        with self._connect() as conn:
            r = conn.execute(
                "SELECT * FROM web_sessions WHERE token_hash = ?", (token_hash,)
            ).fetchone()
        if r is None:
            return None
        roles = frozenset(x for x in r["roles"].split(",") if x)
        return WebSession(
            r["token_hash"],
            r["subject"],
            roles,
            r["session_id"],
            r["refresh_token"],
            r["renewed_at"],
        )

    def renew_web_session(self, token_hash, roles, refresh_token) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE web_sessions SET roles = ?, refresh_token = ?, renewed_at = ? "
                "WHERE token_hash = ?",
                (",".join(sorted(roles)), refresh_token, time.time(), token_hash),
            )
            conn.commit()

    def end_web_sessions(
        self, *, token_hash=None, subject=None, session_id=None
    ) -> int:
        # A notice that names one session ends that one; only a person alone ends them all.
        if token_hash is not None:
            where, value = "token_hash = ?", token_hash
        elif session_id is not None:
            where, value = "session_id = ?", session_id
        elif subject is not None:
            where, value = "subject = ?", subject
        else:
            raise ValueError("Say which sessions to end.")
        with self._connect() as conn:
            # The clause is one of the three constants above; the value is bound.
            # nosemgrep: opengrep-rules.python.sqlalchemy.security.sqlalchemy-execute-raw-query
            ended = conn.execute(
                f"DELETE FROM web_sessions WHERE {where}", (value,)
            ).rowcount
            conn.commit()
        return int(ended)
