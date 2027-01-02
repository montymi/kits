"""The montymi language contract (docs/contracts/language.md), as plain functions.

Each app keeps its own parser; langkit only shapes what the parser says, so every app answers
grammar, check and run the same way. Standard library only.

    VERBS = [Verb("squad", "question", "read", "Your players."),
             Verb("advance", "command", "write", "Play up to 4 weeks.")]
    GRAMMAR = grammar("the manager language", "One sentence reads or changes …", VERBS,
                      EXAMPLES, views=…)                      # the app's own keys stay

    accepted(GRAMMAR, "advance 2 weeks", tokens)              # check, ok
    refused('"wher" isn\'t a word here. Try where.', 6, tokens, ["where"])   # check, not ok
    bind(check(q), expect="write", canonical=…)               # run: raises Refused on a mismatch
    dried("manager", answer, "Play two weeks.", notes, version)   # run with dry: the check before
    ran("manager", answer, result)                            # run, done
    run_request(body, GRAMMAR, read=…, dry=…, execute=…, …)   # the whole of POST run, batches too
    run_request(…, seen=SQLKeys(run, "postgres"),
                person=Person(issuer, sub))                   # a key runs once (runs.idempotency)

A sentence's verb is the first word of its canonical form: "low block" reads as "press low",
so its verb is press.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any

LANGUAGE = 1
KINDS = ("question", "command")
EFFECTS = ("read", "write")
ROLES = ("verb", "keyword", "field", "operator", "value", "number", "name")
SHARED = ("language", "name", "describe", "verbs", "examples", "runs")
# runs is set through grammar(run_options=runs(...)), never as an app key
LEVELS = ("warn", "info")
MAX_IDEMPOTENCY_KEY = 300  # the gateway's 255, and "/<n>" for one sentence of a call
IDEMPOTENCY_TTL_S = 24 * 3600
PRUNE_EVERY_S = 60  # an SQL key store deletes expired keys at most this often, per process
MAX_DESCRIBE_SENTENCES = 3
_SENTENCE_END = re.compile(r"[.!?](?:\s|$)")


@dataclass(frozen=True)
class Verb:
    """One business operation: the word a canonical sentence starts with."""

    word: str
    kind: str
    effect: str
    about: str
    # Open to services (hades docs/contracts/sesh-tracker.md): only a verb that says so may be
    # used by a service through the gateway; every other verb is closed to them. Served as
    # "services": true, and left out when false, so a grammar without it is unchanged.
    services: bool = False

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9-]*", self.word):
            raise ValueError(f"verb {self.word!r}: one lowercase word")
        if self.kind not in KINDS:
            raise ValueError(f"verb {self.word!r}: kind must be one of {KINDS}")
        if self.effect not in EFFECTS:
            raise ValueError(f"verb {self.word!r}: effect must be one of {EFFECTS}")
        if not self.about.strip():
            raise ValueError(f"verb {self.word!r}: about is empty")
        if not isinstance(self.services, bool):
            raise ValueError(f"verb {self.word!r}: services is true or false")


class Refused(Exception):
    """A run refused before anything ran: answer with `status` and `answer`."""

    def __init__(self, status: int, answer: dict[str, Any]) -> None:
        super().__init__(answer["error"]["message"])
        self.status = status
        self.answer = answer


def runs(
    *, version: bool = False, batch: int = 0, atomic: bool = False, idempotency: bool = False
) -> dict[str, Any]:
    """The grammar's `runs`: writes bound to a version, batches of up to `batch` sentences, and
    `idempotency`: run takes `idempotency_key` and runs a key once per person (run_request's
    `seen`)."""
    if batch < 0 or (atomic and not batch):
        raise ValueError("atomic needs a batch size")
    out: dict[str, Any] = {"version": version}
    if batch:
        out["batch"] = {"max": batch, "atomic": atomic}
    if idempotency:
        out["idempotency"] = True
    return out


# --- Idempotency keys (runs.idempotency, hades docs/contracts/language.md) -------------------
#
# A key store keeps, per (person, key), the request's fingerprint and, once the change ran, its
# answer. run_request uses four calls:
#
#   look(person, key) -> Kept | None        before anything is checked: a key already used
#   claim(person, key, fingerprint) -> Kept | None
#                                           just before the change: None means this request
#                                           holds the key now; a Kept is someone else's
#   finish(person, key, status, answer)     right after the change, with its answer
#   release(person, key)                    the change was refused, nothing changed: the key
#                                           may be sent again
#
# `with_change` says where those statements run. True: in the same transaction as the change
# (the app's atomic()), so the claim, the change and the answer commit together or not at all; a
# second request with the key waits on the first's row (Postgres) and then replays its answer.
# False: the change happens outside the store's database (another process, another store), so
# the claim commits first; if the process dies after the change and before finish, the key stays
# claimed and its request is never run again (409, "may already have run").

logger = logging.getLogger("langkit")

# What a keyed run found, as logged: ran now, the first answer again, another request's key, or
# a request that holds the key (or died holding it).
OUTCOMES = ("new", "replay", "conflict", "in_progress")
# What a person reads (an agent relays it): plain words, no "idempotency key". MAY_HAVE_RUN is
# also the gateway's sentence for the same moment (montymi/charon idempotency.py), word for word.
MAY_HAVE_RUN = "This may already have run, or may still be running, so nothing ran again."
KEY_REUSED = (
    "This was sent as a repeat of a different request, so nothing ran. "
    "Send it again as a new request."
)


def may_have_run(check_first: str | None = None) -> str:
    """MAY_HAVE_RUN, then how to find out: the app's own read sentence that shows whether the
    change happened (`check_first`, e.g. "board"), or a plain "check" without one."""
    if check_first:
        return f'{MAY_HAVE_RUN} Check with "{check_first}" before sending it again.'
    return f"{MAY_HAVE_RUN} Check before sending it again."


@dataclass(frozen=True)
class Person:
    """Whom a key belongs to: the issuer and subject of the token the app verified for this run
    (authkit's bearer and the app's provider), never a value the request carries. The issuer is
    part of it, so the same subject at a peer network's identity provider is another person."""

    issuer: str
    subject: str

    def __post_init__(self) -> None:
        for name, value, cap in (("issuer", self.issuer, 1024), ("subject", self.subject, 255)):
            if (
                not isinstance(value, str)
                or not value
                or len(value) > cap
                or any(c.isspace() for c in value)
            ):
                raise ValueError(f"a person's {name} is 1 to {cap} characters, no spaces")

    @classmethod
    def of(cls, bearer: Any) -> Person:
        """The person an authkit Bearer speaks for: its verified issuer and subject. The way an
        app makes one (never from the request's own fields)."""
        return cls(getattr(bearer, "issuer", ""), getattr(bearer, "subject", ""))

    @property
    def scope(self) -> str:
        """How a key store names this person: issuer and subject, a space between (neither may
        hold one)."""
        return f"{self.issuer} {self.subject}"


@dataclass(frozen=True)
class Kept:
    """What a key store holds for a key: `claimed` (a request holds it, or died holding it) or
    `done` (with the first request's status and answer). `age_s`: since it was claimed."""

    state: str
    fingerprint: str
    status: int | None = None
    answer: dict[str, Any] | None = None
    age_s: float = 0.0


class SeenKeys:
    """Keys in this process's memory, for `ttl` seconds, at most `limit` (the oldest go first).
    For tests and a single process that may forget its keys on restart: an app keeps its keys in
    its own database (SQLKeys). The claim is atomic within the process."""

    with_change = False

    def __init__(
        self,
        ttl: float = IDEMPOTENCY_TTL_S,
        limit: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl, self.limit, self.clock = ttl, limit, clock
        self._kept: OrderedDict[Any, tuple[float, Kept]] = OrderedDict()
        self._lock = threading.Lock()

    def _get(self, key: Any) -> Kept | None:
        kept = self._kept.get(key)
        if kept is None or self.clock() - kept[0] > self.ttl:
            self._kept.pop(key, None)
            return None
        return Kept(
            kept[1].state,
            kept[1].fingerprint,
            kept[1].status,
            kept[1].answer,
            self.clock() - kept[0],
        )

    def look(self, person: Person, key: str) -> Kept | None:
        with self._lock:
            return self._get((person.scope, key))

    def claim(self, person: Person, key: str, fingerprint: str) -> Kept | None:
        with self._lock:
            other = self._get((person.scope, key))
            if other is not None:
                return other
            self._kept[(person.scope, key)] = (self.clock(), Kept("claimed", fingerprint))
            while len(self._kept) > self.limit:
                self._kept.popitem(last=False)
            return None

    def finish(self, person: Person, key: str, status: int, answer: dict[str, Any]) -> None:
        with self._lock:
            at, kept = self._kept[(person.scope, key)]
            self._kept[(person.scope, key)] = (at, Kept("done", kept.fingerprint, status, answer))

    def release(self, person: Person, key: str) -> None:
        with self._lock:
            self._kept.pop((person.scope, key), None)


class SQLKeys:
    """Keys in the app's own database, table `langkit_keys`, for `ttl` seconds from their claim.

    `run(sql, params) -> rows` runs one statement with `?` placeholders in the caller's open
    transaction (the convention of the apps' own stores; sqlite3 takes it as is, and an app's
    Postgres store adapts `?`); rows are tuples or mappings, in the order selected. `dialect` is
    `sqlite` or `postgres`, for the table's types only. Create the table once with
    `SQLKeys.SCHEMA[dialect]` through the app's own schema path."""

    TABLE = "langkit_keys"
    SCHEMA = {
        dialect: f"""CREATE TABLE IF NOT EXISTS langkit_keys (
    person TEXT NOT NULL CHECK (length(person) BETWEEN 3 AND 1280),
    key TEXT NOT NULL CHECK (length(key) BETWEEN 1 AND {MAX_IDEMPOTENCY_KEY}),
    fingerprint TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('claimed', 'done')),
    status INTEGER,
    answer TEXT,
    created {real} NOT NULL,
    PRIMARY KEY (person, key))"""
        for dialect, real in (("sqlite", "REAL"), ("postgres", "DOUBLE PRECISION"))
    }

    def __init__(
        self,
        run: Callable[[str, tuple], Any],
        dialect: str,
        *,
        with_change: bool = True,
        ttl: float = IDEMPOTENCY_TTL_S,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if dialect not in self.SCHEMA:
            raise ValueError(f"dialect is one of {sorted(self.SCHEMA)}")
        self.run, self.dialect, self.with_change = run, dialect, with_change
        self.ttl, self.clock = ttl, clock

    # SQLAlchemy's dialect names, as SCHEMA's
    DIALECTS = {"postgresql": "postgres", "sqlite": "sqlite"}

    @classmethod
    def of_sqlalchemy(cls, session: Any, **kwargs: Any) -> SQLKeys:
        """SQLKeys over a SQLAlchemy session (or a function returning the one that holds the
        change now, sqlalchemy_run), its dialect read from the session's database: the app names
        neither, so its tests on SQLite and its Postgres in production keep keys the same way."""
        now = session if hasattr(session, "execute") else session()
        name = now.get_bind().dialect.name
        if name not in cls.DIALECTS:
            raise ValueError(f"SQLKeys keeps keys on {sorted(cls.DIALECTS)}, not {name}")
        return cls(sqlalchemy_run(session), cls.DIALECTS[name], **kwargs)

    @classmethod
    def of_connections(cls, connect: Callable[[], Any], dialect: str, **kwargs: Any) -> SQLKeys:
        """SQLKeys over an app store that opens a connection per call (`with connect() as c:
        c.execute(sql, params); c.commit()`, sqlite3's surface; the manager's and chess's stores
        give it on SQLite and Postgres alike). Each statement runs on its own connection and is
        committed, so the keys are outside the change's transaction: `with_change` is False, and
        the app needs runs.version (run_request refuses it otherwise)."""

        def run(sql: str, params: tuple) -> list[Any]:
            with connect() as conn:
                cursor = conn.execute(sql, params)
                rows = list(cursor.fetchall()) if getattr(cursor, "description", None) else []
                conn.commit()
                return rows

        if kwargs.get("with_change"):
            raise ValueError(
                "a store that commits each statement is never in the change's transaction"
            )
        return cls(run, dialect, **{**kwargs, "with_change": False})

    # When this process last deleted expired keys, per dialect and clock: an app makes a store
    # per request, and prunes at most once every PRUNE_EVERY_S.
    _pruned: dict[tuple[str, int], float] = {}

    def _prune(self, now: float) -> None:
        mark = (self.dialect, id(self.clock))
        if now - SQLKeys._pruned.get(mark, float("-inf")) >= PRUNE_EVERY_S:
            SQLKeys._pruned[mark] = now
            self.run("DELETE FROM langkit_keys WHERE created < ?", (now - self.ttl,))

    @staticmethod
    def _row(row: Any) -> tuple:
        return tuple(row.values()) if isinstance(row, dict) else tuple(row)

    def _get(self, person: Person, key: str, now: float) -> Kept | None:
        rows = self.run(
            "SELECT state, fingerprint, status, answer, created FROM langkit_keys "
            "WHERE person = ? AND key = ?",
            (person.scope, key),
        )
        if not rows:
            return None
        state, fingerprint, status, answer, created = self._row(rows[0])
        if now - created > self.ttl:
            return None
        return Kept(
            state, fingerprint, status, json.loads(answer) if answer else None, now - created
        )

    def look(self, person: Person, key: str) -> Kept | None:
        return self._get(person, key, self.clock())

    def _read_committed(self) -> None:
        """On Postgres a claim must run at READ COMMITTED: after waiting on another request's
        row, the re-read below then sees its committed answer. Under REPEATABLE READ or
        SERIALIZABLE it wouldn't, and the request would be told "may have run" instead of
        getting the first answer."""
        if self.dialect != "postgres":
            return
        level = self._row(self.run("SHOW transaction_isolation", ())[0])[0]
        if level != "read committed":
            raise ValueError(f"SQLKeys needs READ COMMITTED on Postgres, not {level}")

    def claim(self, person: Person, key: str, fingerprint: str) -> Kept | None:
        self._read_committed()
        now = self.clock()
        self._prune(now)
        self.run(  # an expired key may be used again
            "DELETE FROM langkit_keys WHERE person = ? AND key = ? AND created < ?",
            (person.scope, key, now - self.ttl),
        )
        # On Postgres this waits for a request holding the key in a transaction not yet
        # committed, then conflicts with its row (never NOWAIT or SKIP LOCKED: the wait is the
        # point). SQLite writers take turns anyway.
        got = self.run(
            "INSERT INTO langkit_keys (person, key, fingerprint, state, created) "
            "VALUES (?, ?, ?, 'claimed', ?) ON CONFLICT (person, key) DO NOTHING RETURNING key",
            (person.scope, key, fingerprint, now),
        )
        if got:
            return None
        return self._get(person, key, now) or Kept("claimed", "", age_s=0.0)

    def finish(self, person: Person, key: str, status: int, answer: dict[str, Any]) -> None:
        text = json.dumps(answer, separators=(",", ":"), ensure_ascii=False)
        self.run(
            "UPDATE langkit_keys SET state = 'done', status = ?, answer = ? "
            "WHERE person = ? AND key = ?",
            (status, text, person.scope, key),
        )

    def release(self, person: Person, key: str) -> None:
        self.run(
            "DELETE FROM langkit_keys WHERE person = ? AND key = ? AND state = 'claimed'",
            (person.scope, key),
        )


def sqlalchemy_run(session: Any) -> Callable[[str, tuple], Any]:
    """`run` for SQLKeys over a SQLAlchemy Session or Connection, in its open transaction; or
    over a function returning the session to use now (an app whose atomic() swaps in a session
    joined to its transaction), so the keys follow whichever session holds the change."""
    from sqlalchemy import text  # only an app that uses SQLAlchemy calls this

    current = session if hasattr(session, "execute") else None

    def run(sql: str, params: tuple) -> Any:
        parts = sql.split("?")
        named = "".join(p + (f":p{i}" if i < len(params) else "") for i, p in enumerate(parts))
        now = current if current is not None else session()
        # The SQL is the caller's own constant text with ? placeholders; every value is bound.
        # nosemgrep: opengrep-rules.python.sqlalchemy.security.audit.avoid-sqlalchemy-text
        result = now.execute(text(named), {f"p{i}": v for i, v in enumerate(params)})
        return list(result) if result.returns_rows else []

    return run


class _Taken(Exception):  # noqa: N818 - another request holds the key: roll back, then answer
    def __init__(self, kept: Kept) -> None:
        self.kept = kept


def _answer_kept(
    kept: Kept, fingerprint: str, check_first: str | None = None
) -> tuple[int, dict[str, Any]]:
    """The answer to a request whose key is already used: the first answer again (replayed), or
    409 when it was another request or the first is still running (or died running), the latter
    saying how to find out (`check_first`)."""
    if kept.fingerprint != fingerprint:
        outcome, out = "conflict", (409, refused(KEY_REUSED, 0))
    elif kept.state == "done" and kept.status is not None and kept.answer is not None:
        outcome, out = "replay", (kept.status, {**kept.answer, "replayed": True})
    else:
        outcome, out = "in_progress", (409, refused(may_have_run(check_first), 0))
    logger.info("langkit_idempotency outcome=%s key_age_s=%d", outcome, kept.age_s)
    return out


def _served(verb: Verb) -> dict[str, Any]:
    """A verb as the grammar serves it: ``services`` only when true."""
    out = asdict(verb)
    if not out.pop("services"):
        return out
    return {**out, "services": True}


def grammar(
    name: str,
    describe: str,
    verbs: Sequence[Verb],
    examples: Sequence[str],
    *,
    run_options: dict[str, Any] | None = None,
    **own: Any,
) -> dict[str, Any]:
    """The grammar response: the shared header, then the app's own keys unchanged."""
    if not name.strip():
        raise ValueError("name is empty")
    ends = len(_SENTENCE_END.findall(describe.strip()))
    if not describe.strip() or ends > MAX_DESCRIBE_SENTENCES:
        raise ValueError(f"describe must be 1 to {MAX_DESCRIBE_SENTENCES} sentences, not {ends}")
    words = [v.word for v in verbs]
    if not words or len(words) != len(set(words)):
        raise ValueError("verbs must be non-empty and each listed once")
    if len(examples) < 3:
        raise ValueError("at least 3 examples")
    clash = set(own) & set(SHARED)
    if clash:
        raise ValueError(f"the app's own keys may not reuse {sorted(clash)}")
    head = {
        "language": LANGUAGE,
        "name": name,
        "describe": describe.strip(),
        "verbs": [_served(v) for v in verbs],
        "examples": list(examples),
    }
    if run_options is not None:
        head["runs"] = run_options
    return {**head, **own}


def token(text: str, at: int, role: str) -> dict[str, Any]:
    if role not in ROLES:
        raise ValueError(f"token {text!r}: role must be one of {ROLES}")
    return {"text": text, "at": at, "role": role}


def verb_of(canonical: str) -> str:
    return canonical.split(maxsplit=1)[0].lower() if canonical.strip() else ""


def accepted(
    grammar_: dict[str, Any],
    canonical: str,
    tokens: Sequence[dict[str, Any]],
    *,
    effect: str | None = None,
    read_as: Sequence[str] = (),
) -> dict[str, Any]:
    """A check answer for a sentence that reads. `effect` defaults to the verb's; give "read" for
    a sentence of a write verb that changes nothing ("plan for opponent")."""
    word = verb_of(canonical)
    verb = next((v for v in grammar_["verbs"] if v["word"] == word), None)
    if verb is None:
        raise ValueError(f"{canonical!r} starts with {word!r}, which is not in the grammar")
    effect = effect or verb["effect"]
    if effect not in EFFECTS:
        raise ValueError(f"effect must be one of {EFFECTS}")
    if verb["effect"] == "read" and effect == "write":
        raise ValueError(f"{canonical!r}: the read verb {word!r} can't write")
    return {
        "ok": True,
        "language": LANGUAGE,
        "verb": word,
        "kind": verb["kind"],
        "effect": effect,
        "canonical": canonical,
        "tokens": list(tokens),
        "read_as": list(read_as),
    }


def refused(
    message: str, at: int, tokens: Sequence[dict[str, Any]] = (), suggest: Sequence[str] = ()
) -> dict[str, Any]:
    """A check answer for a sentence that doesn't read. `message` says what was wrong, then what
    to type. Today's top-level `message` and `at` stay for one release (language.md)."""
    return {
        "ok": False,
        "language": LANGUAGE,
        "tokens": list(tokens),
        "error": {"at": at, "message": message, "suggest": list(suggest)},
        "message": message,
        "at": at,
    }


def suggest(word: str, options: Sequence[str], n: int = 3) -> list[str]:
    """Likely intended words, closest first."""
    return difflib.get_close_matches(word.lower(), [o.lower() for o in options], n=n, cutoff=0.6)


def bind(answer: dict[str, Any], expect: Any, canonical: Any = None) -> None:
    """Before a run: refuse unless the app's own reading of the sentence is what the caller sent.

    `answer` is the app's check of the sentence, signed in. A sentence that doesn't read is not
    refused here: return `answer` itself (200). Raises Refused(400) for a bad request and
    Refused(409) when the effect or the canonical sentence differs."""
    if expect not in EFFECTS:
        raise Refused(400, refused("Send expect: read or write.", 0))
    if canonical is not None and not isinstance(canonical, str):
        raise Refused(400, refused("canonical must be text.", 0))
    if not answer["ok"]:
        return
    if answer["effect"] != expect:
        does = "changes something" if answer["effect"] == "write" else "only reads"
        raise Refused(
            409, refused(f"This sentence {does}; it was sent as {expect}.", 0, answer["tokens"])
        )
    if canonical is not None and canonical != answer["canonical"]:
        raise Refused(
            409,
            refused(
                f'This reads as "{answer["canonical"]}", not the "{canonical}" that was checked.',
                0,
                answer["tokens"],
            ),
        )


def capability(app_id: str, verb: str) -> str:
    return f"{app_id}.{verb}"


def ran(app_id: str, answer: dict[str, Any], result: Any) -> dict[str, Any]:
    """The run answer after the sentence ran."""
    return {
        "ok": True,
        "language": LANGUAGE,
        "capability": capability(app_id, answer["verb"]),
        "canonical": answer["canonical"],
        "effect": answer["effect"],
        "result": result,
    }


def note(level: str, message: str) -> dict[str, str]:
    """Something the person should know before a sentence runs: `warn` or `info`."""
    if level not in LEVELS:
        raise ValueError(f"note level must be one of {LEVELS}")
    if not message.strip():
        raise ValueError("note message is empty")
    return {"level": level, "message": message}


def dried(
    app_id: str,
    answer: dict[str, Any],
    would: str,
    notes: Sequence[dict[str, str]] = (),
    version: str | None = None,
) -> dict[str, Any]:
    """The answer to a dry run: what running it would do, changing nothing."""
    if not would.strip():
        raise ValueError("would is empty: say what running it would change")
    out = {
        "ok": True,
        "language": LANGUAGE,
        "dry": True,
        "capability": capability(app_id, answer["verb"]),
        "canonical": answer["canonical"],
        "effect": answer["effect"],
        "would": would,
        "notes": list(notes),
    }
    if version is not None:
        out["version"] = version
    return out


def _bad(message: str, status: int = 400) -> Refused:
    return Refused(status, refused(message, 0))


def _items(body: Any, grammar_: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    """(items, is_batch) from a run request, or Refused(400/413)."""
    if not isinstance(body, dict):
        raise _bad("Send a JSON object.")
    if "batch" in body:
        if "q" in body:
            raise _bad("Send q or batch, not both.")
        batch = (grammar_.get("runs") or {}).get("batch")
        if not batch:
            raise _bad("This app runs one sentence at a time.")
        items = body["batch"]
        if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
            raise _bad("batch must be a non-empty list of {q, expect, canonical}.")
        if len(items) > batch["max"]:
            raise _bad(f"At most {batch['max']} sentences at once.", 413)
        return items, True
    return [body], False


def _versioned(grammar_: dict[str, Any]) -> bool:
    return bool((grammar_.get("runs") or {}).get("version"))


def _idempotency_key(body: dict[str, Any], grammar_: dict[str, Any]) -> str | None:
    """The request's idempotency key, when the grammar declares runs.idempotency and this is a
    real run (a dry run changes nothing, so it has nothing to run once). An app that doesn't
    declare it is never sent one (the gateway withholds it), and ignores one if it is."""
    if body.get("dry") or not (grammar_.get("runs") or {}).get("idempotency"):
        return None
    key = body.get("idempotency_key")
    if key is None:
        return None
    if not isinstance(key, str) or not 0 < len(key) <= MAX_IDEMPOTENCY_KEY:
        raise _bad(f"idempotency_key is 1 to {MAX_IDEMPOTENCY_KEY} characters.")
    return key


def _fingerprint(answers: list[dict[str, Any]], items: list[dict[str, Any]], is_batch: bool) -> str:
    """What makes two runs the same request: each sentence as the app reads it, and its expect."""
    pairs = [[i.get("expect"), a.get("canonical")] for a, i in zip(answers, items, strict=True)]
    return json.dumps([is_batch, pairs], separators=(",", ":"))


def run_request(
    body: Any,
    grammar_: dict[str, Any],
    app_id: str,
    *,
    read: Any,
    dry: Any,
    execute: Any,
    version: Any = None,
    atomic: Any = None,
    seen: Any = None,
    person: Person | None = None,
    check_first: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """The whole of POST run, one sentence or a batch, as (status, answer).

    The app passes its own pieces, all as the signed-in person:
      read(q) -> check answer              the signed-in parse (check's shape)
      dry(answer) -> (would, notes)        every rule the run applies, changing nothing;
                                           raise Refused for what the run would refuse
      execute(answer) -> result            the change itself
      version() -> str                     the current state mark (when runs.version is true)
      atomic(callable) -> value            run callable all-or-nothing (a transaction), when
                                           runs.batch.atomic is true

      seen, person                         when runs.idempotency is true: where keys are
                                           kept (SQLKeys in the app's database; SeenKeys for
                                           tests), and the Person of the verified token
      check_first                          the app's read sentence that shows whether a change
                                           happened ("board"): named when a run may have run

    Every item is read, bound to its expect and canonical, and dry-run before any runs; if any
    is refused, nothing runs. A write needs the version a dry run returned (428, 409 if stale).

    With runs.idempotency, a run with an `idempotency_key` this person already ran (within the
    store's 24 hours) runs nothing: the same request answers what the first answered, with
    `"replayed": true`, before anything is checked again; another request with that key is
    refused with 409. Only runs that reached the change are kept; a refusal before it keeps
    nothing, so the key can be sent again.
    """
    try:
        items, is_batch = _items(body, grammar_)
        if not isinstance(body.get("dry", False), bool):
            raise _bad("dry must be true or false.")
        key = _idempotency_key(body, grammar_)
        answers = []
        for item in items:
            q = item.get("q")
            if not isinstance(q, str):
                raise _bad("Every sentence needs q.")
            answer = read(q)
            bind(answer, item.get("expect"), item.get("canonical"))
            answers.append(answer)
    except Refused as e:
        return e.status, e.answer

    fingerprint = ""
    if key is not None:
        if seen is None:
            raise ValueError("runs.idempotency is true but no seen store was given")
        if person is None:  # a request no token speaks for (a browser session): keys are a token's
            return 400, refused("Only a signed-in token's run takes an idempotency key.", 0)
        if not isinstance(person, Person):
            raise TypeError("person is a langkit.Person: the verified token's issuer and subject")
        if seen.with_change and atomic is None:
            raise ValueError("a key store that joins the change needs atomic()")
        if not seen.with_change and not _versioned(grammar_):
            # Outside the change's transaction a run that stopped after the change leaves its
            # key held; a retry with a new key is then stopped only by the version it carries.
            raise ValueError("a key store outside the change needs runs.version")
        fingerprint = _fingerprint(answers, items, is_batch)
        kept = seen.look(person, key)
        if kept is not None:  # before anything is checked again
            return _answer_kept(kept, fingerprint, check_first)

    checked: list[dict[str, Any]] = []
    failed = False
    dry_run = bool(body.get("dry"))
    for answer in answers:
        if not answer["ok"]:
            checked.append(answer)
            failed = True
            continue
        if not dry_run and answer["effect"] == "read":
            checked.append(answer)  # a read is its own check: nothing to protect
            continue
        try:
            would, notes = dry(answer)
            checked.append(dried(app_id, answer, would, notes))
        except Refused as e:
            checked.append({**e.answer, "status": e.status})
            failed = True
    if not is_batch and failed:
        only = checked[0]
        return only.pop("status", 200), only
    if failed:
        return 200, {"ok": False, "language": LANGUAGE, "ran": 0, "items": checked}

    current = version() if _versioned(grammar_) and version else None
    if dry_run:
        if not is_batch:
            out = checked[0]
        else:
            out = {"ok": True, "language": LANGUAGE, "dry": True, "items": checked}
        if current is not None:
            out["version"] = current
        return 200, out

    writes = any(a["effect"] == "write" for a in answers)
    if writes and _versioned(grammar_):
        sent = body.get("version")
        if sent is None:
            return 428, refused("Check it first: run it with dry, then send its version.", 0)
        if sent != current:
            if key is not None:
                # The first copy of this request may have committed between the look above and
                # this check: then its answer is this request's answer, not a stale version.
                kept = seen.look(person, key)
                if kept is not None:
                    return _answer_kept(kept, fingerprint, check_first)
            return 409, refused("Something changed since this was checked. Check it again.", 0)

    batch = (grammar_["runs"].get("batch") or {}) if is_batch else {}
    if is_batch and batch.get("atomic") and atomic is None:
        raise ValueError("runs.batch.atomic is true but no atomic() was given")
    joined = key is not None and seen.with_change  # the key commits with the change

    def change() -> tuple[int, dict[str, Any]]:
        """Claim the key, make the change, keep its answer. Inside atomic() when the key store
        joins the change, so all of it commits together or none of it does."""
        if key is not None:
            other = seen.claim(person, key, fingerprint)
            if other is not None:
                raise _Taken(other)
        if not is_batch:
            out: dict[str, Any] = ran(app_id, answers[0], execute(answers[0]))
        else:
            done: list[dict[str, Any]] = []
            if batch.get("atomic") and not joined:
                try:
                    results = atomic(lambda: [execute(a) for a in answers])
                except Refused as e:  # the transaction rolled back: nothing ran
                    raise _BatchRefused(e) from None
                done = [ran(app_id, a, r) for a, r in zip(answers, results, strict=True)]
            elif batch.get("atomic"):  # already inside atomic(): a refusal rolls it all back
                done = [ran(app_id, a, execute(a)) for a in answers]
            else:
                for answer in answers:
                    try:
                        done.append(ran(app_id, answer, execute(answer)))
                    except Refused as e:
                        done.append({**e.answer, "status": e.status})
                        break
            out = {
                "ok": len(done) == len(answers) and all(d.get("ok") for d in done),
                "language": LANGUAGE,
                "ran": sum(1 for d in done if d.get("ok")),
                "items": done,
            }
            if _versioned(grammar_) and version:
                out["version"] = version()
        if key is not None:
            seen.finish(person, key, 200, out)
            logger.info("langkit_idempotency outcome=new key_age_s=0")
        return 200, out

    def refused_batch(e: Refused) -> tuple[int, dict[str, Any]]:
        return 200, {
            "ok": False,
            "language": LANGUAGE,
            "ran": 0,
            "items": [{**e.answer, "status": e.status}],
        }

    try:
        if joined:
            return atomic(change)
        try:
            return change()
        except (Refused, _BatchRefused):
            if key is not None:
                seen.release(person, key)  # nothing changed: the key may be sent again
            raise
    except _Taken as taken:  # rolled back before anything changed
        return _answer_kept(taken.kept, fingerprint, check_first)
    except _BatchRefused as e:
        return refused_batch(e.refused)
    except Refused as e:
        if is_batch:  # inside atomic(): the whole batch rolled back
            return refused_batch(e)
        raise


class _BatchRefused(Exception):  # noqa: N818 - an atomic batch rolled back
    def __init__(self, refused_: Refused) -> None:
        self.refused = refused_


__all__ = [
    "EFFECTS",
    "KINDS",
    "LANGUAGE",
    "LEVELS",
    "OUTCOMES",
    "MAY_HAVE_RUN",
    "KEY_REUSED",
    "may_have_run",
    "Person",
    "ROLES",
    "Kept",
    "Refused",
    "SQLKeys",
    "SeenKeys",
    "Verb",
    "accepted",
    "bind",
    "capability",
    "dried",
    "grammar",
    "note",
    "ran",
    "refused",
    "run_request",
    "runs",
    "sqlalchemy_run",
    "suggest",
    "token",
    "verb_of",
]
