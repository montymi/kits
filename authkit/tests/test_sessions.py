"""Browser sessions end to end: the routes, the cookie, renewal and logout notices."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import ISSUER
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from authkit import RENEW_AFTER_S
from authkit.fastapi import unguarded_routes
from authkit.seal import SEAL_CLAIM
from authkit.sessions import BrowserSessions, hash_token


@dataclass
class Row:
    token_hash: str
    subject: str
    roles: frozenset[str]
    session_id: str | None
    refresh_token: str | None
    renewed_at: float


class Memory:
    """The smallest SessionStore: a dict."""

    def __init__(self):
        self.rows: dict[str, Row] = {}

    def web_session(self, token_hash):
        return self.rows.get(token_hash)

    def start_web_session(self, token_hash, subject, roles, session_id, refresh_token):
        self.rows[token_hash] = Row(
            token_hash, subject, roles, session_id, refresh_token, time.time()
        )

    def renew_web_session(self, token_hash, roles, refresh_token):
        row = self.rows[token_hash]
        row.roles, row.refresh_token, row.renewed_at = roles, refresh_token, time.time()

    def end_web_sessions(self, *, token_hash=None, subject=None, session_id=None):
        gone = [
            h
            for h, r in self.rows.items()
            if h == token_hash or r.subject == subject or r.session_id == session_id
        ]
        for h in gone:
            del self.rows[h]
        return len(gone)


@pytest.fixture
def store():
    return Memory()


@pytest.fixture
def sessions(cfg, idp, store):
    return BrowserSessions(
        app="chess", config=lambda: cfg, store=lambda: store, http=idp.http, keys=idp.keys
    )


@pytest.fixture
def client(sessions):
    app = FastAPI()
    app.include_router(sessions.router)

    @app.get("/private")
    def private(who: str = Depends(sessions.current)):
        return {"who": who}

    @app.get("/either")
    def either(who: str | None = Depends(sessions.optional)):
        return {"who": who}

    return TestClient(app, base_url="https://chess.test", follow_redirects=False)


def sign_in(client, idp, return_to="/library"):
    begun = client.get("/api/auth/start", params={"return_to": return_to})
    assert begun.status_code == 303
    query = {k: v[0] for k, v in parse_qs(urlsplit(begun.headers["location"]).query).items()}
    idp.sent_nonce = query["nonce"]
    return client.get("/api/auth/callback", params={"code": "good-code", "state": query["state"]})


class TestSignIn:
    def test_a_guest_is_refused_where_sign_in_is_needed_and_known_where_it_is_not(self, client):
        assert client.get("/private").status_code == 401
        assert client.get("/either").json() == {"who": None}
        assert client.get("/api/auth/me").json() == {
            "signed_in": False,
            "dev": False,
            "can_sign_in": True,
            "ended": None,
        }

    def test_start_sets_a_login_cookie_scoped_to_the_auth_routes(self, client):
        response = client.get("/api/auth/start")
        assert response.headers["location"].startswith(f"{ISSUER}/oauth/v2/authorize")
        cookie = response.headers["set-cookie"]
        assert "chess_login=" in cookie and "Path=/api/auth" in cookie
        assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie

    def test_a_person_signs_in_and_is_known_afterwards(self, client, idp, store):
        done = sign_in(client, idp)
        assert done.status_code == 303 and done.headers["location"] == "/library"
        assert "chess_session=" in done.headers["set-cookie"]
        assert client.get("/private").json() == {"who": "user-1"}
        assert client.get("/api/auth/me").json()["subject"] == "user-1"
        # Only the hash of the token is kept, never the token.
        token = client.cookies["chess_session"]
        assert list(store.rows) == [hash_token(token)] and token not in store.rows

    def test_a_failed_sign_in_lands_on_the_failure_page_with_no_session(self, client, idp, store):
        client.get("/api/auth/start")
        done = client.get("/api/auth/callback", params={"code": "x", "state": "wrong"})
        assert done.headers["location"] == "/?signin=failed"
        assert store.rows == {} and "chess_session" not in client.cookies

    def test_a_refusal_names_its_kind_in_the_redirect(self, client, idp):
        idp.roles = {}  # signs in, but holds no role here
        assert sign_in(client, idp).headers["location"] == "/?signin=no_role"

    def test_logout_ends_the_session(self, client, idp, store):
        sign_in(client, idp)
        out = client.post("/api/auth/logout")
        assert out.status_code == 303 and store.rows == {}
        assert client.get("/private").status_code == 401

    def test_sign_in_that_is_off_says_so(self, store):
        off = BrowserSessions(app="chess", config=lambda: None, store=lambda: store)
        app = FastAPI()
        app.include_router(off.router)
        c = TestClient(app, follow_redirects=False)
        assert c.get("/api/auth/start").status_code == 503
        assert c.get("/api/auth/me").json()["can_sign_in"] is False


class TestRenewal:
    def _age(self, store):
        for row in store.rows.values():
            row.renewed_at = time.time() - RENEW_AFTER_S - 1

    def test_roles_are_confirmed_again_when_due(self, client, idp, store):
        sign_in(client, idp)
        self._age(store)
        assert client.get("/private").json() == {"who": "user-1"}
        assert idp.requests[-1]["form"]["grant_type"] == "refresh_token"
        assert next(iter(store.rows.values())).refresh_token == "rt-2"

    def test_a_refusal_at_renewal_ends_the_session(self, client, idp, store):
        sign_in(client, idp)
        self._age(store)
        idp.status = 400
        assert client.get("/private").status_code == 401
        assert store.rows == {}

    def test_a_removed_role_ends_access_and_says_so_once(self, client, idp, store):
        sign_in(client, idp)
        self._age(store)
        idp.roles = {}
        assert client.get("/private").status_code == 401
        idp.roles = {"player": {"org-1": "players.auth.test"}}
        sign_in(client, idp)
        self._age(store)
        idp.roles = {}
        assert client.get("/api/auth/me").json()["ended"] == "removed"
        assert client.get("/api/auth/me").json()["ended"] is None

    def test_a_session_that_ran_out_says_expired(self, client, idp, store):
        sign_in(client, idp)
        self._age(store)
        idp.status = 400
        assert client.get("/api/auth/me").json()["ended"] == "expired"


class TestSeal:
    SHIELD = {"form": "shield", "colour": "ochre", "mark": "crescent"}
    ROUND = {"form": "round", "colour": "moss", "mark": "wave"}

    def test_me_has_it_from_sign_in_and_not_after_sign_out(self, client, idp):
        idp.extra = {SEAL_CLAIM: "shield-ochre-crescent"}
        done = sign_in(client, idp)
        cookie = next(c for c in done.headers.get_list("set-cookie") if "chess_seal=" in c)
        assert "Path=/api/auth" in cookie and "HttpOnly" in cookie and "Secure" in cookie
        assert client.get("/api/auth/me").json()["seal"] == self.SHIELD
        client.post("/api/auth/logout")
        assert "chess_seal" not in client.cookies
        assert "seal" not in client.get("/api/auth/me").json()

    def test_a_changed_or_dropped_seal_follows_at_the_next_renewal(self, client, idp, store):
        idp.extra = {SEAL_CLAIM: "shield-ochre-crescent"}
        sign_in(client, idp)
        for claims, seal in (({SEAL_CLAIM: "round-moss-wave"}, self.ROUND), ({}, None)):
            idp.extra = claims
            for row in store.rows.values():
                row.renewed_at = time.time() - RENEW_AFTER_S - 1
            assert client.get("/api/auth/me").json().get("seal") == seal
            assert client.get("/api/auth/me").json().get("seal") == seal

    def test_an_altered_cookie_or_a_guest_shows_none(self, client, idp):
        client.cookies.set("chess_seal", "shield-ochre-crescent", path="/api/auth")
        assert "seal" not in client.get("/api/auth/me").json()
        sign_in(client, idp)
        client.cookies.set("chess_seal", "<script>", domain="chess.test", path="/api/auth")
        assert "seal" not in client.get("/api/auth/me").json()


class TestDev:
    def test_a_dev_subject_stands_in_and_wins(self, cfg, store):
        s = BrowserSessions(
            app="chess", config=lambda: cfg, store=lambda: store, dev_subject=lambda: "dev"
        )
        app = FastAPI()
        app.include_router(s.router)

        @app.get("/private")
        def private(who: str = Depends(s.current)):
            return {"who": who}

        c = TestClient(app)
        assert c.get("/private").json() == {"who": "dev"}
        assert c.get("/api/auth/me").json() == {
            "signed_in": True,
            "dev": True,
            "can_sign_in": False,
            "ended": None,
        }


class TestMeExtra:
    def test_the_app_adds_its_own_fields(self, cfg, idp, store):
        s = BrowserSessions(
            app="chess",
            config=lambda: cfg,
            store=lambda: store,
            http=idp.http,
            keys=idp.keys,
            me_extra=lambda who: {"reviewer": who == "user-1"},
        )
        app = FastAPI()
        app.include_router(s.router)
        c = TestClient(app, base_url="https://chess.test", follow_redirects=False)
        assert c.get("/api/auth/me").json()["reviewer"] is False
        sign_in(c, idp)
        assert c.get("/api/auth/me").json()["reviewer"] is True


class TestMessages:
    def test_me_carries_the_messages_worded_for_the_app(self, cfg, store):
        s = BrowserSessions(
            app="chess",
            config=lambda: cfg,
            store=lambda: store,
            app_name="Chess",
            request_access_url="https://charon.test/request?app=chess",
        )
        app = FastAPI()
        app.include_router(s.router)
        found = TestClient(app).get("/api/auth/me").json()
        assert "Chess" in found["messages"]["no_role"]["title"]
        assert found["request_access"] == "https://charon.test/request?app=chess"


class TestGuards:
    def test_current_counts_as_a_role_check(self, sessions):
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        app.include_router(sessions.router)

        @app.get("/private")
        def private(who: str = Depends(sessions.current)):
            return who

        @app.get("/open")
        def open_():
            return "x"

        # The auth routes are public on purpose; /open forgot its guard.
        public = {
            f"/api/auth/{p}" for p in ("me", "start", "callback", "logout", "backchannel-logout")
        }
        assert unguarded_routes(app, public) == ["/open"]


def test_closed_registration_blocks_even_a_recent_session(client, idp, sessions):
    sign_in(client, idp)
    sessions.config = lambda: None
    assert client.get("/private").status_code == 401
    assert client.get("/api/auth/me").json()["signed_in"] is False


@pytest.fixture
def writer(sessions, idp):
    """A signed-in browser on an app with a route that reads and writes."""
    idp.single_use = True
    client = _writer(sessions)
    assert sign_in(client, idp).status_code == 303
    return client


def _writer(sessions, cookies=None):
    app = FastAPI()
    app.include_router(sessions.router)

    @app.api_route("/data", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def data(who: str = Depends(sessions.current), again: str | None = Depends(sessions.optional)):
        return {"who": who}

    return TestClient(app, base_url="https://chess.test", follow_redirects=False, cookies=cookies)


def _renewals(idp):
    return [r for r in idp.requests if r["form"]["grant_type"] == "refresh_token"]


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_a_write_is_refused_as_soon_as_the_role_is_gone(writer, store, idp, method):
    idp.roles = {}  # a moment after signing in
    assert writer.get("/data").status_code == 200  # a read keeps its window
    assert writer.request(method, "/data").status_code == 401
    assert not store.rows


def test_each_write_asks_once_and_a_read_does_not(writer, store, idp):
    for asked in (1, 2, 3):
        assert writer.post("/data").status_code == 200
        assert writer.get("/data").status_code == 200
        assert len(_renewals(idp)) == asked
    assert len(store.rows) == 1


def test_parallel_writes_share_checks_and_keep_the_session(writer, store, idp):
    idp.before_answer = lambda _form: time.sleep(0.05)
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda _: writer.post("/data").status_code, range(8)))
    assert answers == [200] * 8
    assert len(store.rows) == 1
    assert len(_renewals(idp)) < 8


def test_a_write_never_relies_on_a_check_that_began_before_it(writer, store, idp):
    decided, release = threading.Event(), threading.Event()

    def hold(_form):
        decided.set()
        assert release.wait(5)

    idp.before_answer = hold
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(writer.post, "/data")
        assert decided.wait(5)  # its answer says the role is held
        idp.roles = {}
        second = pool.submit(writer.post, "/data")
        time.sleep(0.2)  # the second now waits for the first
        release.set()
        assert first.result(5).status_code == 200
        assert second.result(5).status_code == 401
    assert not store.rows


def test_two_workers_writing_at_once_do_not_end_the_session(cfg, writer, store, idp):
    """Each has its own locks, so both spend one refresh token and one of them is refused."""
    other = BrowserSessions(
        app="chess", config=lambda: cfg, store=lambda: store, http=idp.http, keys=idp.keys
    )
    elsewhere = _writer(other, cookies={"chess_session": writer.cookies["chess_session"]})
    first = threading.Event()

    def slow_winner(_form):
        if not first.is_set():
            first.set()
            time.sleep(0.3)  # the winner's new token is not stored yet when the loser is refused

    idp.before_answer = slow_winner
    with ThreadPoolExecutor(2) as pool:
        won = pool.submit(writer.post, "/data")
        assert first.wait(5)
        lost = pool.submit(elsewhere.post, "/data")
        assert (won.result(5).status_code, lost.result(5).status_code) == (200, 200)
    assert len(store.rows) == 1


@pytest.mark.parametrize("outage", ["down", "503", "server_error"])
def test_an_outage_refuses_a_write_and_keeps_the_session(writer, store, idp, outage):
    idp.down = outage == "down"
    if outage != "down":
        idp.status, idp.error = (503, None) if outage == "503" else (400, "server_error")
    refused = writer.post("/data")
    assert refused.status_code == 503
    assert refused.headers["retry-after"]
    assert writer.get("/data").status_code == 200
    next(iter(store.rows.values())).renewed_at -= RENEW_AFTER_S
    assert writer.get("/data").status_code == 503  # a read that is due can't be confirmed either
    assert len(store.rows) == 1
    idp.down, idp.status = False, 200
    assert writer.post("/data").status_code == 200


def test_a_refused_token_still_ends_the_session(writer, store, idp):
    idp.status = 400
    assert writer.post("/data").status_code == 401
    assert not store.rows


@pytest.mark.parametrize("event", ["retirement", "logout"])
def test_withdrawal_during_refresh_cannot_restore_access(
    client, idp, store, sessions, monkeypatch, event
):
    import authkit.sessions as module

    sign_in(client, idp)
    row = next(iter(store.rows.values()))
    row.renewed_at -= RENEW_AFTER_S
    original = module.renew

    def renew(*args, **kwargs):
        identity = original(*args, **kwargs)
        if event == "logout":
            store.end_web_sessions(token_hash=row.token_hash)
        else:
            sessions.config = lambda: None
        return identity

    monkeypatch.setattr(module, "renew", renew)
    assert client.get("/private").status_code == 401
    assert not store.rows


@pytest.mark.parametrize("age", [0, RENEW_AFTER_S + 1])
def test_custom_read_window_can_only_tighten_the_policy(age, cfg, store):
    with pytest.raises(ValueError):
        BrowserSessions(app="chess", config=lambda: cfg, store=lambda: store, role_age_s=age)


@pytest.mark.parametrize(
    ("role", "window", "deadline"),
    [("player", RENEW_AFTER_S, RENEW_AFTER_S), ("player", 30, 30), ("admin", RENEW_AFTER_S, 60)],
)
def test_read_deadline_survives_an_early_request(
    client, sessions, store, idp, monkeypatch, role, window, deadline
):
    from types import SimpleNamespace

    import authkit.sessions as module

    sessions.role = role
    sessions.role_age_s = window
    idp.roles = {role: {"org-1": "players.auth.test"}}
    assert sign_in(client, idp).status_code == 303
    row = next(iter(store.rows.values()))
    clock = SimpleNamespace(now=row.renewed_at + deadline - 1)
    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: clock.now))
    idp.roles = {}
    assert client.get("/private").status_code == 200
    clock.now += 1
    assert client.get("/private").status_code == 401
    assert not store.rows
