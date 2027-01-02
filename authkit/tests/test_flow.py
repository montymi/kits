"""Sign-in, renewal and logout notices, end to end against the fake auth service."""

from __future__ import annotations

import base64
import hashlib
import time
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from conftest import CLIENT_ID, ISSUER, PROJECT

from authkit import (
    ADMIN,
    PLAYER,
    Identity,
    NotPermitted,
    SignInFailed,
    Unavailable,
    finish_login,
    logout_notice,
    renew,
    safe_return_to,
    start_login,
)
from authkit.tokens import LOGOUT_EVENT


def _begin(cfg, idp, return_to=None):
    started = start_login(cfg, return_to)
    query = {k: v[0] for k, v in parse_qs(urlsplit(started.url).query).items()}
    idp.sent_nonce = query["nonce"]
    return started, query


def _finish(cfg, idp, started, query, **overrides):
    params = {"cookie": started.cookie, "code": "good-code", "state": query["state"]}
    params.update(overrides)
    return finish_login(cfg, **params, http=idp.http, keys=idp.keys)


class TestStart:
    def test_sends_the_browser_to_the_auth_service_with_pkce(self, cfg, idp):
        started, query = _begin(cfg, idp)

        assert started.url.startswith(f"{ISSUER}/oauth/v2/authorize?")
        assert query["response_type"] == "code"
        assert query["client_id"] == CLIENT_ID
        assert query["redirect_uri"] == cfg.redirect_uri
        assert query["code_challenge_method"] == "S256"
        assert query["prompt"] == "select_account"
        assert len(query["state"]) >= 32 and len(query["nonce"]) >= 32

    def test_asks_for_the_subject_and_roles_never_an_email(self, cfg, idp):
        _, query = _begin(cfg, idp)

        scopes = query["scope"].split()
        assert "openid" in scopes
        assert f"urn:zitadel:iam:org:project:id:{PROJECT}:aud" in scopes
        assert "email" not in scopes and "profile" not in scopes

    def test_names_the_organization_people_sign_in_through(self, cfg, idp):
        from dataclasses import replace

        _, query = _begin(replace(cfg, org_id="org-players"), idp)

        assert "urn:zitadel:iam:org:id:org-players" in query["scope"].split()

    def test_every_sign_in_is_different(self, cfg, idp):
        one, _ = _begin(cfg, idp)
        two, _ = _begin(cfg, idp)

        assert one.url != two.url and one.cookie != two.cookie


class TestFinish:
    def test_a_player_signs_in_and_returns_where_they_were(self, cfg, idp):
        started, query = _begin(cfg, idp, "/today?x=1")

        done = _finish(cfg, idp, started, query)

        assert done.identity.subject == "user-1"
        assert done.identity.roles == {PLAYER}
        assert done.identity.session_id == "session-1"
        assert done.identity.refresh_token == "rt-2"
        assert done.return_to == "/today?x=1"

    def test_the_verifier_sent_matches_the_challenge(self, cfg, idp):
        started, query = _begin(cfg, idp)

        _finish(cfg, idp, started, query)

        sent = idp.requests[-1]
        verifier = sent["form"]["code_verifier"]
        digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        assert digest.rstrip(b"=").decode() == query["code_challenge"]
        assert sent["form"]["redirect_uri"] == cfg.redirect_uri
        assert sent["headers"]["authorization"].startswith("Basic ")
        assert "client_secret" not in sent["form"]

    def test_post_client_auth_sends_the_secret_in_the_form(self, cfg, idp):
        from dataclasses import replace

        cfg = replace(cfg, token_auth="post")
        started, query = _begin(cfg, idp)

        _finish(cfg, idp, started, query)

        assert idp.requests[-1]["form"]["client_secret"] == "shh"

    def test_a_public_client_sends_its_id_and_no_secret(self, cfg, idp):
        from dataclasses import replace

        cfg = replace(cfg, token_auth="none", client_secret="")
        started, query = _begin(cfg, idp)

        signed_in = _finish(cfg, idp, started, query)

        sent = idp.requests[-1]
        assert sent["form"]["client_id"] == CLIENT_ID
        assert "client_secret" not in sent["form"]
        assert "authorization" not in sent["headers"]
        assert sent["form"]["code_verifier"]  # PKCE binds the code to this sign-in
        assert signed_in.identity.has_role(PLAYER)

    def test_a_public_client_renews_the_same_way(self, cfg, idp):
        from dataclasses import replace

        cfg = replace(cfg, token_auth="none", client_secret="")
        identity = Identity("user-1", frozenset({PLAYER}), "session-1", "rt-1")

        renewed = renew(cfg, identity, http=idp.http, keys=idp.keys)

        sent = idp.requests[-1]
        assert sent["form"] == {
            "grant_type": "refresh_token",
            "refresh_token": "rt-1",
            "client_id": CLIENT_ID,
        }
        assert "authorization" not in sent["headers"]
        assert renewed.refresh_token == "rt-2"

    def test_someone_with_no_role_here_is_not_permitted(self, cfg, idp):
        idp.roles = {}
        started, query = _begin(cfg, idp)

        with pytest.raises(NotPermitted) as refused:
            _finish(cfg, idp, started, query)
        assert refused.value.kind == "no_role"

    def test_a_role_in_another_apps_project_does_not_count(self, cfg, idp):
        idp.roles = {}
        idp.extra = {"urn:zitadel:iam:org:project:proj-cfm:roles": {"admin": {"o": "d"}}}
        started, query = _begin(cfg, idp)

        with pytest.raises(NotPermitted):
            _finish(cfg, idp, started, query)

    def test_an_unknown_role_name_does_not_count(self, cfg, idp):
        idp.roles = {"superuser": {"o": "d"}}
        started, query = _begin(cfg, idp)

        with pytest.raises(NotPermitted):
            _finish(cfg, idp, started, query)

    def test_admin_is_also_a_player(self, cfg, idp):
        idp.roles = {"admin": {"o": "d"}}
        started, query = _begin(cfg, idp)

        identity = _finish(cfg, idp, started, query).identity

        assert identity.has_role(ADMIN) and identity.has_role(PLAYER)

    def test_a_wrong_state_fails_before_any_exchange(self, cfg, idp):
        started, query = _begin(cfg, idp)

        with pytest.raises(SignInFailed):
            _finish(cfg, idp, started, query, state="not-the-state")
        assert idp.requests == []

    @pytest.mark.parametrize("cookie", [None, "", "garbage", "a.b"])
    def test_a_browser_that_never_started_cannot_finish(self, cfg, idp, cookie):
        started, query = _begin(cfg, idp)

        with pytest.raises(SignInFailed):
            _finish(cfg, idp, started, query, cookie=cookie)
        assert idp.requests == []

    def test_an_altered_cookie_fails(self, cfg, idp):
        started, query = _begin(cfg, idp)
        body, mac = started.cookie.split(".")

        with pytest.raises(SignInFailed):
            _finish(cfg, idp, started, query, cookie=f"{body}x.{mac}")

    def test_another_apps_login_cookie_fails(self, cfg, idp):
        from dataclasses import replace

        other = replace(cfg, app="cfm")
        started, query = _begin(other, idp)

        with pytest.raises(SignInFailed):
            _finish(cfg, idp, started, query)

    def test_an_expired_login_fails(self, cfg, idp, monkeypatch):
        started, query = _begin(cfg, idp)
        later = time.time() + 11 * 60
        monkeypatch.setattr(time, "time", lambda: later)

        with pytest.raises(SignInFailed) as failed:
            _finish(cfg, idp, started, query)
        assert failed.value.kind == "expired"

    def test_declining_at_the_auth_service_fails(self, cfg, idp):
        started, query = _begin(cfg, idp)

        with pytest.raises(SignInFailed):
            _finish(cfg, idp, started, query, code=None, error="access_denied")

    def test_a_refused_exchange_fails(self, cfg, idp):
        idp.status = 400
        started, query = _begin(cfg, idp)

        with pytest.raises(SignInFailed) as failed:
            _finish(cfg, idp, started, query)
        assert failed.value.kind == "failed"

    def test_an_answer_without_an_id_token_fails(self, cfg, idp):
        idp.give_id_token = False
        started, query = _begin(cfg, idp)

        with pytest.raises(SignInFailed):
            _finish(cfg, idp, started, query)

    def test_a_token_from_another_sign_in_fails(self, cfg, idp):
        started, query = _begin(cfg, idp)
        idp.nonce = "another-sign-ins-nonce"

        with pytest.raises(SignInFailed):
            _finish(cfg, idp, started, query)

    @pytest.mark.parametrize(
        "claims",
        [
            {"iss": "https://evil.test"},
            {"aud": "another-client"},
            {"aud": ["another-client", PROJECT], "azp": "another-client"},
            {"aud": [CLIENT_ID, PROJECT], "azp": "another-client"},
            {"exp": int(time.time()) - 3600},
            {"sub": ""},
        ],
        ids=["issuer", "audience", "audience-list", "azp", "expired", "no-subject"],
    )
    def test_a_token_failing_any_check_fails(self, cfg, idp, claims):
        idp.extra = claims
        started, query = _begin(cfg, idp)

        with pytest.raises(SignInFailed):
            _finish(cfg, idp, started, query)

    def test_a_token_signed_with_another_key_fails(self, cfg, idp):
        from cryptography.hazmat.primitives.asymmetric import rsa

        idp.signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        started, query = _begin(cfg, idp)

        with pytest.raises(SignInFailed):
            _finish(cfg, idp, started, query)

    def test_a_symmetric_token_is_refused(self, cfg, idp):
        started, query = _begin(cfg, idp)
        forged = jwt.encode(
            {"iss": ISSUER, "aud": CLIENT_ID, "sub": "x", "nonce": idp.sent_nonce},
            "shh",
            algorithm="HS256",
        )

        from authkit.tokens import verify_id_token

        with pytest.raises(SignInFailed):
            verify_id_token(cfg, forged, idp.keys, nonce=idp.sent_nonce)


class TestOrganization:
    def test_a_player_from_the_named_org_signs_in(self, cfg, idp):
        from dataclasses import replace

        cfg = replace(cfg, org_id="org-players")
        started, query = _begin(cfg, idp)

        assert _finish(cfg, idp, started, query).identity.roles == {PLAYER}

    @pytest.mark.parametrize("org", ["org-admin", None])
    def test_someone_from_another_org_is_not_permitted(self, cfg, idp, org):
        from dataclasses import replace

        cfg = replace(cfg, org_id="org-players")
        idp.roles = {"admin": {"o": "d"}}
        idp.extra = {"urn:zitadel:iam:user:resourceowner:id": org}
        started, query = _begin(cfg, idp)

        with pytest.raises(NotPermitted):
            _finish(cfg, idp, started, query)


class TestConfirmAccess:
    def test_a_connector_refresh_rereads_the_role_and_rotates_the_token(self, cfg, idp):
        from authkit import confirm_access

        identity = confirm_access(cfg, "user-1", "rt-1", http=idp.http, keys=idp.keys)

        assert identity.roles == {PLAYER}
        assert identity.refresh_token == "rt-2"
        assert idp.requests[-1]["form"]["refresh_token"] == "rt-1"

    def test_a_removed_role_revokes_the_connector(self, cfg, idp):
        from authkit import confirm_access

        idp.roles = {}

        with pytest.raises(NotPermitted) as removed:
            confirm_access(cfg, "user-1", "rt-1", http=idp.http, keys=idp.keys)
        assert removed.value.kind == "removed"

    def test_someone_else_s_token_does_not_confirm_this_person(self, cfg, idp):
        from authkit import confirm_access

        idp.subject = "someone-else"

        with pytest.raises(SignInFailed):
            confirm_access(cfg, "user-1", "rt-1", http=idp.http, keys=idp.keys)


class TestRenew:
    def _signed_in(self, cfg, idp):
        started, query = _begin(cfg, idp)
        return _finish(cfg, idp, started, query).identity

    def test_renewal_rereads_the_roles(self, cfg, idp):
        identity = self._signed_in(cfg, idp)
        idp.roles = {"admin": {"o": "d"}}

        renewed = renew(cfg, identity, http=idp.http, keys=idp.keys)

        assert renewed.roles == {ADMIN}
        assert idp.requests[-1]["form"] == {"grant_type": "refresh_token", "refresh_token": "rt-2"}

    def test_a_removed_role_ends_the_session(self, cfg, idp):
        identity = self._signed_in(cfg, idp)
        idp.roles = {}

        with pytest.raises(NotPermitted) as removed:
            renew(cfg, identity, http=idp.http, keys=idp.keys)
        assert removed.value.kind == "removed"

    def test_a_refused_refresh_ends_the_session(self, cfg, idp):
        identity = self._signed_in(cfg, idp)
        idp.status = 400

        with pytest.raises(SignInFailed):
            renew(cfg, identity, http=idp.http, keys=idp.keys)

    @pytest.mark.parametrize(
        ("status", "error"),
        [
            (None, None),
            (503, "unavailable"),
            (500, "invalid_grant"),
            (400, "server_error"),
            (400, "temporarily_unavailable"),
            (401, "invalid_client"),
            (404, None),
        ],
    )
    def test_no_answer_about_the_person_is_not_a_refusal(self, cfg, idp, status, error):
        identity = self._signed_in(cfg, idp)
        idp.down, idp.status, idp.error = status is None, status, error

        with pytest.raises(Unavailable):
            renew(cfg, identity, http=idp.http, keys=idp.keys)

    @pytest.mark.parametrize("status", [400, 403])
    def test_a_refusal_is_not_an_outage(self, cfg, idp, status):
        identity = self._signed_in(cfg, idp)
        idp.status = status

        with pytest.raises(SignInFailed) as refused:
            renew(cfg, identity, http=idp.http, keys=idp.keys)
        assert not isinstance(refused.value, Unavailable)

    def test_unreachable_signing_keys_are_an_outage(self, cfg, idp):
        identity = self._signed_in(cfg, idp)

        class Down:
            def key_for(self, _token):
                raise jwt.PyJWKClientConnectionError("down")

        with pytest.raises(Unavailable):
            renew(cfg, identity, http=idp.http, keys=Down())

    def test_a_refresh_without_an_id_token_fails_closed(self, cfg, idp):
        identity = self._signed_in(cfg, idp)
        idp.give_id_token = False

        with pytest.raises(SignInFailed):
            renew(cfg, identity, http=idp.http, keys=idp.keys)

    def test_a_renewal_for_another_subject_fails(self, cfg, idp):
        identity = self._signed_in(cfg, idp)
        idp.subject = "someone-else"

        with pytest.raises(SignInFailed):
            renew(cfg, identity, http=idp.http, keys=idp.keys)

    def test_no_refresh_token_means_no_renewal(self, cfg, idp):
        identity = Identity("user-1", frozenset({PLAYER}), None, None)

        with pytest.raises(SignInFailed):
            renew(cfg, identity, http=idp.http, keys=idp.keys)
        assert idp.requests == []


class TestLogoutNotice:
    def _logout(self, idp, **overrides):
        claims = {
            "iss": ISSUER,
            "aud": CLIENT_ID,
            "iat": int(time.time()),
            "jti": "logout-1",
            "sub": "user-1",
            "sid": "session-1",
            "events": {LOGOUT_EVENT: {}},
            **overrides,
        }
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, idp.signing_key, algorithm="RS256")

    def test_names_the_sessions_to_end(self, cfg, idp):
        notice = logout_notice(cfg, self._logout(idp), keys=idp.keys)

        assert (notice.subject, notice.session_id, notice.token_id) == (
            "user-1",
            "session-1",
            "logout-1",
        )

    def test_a_session_alone_is_enough(self, cfg, idp):
        notice = logout_notice(cfg, self._logout(idp, sub=None), keys=idp.keys)

        assert notice.subject is None and notice.session_id == "session-1"

    @pytest.mark.parametrize(
        "claims",
        [
            {"events": None},
            {"events": {"something-else": {}}},
            {"nonce": "n"},
            {"sub": None, "sid": None},
            {"aud": "another-client"},
            {"iss": "https://evil.test"},
            {"jti": None},
            {"iat": int(time.time()) - 3600},
        ],
        ids=["no-events", "other-event", "nonce", "nobody", "audience", "issuer", "no-jti", "old"],
    )
    def test_anything_else_is_refused(self, cfg, idp, claims):
        with pytest.raises(SignInFailed):
            logout_notice(cfg, self._logout(idp, **claims), keys=idp.keys)

    def test_an_id_token_is_not_a_logout_token(self, cfg, idp):
        with pytest.raises(SignInFailed):
            logout_notice(cfg, idp.token(), keys=idp.keys)


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (None, "/"),
        ("", "/"),
        ("/today", "/today"),
        ("/a?b=c#d", "/a?b=c#d"),
        ("//evil.test", "/"),
        ("/\\evil.test", "/"),
        ("https://evil.test/", "/"),
        ("today", "/"),
        ("/a\r\nSet-Cookie: x", "/"),
    ],
)
def test_only_a_path_on_this_site_is_a_place_to_return_to(given, expected):
    assert safe_return_to(given) == expected
