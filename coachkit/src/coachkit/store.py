"""The coach's stored facts: every practice attempt, and each learner's training blocks.

The app owns the database. It creates the tables from :data:`SCHEMA` (``sqlite`` or
``postgres``) and hands :class:`CoachStore` a ``connect`` callable: ``with connect() as conn:
conn.execute(sql, params); conn.commit()``, sqlite3's surface, with ``?`` placeholders and rows
read by column name. That is the surface langkit's ``SQLKeys.of_connections`` takes too.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from coachkit.spacing import Attempt

Connect = Callable[[], AbstractContextManager[Any]]

BlockState = Literal["active", "checking", "closed", "abandoned"]
OPEN_STATES: tuple[BlockState, ...] = ("active", "checking")


class BlockConflict(Exception):
    pass


@dataclass(frozen=True)
class Block:
    block_id: str
    user_id: str
    domain: str
    skill: str
    state: BlockState
    starts_on: date
    ends_on: date
    baseline_refs: list[str]
    baseline_pools: list[str]
    baseline_rate: float
    target_rate: float
    result_rate: float | None
    # The level the domain's own ladder stood at when it led the proposal (LedSkill.floor).
    floor: int | None = None
    updated_at: float = 0.0


@dataclass(frozen=True)
class Reminder:
    """A learner's daily reminder (coachkit.reminder): where to push, and when not to."""

    user_id: str
    endpoint: str
    p256dh: str
    auth: str
    at_minute: int
    quiet_from: int | None
    quiet_to: int | None
    tz: str
    last_sent_on: str | None


class CoachStore:
    def __init__(self, connect: Connect) -> None:
        self._connect = connect

    def record_attempt(
        self,
        user_id: str,
        item_ref: str,
        *,
        correct: bool,
        hinted: bool = False,
        now: float | None = None,
    ) -> None:
        stamp = time.time() if now is None else now
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO attempts (user_id, item_ref, attempted_at, correct, hinted) "
                "VALUES (?,?,?,?,?)",
                (user_id, item_ref, stamp, 1 if correct else 0, 1 if hinted else 0),
            )
            conn.commit()

    def attempts(self, user_id: str, prefix: str = "") -> list[Attempt]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM attempts WHERE user_id = ? AND item_ref LIKE ? "
                "ORDER BY attempted_at",
                (user_id, f"{prefix}%"),
            ).fetchall()
        return [
            Attempt(
                item_ref=str(row["item_ref"]),
                at=float(row["attempted_at"]),
                correct=bool(row["correct"]),
                hinted=bool(row["hinted"]),
            )
            for row in rows
        ]

    def recovery_on(self, user_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT recovery FROM coach_settings WHERE user_id = ?", (user_id,)
            ).fetchone()
        return row is None or bool(row["recovery"])

    def daily_goal(self, user_id: str) -> int | None:
        """The steps a day the learner set themselves, or None if they never chose."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT goal FROM coach_daily WHERE user_id = ?", (user_id,)
            ).fetchone()
        return None if row is None else int(row["goal"])

    def set_daily_goal(self, user_id: str, goal: int, *, now: float | None = None) -> None:
        stamp = time.time() if now is None else now
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO coach_daily (user_id, goal, updated_at) VALUES (?,?,?) "
                "ON CONFLICT (user_id) DO UPDATE SET goal = excluded.goal, "
                "updated_at = excluded.updated_at",
                (user_id, goal, stamp),
            )
            conn.commit()

    def set_recovery(self, user_id: str, on: bool, *, now: float | None = None) -> None:
        stamp = time.time() if now is None else now
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO coach_settings (user_id, recovery, updated_at) VALUES (?,?,?) "
                "ON CONFLICT (user_id) DO UPDATE SET recovery = excluded.recovery, "
                "updated_at = excluded.updated_at",
                (user_id, 1 if on else 0, stamp),
            )
            conn.commit()

    def reminder(self, user_id: str) -> Reminder | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM coach_reminders WHERE user_id = ?", (user_id,)
            ).fetchone()
        return None if row is None else _row_to_reminder(row)

    def reminders(self) -> list[Reminder]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM coach_reminders").fetchall()
        return [_row_to_reminder(row) for row in rows]

    def set_reminder(
        self,
        user_id: str,
        *,
        endpoint: str,
        p256dh: str,
        auth: str,
        at_minute: int,
        quiet_from: int | None,
        quiet_to: int | None,
        tz: str,
        now: float | None = None,
    ) -> None:
        """Turn the reminder on, or change it. A changed time may send again today."""
        stamp = time.time() if now is None else now
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO coach_reminders (user_id, endpoint, p256dh, auth, at_minute, "
                "quiet_from, quiet_to, tz, last_sent_on, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,NULL,?) "
                "ON CONFLICT (user_id) DO UPDATE SET endpoint = excluded.endpoint, "
                "p256dh = excluded.p256dh, auth = excluded.auth, at_minute = excluded.at_minute, "
                "quiet_from = excluded.quiet_from, quiet_to = excluded.quiet_to, tz = excluded.tz, "
                "updated_at = excluded.updated_at",
                (user_id, endpoint, p256dh, auth, at_minute, quiet_from, quiet_to, tz, stamp),
            )
            conn.commit()

    def clear_reminder(self, user_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM coach_reminders WHERE user_id = ?", (user_id,))
            conn.commit()

    def claim_reminder(self, user_id: str, day: str) -> bool:
        """Mark ``day`` sent for this learner; False when it already was (another worker, or
        an earlier tick, has it)."""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE coach_reminders SET last_sent_on = ? "
                "WHERE user_id = ? AND (last_sent_on IS NULL OR last_sent_on <> ?)",
                (day, user_id, day),
            )
            conn.commit()
        return cursor.rowcount == 1

    def open_block(self, user_id: str, domain: str) -> Block | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM coach_blocks WHERE user_id = ? AND domain = ? "
                "AND state IN ('active', 'checking')",
                (user_id, domain),
            ).fetchone()
        return _row_to_block(row) if row is not None else None

    def last_closed_block(self, user_id: str, domain: str) -> Block | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM coach_blocks WHERE user_id = ? AND domain = ? AND state = 'closed' "
                "ORDER BY updated_at DESC LIMIT 1",
                (user_id, domain),
            ).fetchone()
        return _row_to_block(row) if row is not None else None

    def blocks(self, user_id: str, domain: str) -> list[Block]:
        """Every block the learner has run in this domain, newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM coach_blocks WHERE user_id = ? AND domain = ? "
                "ORDER BY created_at DESC",
                (user_id, domain),
            ).fetchall()
        return [_row_to_block(row) for row in rows]

    def start_block(
        self,
        user_id: str,
        domain: str,
        skill: str,
        *,
        starts_on: date,
        ends_on: date,
        baseline_refs: list[str],
        baseline_pools: list[str],
        baseline_rate: float,
        target_rate: float,
        floor: int | None = None,
        now: float | None = None,
    ) -> Block:
        stamp = time.time() if now is None else now
        block_id = uuid.uuid4().hex
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO coach_blocks (block_id, user_id, domain, skill, state, starts_on, "
                    "ends_on, baseline_json, baseline_rate, target_rate, result_rate, created_at, "
                    "updated_at, floor) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        block_id,
                        user_id,
                        domain,
                        skill,
                        "active",
                        starts_on.isoformat(),
                        ends_on.isoformat(),
                        json.dumps({"refs": baseline_refs, "pools": baseline_pools}),
                        baseline_rate,
                        target_rate,
                        None,
                        stamp,
                        stamp,
                        floor,
                    ),
                )
                conn.commit()
        except Exception as exc:
            if self.open_block(user_id, domain) is not None:
                raise BlockConflict(domain) from exc
            raise
        block = self.open_block(user_id, domain)
        assert block is not None
        return block

    def move_block(
        self,
        block_id: str,
        *,
        from_state: BlockState,
        to_state: BlockState,
        result_rate: float | None = None,
        baseline_rate: float | None = None,
        target_rate: float | None = None,
        now: float | None = None,
    ) -> bool:
        """Move a block from one state to the next, if it is still in ``from_state``.

        A block is closed with the baseline and goal it was judged against, which
        replace the ones stored at its start when the rules have changed since.
        """
        stamp = time.time() if now is None else now
        with self._connect() as conn:
            changed = conn.execute(
                "UPDATE coach_blocks SET state = ?, result_rate = COALESCE(?, result_rate), "
                "baseline_rate = COALESCE(?, baseline_rate), "
                "target_rate = COALESCE(?, target_rate), "
                "updated_at = ? WHERE block_id = ? AND state = ?",
                (to_state, result_rate, baseline_rate, target_rate, stamp, block_id, from_state),
            ).rowcount
            conn.commit()
        return bool(changed)


def _row_to_block(row: Any) -> Block:
    baseline = json.loads(row["baseline_json"])
    return Block(
        block_id=str(row["block_id"]),
        user_id=str(row["user_id"]),
        domain=str(row["domain"]),
        skill=str(row["skill"]),
        state=row["state"],
        starts_on=date.fromisoformat(str(row["starts_on"])),
        ends_on=date.fromisoformat(str(row["ends_on"])),
        baseline_refs=list(baseline["refs"]),
        baseline_pools=list(baseline["pools"]),
        baseline_rate=float(row["baseline_rate"]),
        target_rate=float(row["target_rate"]),
        result_rate=float(row["result_rate"]) if row["result_rate"] is not None else None,
        floor=int(row["floor"]) if row["floor"] is not None else None,
        updated_at=float(row["updated_at"]),
    )


def _row_to_reminder(row: Any) -> Reminder:
    return Reminder(
        user_id=str(row["user_id"]),
        endpoint=str(row["endpoint"]),
        p256dh=str(row["p256dh"]),
        auth=str(row["auth"]),
        at_minute=int(row["at_minute"]),
        quiet_from=None if row["quiet_from"] is None else int(row["quiet_from"]),
        quiet_to=None if row["quiet_to"] is None else int(row["quiet_to"]),
        tz=str(row["tz"]),
        last_sent_on=None if row["last_sent_on"] is None else str(row["last_sent_on"]),
    )


# The coach's tables, as each engine spells them: written once with ``REAL`` for a timestamp
# and turned into ``DOUBLE PRECISION`` for PostgreSQL. No comment here may hold a semicolon:
# PostgreSQL drivers commonly split a schema on every one.
_SCHEMA = """
-- Every practice attempt, of every kind, by item: what spacing and the day are derived from.
CREATE TABLE IF NOT EXISTS attempts (
    user_id   TEXT NOT NULL,
    item_ref  TEXT NOT NULL,
    attempted_at  REAL NOT NULL,
    correct   INTEGER NOT NULL,
    hinted    INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_attempts_user ON attempts (user_id, attempted_at);

CREATE TABLE IF NOT EXISTS coach_settings (
    user_id     TEXT PRIMARY KEY,
    recovery    INTEGER NOT NULL,
    updated_at  REAL NOT NULL
);

-- The steps a day each learner chose as their goal.
CREATE TABLE IF NOT EXISTS coach_daily (
    user_id     TEXT PRIMARY KEY,
    goal        INTEGER NOT NULL,
    updated_at  REAL NOT NULL
);

-- A learner's daily reminder: the browser to push to (a Web Push subscription), the minute of
-- their day to send at, quiet hours it never sends in (minutes, and they may wrap past
-- midnight), their time zone, and the last day one was sent, so a day gets one at most.
CREATE TABLE IF NOT EXISTS coach_reminders (
    user_id       TEXT PRIMARY KEY,
    endpoint      TEXT NOT NULL,
    p256dh        TEXT NOT NULL,
    auth          TEXT NOT NULL,
    at_minute     INTEGER NOT NULL,
    quiet_from    INTEGER,
    quiet_to      INTEGER,
    tz            TEXT NOT NULL,
    last_sent_on  TEXT,
    updated_at    REAL NOT NULL
);

-- Training blocks (preseasons). At most one open per learner and domain.
CREATE TABLE IF NOT EXISTS coach_blocks (
    block_id       TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL,
    domain         TEXT NOT NULL,
    skill          TEXT NOT NULL,
    state          TEXT NOT NULL,
    starts_on      TEXT NOT NULL,
    ends_on        TEXT NOT NULL,
    baseline_json  TEXT NOT NULL,
    baseline_rate  REAL NOT NULL,
    target_rate    REAL NOT NULL,
    result_rate    REAL,
    created_at     REAL NOT NULL,
    updated_at     REAL NOT NULL,
    floor          INTEGER
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_coach_blocks_open ON coach_blocks (user_id, domain)
WHERE state IN ('active', 'checking');
"""

SCHEMA: dict[str, str] = {
    "sqlite": _SCHEMA,
    "postgres": _SCHEMA.replace(" REAL", " DOUBLE PRECISION"),
}

# Every table above, for an app that deletes a learner's data or resets a test database.
TABLES: tuple[str, ...] = (
    "attempts",
    "coach_settings",
    "coach_daily",
    "coach_reminders",
    "coach_blocks",
)


def sqlite_connect(path: str | os.PathLike[str]) -> Connect:
    """A ``connect`` over one SQLite file, with the coach's tables created: enough for a small
    app on its own database, and for tests. An app with its own store passes its own."""

    @contextmanager
    def connect() -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    with connect() as conn:
        conn.executescript(SCHEMA["sqlite"])
    return connect
