"""Signing in, over the wire: authkit's login flow and BrowserSessions against a real auth service."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import httpx
from conftest import sign_in


def test_a_guest_is_known_as_one_and_refused_where_sign_in_is_needed(browser):
    assert browser.get("/api/notes").status_code == 401
    me = browser.get("/api/auth/me").json()
    assert (me["signed_in"], me["can_sign_in"], me["ended"]) == (False, True, None)


def test_signing_in_lands_where_the_person_was_and_makes_a_session(browser, idp):
    done = sign_in(browser, idp, return_to="/library")
    assert done.status_code == 303 and done.headers["location"] == "/library"
    me = browser.get("/api/auth/me").json()
    assert me["signed_in"] is True and me["subject"] == "user-1"
    assert "reference_session" in browser.cookies


def test_the_trip_to_the_auth_service_is_pkce_asks_no_email_and_sends_no_secret(
    browser, idp
):
    sign_in(browser, idp)
    asked = next(r for r in idp.requests if r["endpoint"] == "authorize")
    assert asked["code_challenge_method"] == "S256" and asked["code_challenge"]
    assert asked["state"] and asked["nonce"] and asked["response_type"] == "code"
    assert "email" not in asked["scope"].split()
    exchanged = next(r for r in idp.requests if r["endpoint"] == "token")
    assert (
        exchanged["client_id"] and "client_secret" not in exchanged
    )  # a public client


def test_a_person_with_no_role_here_is_refused_and_told_why(browser, idp):
    idp.roles = {}
    done = sign_in(browser, idp)
    assert done.headers["location"] == "/?signin=no_role"
    assert browser.get("/api/notes").status_code == 401


def test_a_refusal_at_the_auth_service_leaves_nobody_signed_in(browser, idp):
    idp.deny = True
    done = sign_in(browser, idp)
    assert done.headers["location"].startswith("/?signin=")
    assert browser.get("/api/auth/me").json()["signed_in"] is False


def test_a_forged_state_is_refused(browser, idp):
    start = browser.get("/api/auth/start")
    authorize = httpx.get(start.headers["location"], follow_redirects=False, timeout=10)
    parts = urlsplit(authorize.headers["location"])
    query = parse_qs(parts.query)
    done = browser.get(
        f"{parts.path}", params={"code": query["code"][0], "state": "forged"}
    )
    assert done.headers["location"].startswith("/?signin=")
    assert browser.get("/api/auth/me").json()["signed_in"] is False


def test_each_person_sees_only_their_own_notes(app_url, idp):
    with (
        httpx.Client(base_url=app_url, timeout=10) as ana,
        httpx.Client(base_url=app_url, timeout=10) as bo,
    ):
        idp.subject = "ana"
        sign_in(ana, idp)
        idp.subject = "bo"
        sign_in(bo, idp)
        assert ana.post("/api/notes", json={"body": "ana's"}).status_code == 201
        assert [n["body"] for n in ana.get("/api/notes").json()["notes"]] == ["ana's"]
        assert bo.get("/api/notes").json() == {"notes": []}


def test_logging_out_ends_the_session_on_the_server_not_just_in_the_browser(
    browser, idp, app_url
):
    sign_in(browser, idp)
    assert browser.get("/api/notes").status_code == 200
    stolen = browser.cookies[
        "reference_session"
    ]  # a copy of the cookie, kept by someone else
    assert browser.post("/api/auth/logout").status_code == 303
    assert browser.get("/api/notes").status_code == 401  # the browser lost its cookie
    replayed = httpx.get(
        f"{app_url}/api/notes", cookies={"reference_session": stolen}, timeout=10
    )
    assert replayed.status_code == 401  # and the server no longer honours the old one


def test_the_auth_service_can_end_a_session_from_its_side(browser, idp):
    """Back-channel logout: a sign-out elsewhere, or a removed role, ends this one."""
    sign_in(browser, idp)
    assert browser.get("/api/notes").status_code == 200
    ended = httpx.post(
        f"{browser.base_url}/api/auth/backchannel-logout",
        data={"logout_token": idp.logout_token()},
        timeout=10,
    )
    assert ended.status_code == 200 and ended.json() == {"ended": 1}
    assert (
        browser.get("/api/notes").status_code == 401
    )  # the cookie is still in the jar


def test_a_forged_logout_notice_ends_nothing(browser, idp):
    sign_in(browser, idp)
    ended = httpx.post(
        f"{browser.base_url}/api/auth/backchannel-logout",
        data={"logout_token": "nope"},
        timeout=10,
    )
    assert ended.status_code == 400
    assert browser.get("/api/notes").status_code == 200
