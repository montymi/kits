"""Idempotency keys kept in the app's own database (langkit.SQLKeys): a key runs its change once,
across restarts and two copies at once, every answer to it is the first, and it belongs to the
verified person only.

SQLite always; Postgres too when LANGKIT_TEST_DATABASE_URL is set (postgres:16, as the gateway's
GATEWAY_TEST_DATABASE_URL), each test in a schema of its own.
"""

import logging
import os
import secrets
import sqlite3
import threading

import pytest

import langkit
from langkit import Person, Refused, Verb

PG_URL = os.environ.get("LANGKIT_TEST_DATABASE_URL", "").strip() or None
STYX = "https://styx.test"
ALICE, BOB = Person(STYX, "alice"), Person(STYX, "bob")


class SQLiteDB:
    """One SQLite file; each connection takes its turn as a writer (BEGIN IMMEDIATE)."""

    dialect = "sqlite"
    integrity = (sqlite3.IntegrityError,)

    def __init__(self, tmp_path):
        self.path = str(tmp_path / "app.sqlite3")

    def connect(self):
        conn = sqlite3.connect(self.path, isolation_level=None, timeout=10, check_same_thread=False)
        return conn, (lambda sql, params=(): conn.execute(sql, params).fetchall())

    def begin(self, conn, level=None):
        conn.execute("BEGIN IMMEDIATE")


class PostgresDB:
    dialect = "postgres"

    def __init__(self, _tmp_path):
        import psycopg

        self.psycopg = psycopg
        self.integrity = (psycopg.errors.IntegrityError,)
        self.schema = "langkit_" + secrets.token_hex(6)
        with psycopg.connect(PG_URL, autocommit=True) as c:
            c.execute(f"CREATE SCHEMA {self.schema}")

    def connect(self):
        conn = self.psycopg.connect(
            PG_URL, autocommit=True, options=f"-c search_path={self.schema}"
        )

        def run(sql, params=()):
            cur = conn.execute(sql.replace("?", "%s"), params)
            return cur.fetchall() if cur.description else []

        return conn, run

    def begin(self, conn, level=None):
        conn.execute(f"BEGIN ISOLATION LEVEL {level}" if level else "BEGIN")

    def close(self):
        with self.psycopg.connect(PG_URL, autocommit=True) as c:
            c.execute(f"DROP SCHEMA {self.schema} CASCADE")


DATABASES = [SQLiteDB] + ([PostgresDB] if PG_URL else [])


def setup_tables(run, dialect):
    run(langkit.SQLKeys.SCHEMA[dialect])
    run("CREATE TABLE stock (n INTEGER NOT NULL)")
    run("INSERT INTO stock (n) VALUES (0)")


@pytest.fixture(params=DATABASES, ids=lambda d: d.dialect)
def db(request, tmp_path):
    d = request.param(tmp_path)
    conn, run = d.connect()
    setup_tables(run, d.dialect)
    conn.close()
    yield d
    if hasattr(d, "close"):
        d.close()


def shop_grammar(*, version):
    return langkit.grammar(
        "the shop language",
        "Ask for stock, or add some.",
        [
            Verb("stock", "question", "read", "How many."),
            Verb("add", "command", "write", "Add some."),
        ],
        ["stock", "add 2", "add 5"],
        run_options=langkit.runs(version=version, batch=5, atomic=True, idempotency=True),
    )


class Shop:
    """A shop whose stock is a row in the database. `outside`: the change is made somewhere the
    key store's transaction doesn't reach (with_change=False), counted in `self.outside_count`.
    Writes move the version (runs.version), as the manager's and chess's do."""

    def __init__(
        self, db, *, outside=False, crash_after_change=False, pause=None, version=True, level=None
    ):
        self.db, self.outside, self.crash, self.pause = db, outside, crash_after_change, pause
        self.level = level
        self.grammar = shop_grammar(version=version)
        self.conn, self.run = db.connect()
        self.keys = langkit.SQLKeys(self.run, db.dialect, with_change=not outside)
        self.outside_count = 0

    def read(self, q):
        words = q.split()
        if words == ["stock"]:
            return langkit.accepted(self.grammar, "stock", [langkit.token("stock", 0, "verb")])
        if len(words) == 2 and words[0] == "add" and words[1].isdigit():
            toks = [langkit.token("add", 0, "verb"), langkit.token(words[1], 4, "number")]
            return langkit.accepted(self.grammar, f"add {int(words[1])}", toks)
        return langkit.refused("Say stock or add and a number.", 0)

    def dry(self, answer):
        return f"Do {answer['canonical']}.", []

    def execute(self, answer):
        n = int(answer["canonical"].split()[1])
        if n == 13:
            raise Refused(409, langkit.refused("13 is unlucky.", 4))
        if self.pause is not None:
            self.pause()
        if self.outside:
            self.outside_count += n
        else:
            self.run("UPDATE stock SET n = n + ?", (n,))
        if self.crash:
            raise RuntimeError("the process died here")
        return {"stock": self.stock()}

    def stock(self):
        return self.run("SELECT n FROM stock")[0][0]

    def version(self):
        return f"v{self.stock()}-{self.outside_count}"

    def atomic(self, fn):
        self.db.begin(self.conn, self.level)
        try:
            out = fn()
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")
        return out

    check_first = None  # the read sentence named when a run may have run

    def call(self, body, person=ALICE):
        return langkit.run_request(
            body,
            self.grammar,
            "shop",
            read=self.read,
            dry=self.dry,
            execute=self.execute,
            version=self.version,
            atomic=self.atomic,
            seen=self.keys,
            person=person,
            check_first=self.check_first,
        )

    def checked(self, q):
        """The version a dry run of q returns, as the gateway gets it before each write."""
        return self.call({"q": q, "expect": "write", "dry": True})[1].get("version")

    def post(self, q, key="k-1", person=ALICE, version=None):
        body = {"q": q, "expect": "write", "idempotency_key": key}
        if self.grammar["runs"]["version"]:
            body["version"] = version if version is not None else self.checked(q)
        return self.call(body, person)


def outcomes(caplog):
    return [
        r.getMessage().split()[1].split("=")[1]
        for r in caplog.records
        if r.getMessage().startswith("langkit_idempotency")
    ]


def test_each_outcome_answers_as_the_contract_says(db, caplog):
    caplog.set_level(logging.INFO, logger="langkit")
    shop = Shop(db)
    first = shop.post("add 2")
    seen = {"new": first, "replay": shop.post("add 2"), "conflict": shop.post("add 3")}
    held = Shop(db, outside=True, crash_after_change=True)
    with pytest.raises(RuntimeError):  # it died holding the key
        held.post("add 2", key="k-held")
    seen["in_progress"] = held.post("add 2", key="k-held")
    assert sorted(seen) == sorted(langkit.OUTCOMES)
    assert outcomes(caplog) == list(seen)
    assert first[0] == 200 and "replayed" not in first[1]
    assert seen["replay"] == (200, {**first[1], "replayed": True})
    assert seen["conflict"][0] == 409 and langkit.KEY_REUSED in seen["conflict"][1]["message"]
    assert seen["in_progress"][0] == 409
    assert langkit.MAY_HAVE_RUN in seen["in_progress"][1]["message"]
    assert shop.stock() == 2


def test_a_key_is_one_persons_only(db):
    shop = Shop(db)
    alices = shop.post("add 2", person=ALICE)
    bobs = shop.post("add 2", person=BOB)  # the same key: bob's own, never alice's answer
    assert "replayed" not in bobs[1] and bobs[1]["result"] != alices[1]["result"]
    peer = Person("https://styx.peer.test", "alice")  # the same subject at another issuer
    assert "replayed" not in shop.post("add 2", person=peer)[1]
    assert shop.stock() == 6


def test_the_person_is_never_a_plain_value(db):
    shop = Shop(db)
    for person in ("alice", {"issuer": STYX, "subject": "alice"}):
        with pytest.raises(TypeError, match="langkit.Person"):
            shop.post("add 2", person=person)
    for issuer, subject in (("", "a"), (STYX, ""), (STYX, "a b"), (STYX, "x" * 256)):
        with pytest.raises(ValueError):
            Person(issuer, subject)
    assert shop.stock() == 0


def test_a_restart_still_replays(db):
    first = Shop(db).post("add 2")
    after = Shop(db)  # a new process: a new connection and store on the same database
    assert after.post("add 2", version="stale") == (200, {**first[1], "replayed": True})
    assert after.stock() == 2


def test_two_copies_at_once_run_once_and_answer_alike(db):
    started, release = threading.Event(), threading.Event()

    def slow():
        started.set()
        assert release.wait(5)

    first, second = Shop(db, pause=slow), Shop(db)
    checked = second.checked("add 2")  # both copies carry the version the gateway checked
    answers = {}
    t = threading.Thread(
        target=lambda: answers.__setitem__("first", first.post("add 2", version=checked))
    )
    t.start()
    assert started.wait(5)  # the first holds the key, its change not yet committed
    u = threading.Thread(
        target=lambda: answers.__setitem__("second", second.post("add 2", version=checked))
    )
    u.start()
    u.join(0.3)
    assert u.is_alive(), "the second copy waits for the first"
    release.set()
    t.join(5)
    u.join(5)
    assert answers["second"] == (200, {**answers["first"][1], "replayed": True})
    assert second.stock() == 2


def test_a_copy_that_reads_the_version_after_the_first_committed_still_replays(db):
    """The race between the look and the version check: the second copy looked before the first
    committed, then read the version after. It gets the first answer, not "something changed"."""
    shop = Shop(db)
    checked = shop.checked("add 2")
    first = shop.post("add 2", version=checked)
    looks = []
    real_look = shop.keys.look

    def look_too_early(person, key):
        looks.append(key)
        return None if len(looks) == 1 else real_look(person, key)

    shop.keys.look = look_too_early
    assert shop.post("add 2", version=checked) == (200, {**first[1], "replayed": True})
    assert len(looks) == 2 and shop.stock() == 2


def test_a_refusal_rolls_the_key_back_and_it_can_be_sent_again(db):
    shop = Shop(db)
    with pytest.raises(Refused):
        shop.post("add 13", key="k-13")
    assert shop.keys.look(ALICE, "k-13") is None
    assert shop.post("add 2", key="k-13")[0] == 200
    assert shop.stock() == 2


def test_outside_the_transaction_a_refusal_releases_the_key(db):
    shop = Shop(db, outside=True)
    with pytest.raises(Refused):
        shop.post("add 13", key="k-13")
    assert shop.keys.look(ALICE, "k-13") is None
    assert shop.post("add 2", key="k-13")[0] == 200
    assert shop.outside_count == 2


def test_outside_the_transaction_a_crash_after_the_change_never_runs_it_again(db):
    shop = Shop(db, outside=True, crash_after_change=True)
    checked = shop.checked("add 2")
    with pytest.raises(RuntimeError):
        shop.post("add 2", version=checked)
    assert shop.outside_count == 2
    shop.crash = False
    status, answer = shop.post("add 2", version=checked)  # the same key again: held
    assert status == 409 and langkit.MAY_HAVE_RUN in answer["message"]
    status, answer = shop.post("add 2", key="k-new", version=checked)  # a new key: stale
    assert status == 409 and "Something changed" in answer["message"]
    assert shop.outside_count == 2  # changed once


def test_outside_the_transaction_needs_a_version(db):
    shop = Shop(db, outside=True, version=False)
    with pytest.raises(ValueError, match="runs.version"):
        shop.post("add 2")
    assert shop.outside_count == 0


def test_inside_the_transaction_without_versions_a_key_still_runs_once(db):
    shop = Shop(db, version=False)  # chef: no version check, the key is its only guard
    first = shop.post("add 2")
    assert shop.post("add 2") == (200, {**first[1], "replayed": True})
    assert shop.stock() == 2


def test_inside_the_transaction_a_crash_keeps_nothing(db):
    shop = Shop(db, crash_after_change=True)
    with pytest.raises(RuntimeError):
        shop.post("add 2")
    assert shop.stock() == 0 and shop.keys.look(ALICE, "k-1") is None
    shop.crash = False
    assert shop.post("add 2")[0] == 200 and shop.stock() == 2


def test_an_expired_key_is_deleted_and_may_be_used_again(db):
    now = [1_000_000.0]
    shop = Shop(db)
    shop.keys = langkit.SQLKeys(shop.run, db.dialect, clock=lambda: now[0])
    shop.post("add 2")
    now[0] += langkit.IDEMPOTENCY_TTL_S + 1
    assert shop.keys.look(ALICE, "k-1") is None
    again = shop.post("add 2")
    assert again[0] == 200 and "replayed" not in again[1]  # ran anew
    assert shop.post("add 3")[0] == 409  # and the key is taken again, by this request
    assert shop.stock() == 4


def test_a_store_that_joins_the_change_needs_atomic(db):
    shop = Shop(db, version=False)
    with pytest.raises(ValueError, match="atomic"):
        langkit.run_request(
            {"q": "add 2", "expect": "write", "idempotency_key": "k"},
            shop.grammar,
            "shop",
            read=shop.read,
            dry=shop.dry,
            execute=shop.execute,
            seen=shop.keys,
            person=ALICE,
        )


@pytest.mark.skipif(not PG_URL, reason="Postgres only: LANGKIT_TEST_DATABASE_URL")
def test_postgres_claims_only_at_read_committed(tmp_path):
    db = PostgresDB(tmp_path)
    try:
        conn, run = db.connect()
        setup_tables(run, "postgres")
        conn.close()
        for level in ("REPEATABLE READ", "SERIALIZABLE"):
            shop = Shop(db, version=False, level=level)
            with pytest.raises(ValueError, match="READ COMMITTED"):
                shop.post("add 2")
            assert shop.stock() == 0
        assert Shop(db, version=False, level="READ COMMITTED").post("add 2")[0] == 200
    finally:
        db.close()


def test_the_schema_holds_its_own_rules(db):
    _, run = db.connect()
    with pytest.raises(db.integrity):
        run(
            "INSERT INTO langkit_keys (person, key, fingerprint, state, created) "
            "VALUES ('a b', 'k', 'f', 'maybe', 0)"
        )


def test_in_memory_keys_expire_are_bounded_and_claim_once():
    now = [0.0]
    seen = langkit.SeenKeys(ttl=10, limit=2, clock=lambda: now[0])
    for key in ("a", "b", "c"):
        assert seen.claim(ALICE, key, "f") is None
    assert seen.look(ALICE, "a") is None and seen.look(ALICE, "c").state == "claimed"
    assert seen.claim(ALICE, "c", "f").state == "claimed"  # the second claim finds the first
    assert seen.look(BOB, "c") is None  # another person's key is another key
    now[0] = 11
    assert seen.look(ALICE, "c") is None


def test_sqlalchemy_sessions_run_in_their_transaction(tmp_path):
    sqlalchemy = pytest.importorskip("sqlalchemy")
    from sqlalchemy.orm import Session

    engine = sqlalchemy.create_engine(f"sqlite:///{tmp_path / 'chef.sqlite3'}")
    with Session(engine) as session:
        run = langkit.sqlalchemy_run(session)
        run(langkit.SQLKeys.SCHEMA["sqlite"], ())
        keys = langkit.SQLKeys(run, "sqlite")
        assert keys.claim(ALICE, "k", "f") is None
        session.rollback()  # the claim was in the session's transaction
        assert keys.look(ALICE, "k") is None
        assert keys.claim(ALICE, "k", "f") is None
        keys.finish(ALICE, "k", 200, {"ok": True})
        session.commit()
    with Session(engine) as session:
        kept = langkit.SQLKeys(langkit.sqlalchemy_run(session), "sqlite").look(ALICE, "k")
        assert (kept.state, kept.status, kept.answer) == ("done", 200, {"ok": True})


def test_a_person_is_made_from_a_verified_bearer_only():
    class Bearer:  # authkit.Bearer's two fields that name the person
        def __init__(self, issuer, subject):
            self.issuer, self.subject = issuer, subject

    assert Person.of(Bearer(STYX, "alice")) == ALICE
    for issuer in ("", None):  # a bearer from before authkit named its issuer
        with pytest.raises(ValueError):
            Person.of(Bearer(issuer, "alice"))
    with pytest.raises(ValueError):
        Person.of(object())


def test_a_key_without_a_person_is_refused_not_a_crash(db):
    shop = Shop(db)
    status, answer = shop.post("add 2", person=None)  # a browser session: no token's person
    assert status == 400 and "token" in answer["message"]
    assert shop.stock() == 0


def test_sqlalchemy_runs_follow_the_session_that_holds_the_change(tmp_path):
    sqlalchemy = pytest.importorskip("sqlalchemy")
    from sqlalchemy.orm import Session

    engine = sqlalchemy.create_engine(f"sqlite:///{tmp_path / 'chef.sqlite3'}")
    with engine.begin() as c:
        c.exec_driver_sql(langkit.SQLKeys.SCHEMA["sqlite"])
    current = {}
    keys = langkit.SQLKeys(langkit.sqlalchemy_run(lambda: current["session"]), "sqlite")
    with Session(engine) as one:
        current["session"] = one
        assert keys.claim(ALICE, "k-one", "f") is None
        one.rollback()  # k-one was in this session's transaction: gone with it
    with Session(engine) as two:
        current["session"] = two  # an app's atomic() swapped in another session
        assert keys.claim(ALICE, "k-two", "f") is None
        two.commit()
    with Session(engine) as check:
        current["session"] = check
        assert keys.look(ALICE, "k-one") is None
        assert keys.look(ALICE, "k-two").state == "claimed"


def test_a_store_over_sqlalchemy_reads_its_dialect_from_the_database(tmp_path):
    sqlalchemy = pytest.importorskip("sqlalchemy")
    from sqlalchemy.orm import Session

    engine = sqlalchemy.create_engine(f"sqlite:///{tmp_path / 'app.sqlite3'}")
    with Session(engine) as session:
        keys = langkit.SQLKeys.of_sqlalchemy(lambda: session)
        assert keys.dialect == "sqlite" and keys.with_change
        session.execute(sqlalchemy.text(langkit.SQLKeys.SCHEMA[keys.dialect]))
        assert keys.claim(ALICE, "k", "f") is None and keys.look(ALICE, "k").state == "claimed"
        assert not langkit.SQLKeys.of_sqlalchemy(session, with_change=False).with_change
    if PG_URL:
        pg = sqlalchemy.create_engine(PG_URL.replace("postgresql://", "postgresql+psycopg://", 1))
        with Session(pg) as session:
            assert langkit.SQLKeys.of_sqlalchemy(session).dialect == "postgres"


class PerCallStore:
    """An app store that opens a connection per call, as the manager's and chess's do."""

    def __init__(self, db):
        self.db = db

    def connection(self):
        import contextlib

        @contextlib.contextmanager
        def opened():
            conn, _ = self.db.connect()
            try:
                yield ConnectionSurface(conn, self.db.dialect)
            finally:
                conn.close()

        return opened()


class ConnectionSurface:
    """sqlite3's execute and commit, on either engine (the apps' own wrappers do the same)."""

    def __init__(self, conn, dialect):
        self.conn, self.dialect = conn, dialect

    def execute(self, sql, params=()):
        postgres = self.dialect == "postgres"
        return self.conn.execute(sql.replace("?", "%s") if postgres else sql, params)

    def commit(self):
        self.conn.commit()


def test_a_store_that_opens_a_connection_per_call_keeps_keys_outside_the_change(db):
    keys = langkit.SQLKeys.of_connections(PerCallStore(db).connection, db.dialect)
    assert not keys.with_change
    assert keys.claim(ALICE, "k", "f") is None  # committed at once: another connection sees it
    other = langkit.SQLKeys.of_connections(PerCallStore(db).connection, db.dialect)
    assert other.claim(ALICE, "k", "f").state == "claimed"
    keys.finish(ALICE, "k", 200, {"ok": True})
    assert other.look(ALICE, "k").answer == {"ok": True}
    keys.release(ALICE, "k")  # only a claimed key is given back; a done one stays
    assert other.look(ALICE, "k").state == "done"
    with pytest.raises(ValueError, match="never in the change"):
        langkit.SQLKeys.of_connections(PerCallStore(db).connection, db.dialect, with_change=True)


def test_through_a_per_call_store_a_shop_outside_the_change_runs_once(db):
    shop = Shop(db, outside=True, crash_after_change=True)
    shop.keys = langkit.SQLKeys.of_connections(PerCallStore(db).connection, db.dialect)
    checked = shop.checked("add 2")
    with pytest.raises(RuntimeError):
        shop.post("add 2", version=checked)
    shop.crash = False
    status, answer = shop.post("add 2", version=checked)
    assert status == 409 and langkit.MAY_HAVE_RUN in answer["message"]
    assert shop.outside_count == 2
    with pytest.raises(Refused):  # a refusal gives its key back
        shop.post("add 13", key="k-13")
    assert shop.post("add 1", key="k-13", version=shop.checked("add 1"))[0] == 200


def test_may_have_run_says_how_to_find_out(db):
    shop = Shop(db, outside=True, crash_after_change=True)
    shop.check_first = "stock"  # the shop's own read: it shows whether the add happened
    checked = shop.checked("add 2")
    with pytest.raises(RuntimeError):
        shop.post("add 2", version=checked)
    shop.crash = False
    message = shop.post("add 2", version=checked)[1]["message"]
    assert message == langkit.may_have_run("stock")
    assert message.startswith(langkit.MAY_HAVE_RUN) and 'Check with "stock"' in message
    assert langkit.may_have_run().endswith("Check before sending it again.")  # without a sentence


def test_what_a_person_reads_never_says_idempotency_key():
    """Messages an agent relays to the person: plain words (the browser-only 400 is a developer's,
    reached by no page of the apps, and keeps its words)."""
    for said in (
        langkit.MAY_HAVE_RUN,
        langkit.KEY_REUSED,
        langkit.may_have_run(),
        langkit.may_have_run("board"),
    ):
        assert "idempotency" not in said.lower() and " key" not in said.lower(), said
