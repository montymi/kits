"""A gateway's access token: accepted for this app alone, from a trusted client, briefly.

Invariants from charon docs/contracts/gateway-tokens.md: I1 (a token another app would also
accept is refused here) and I2 (a token living longer than 15 minutes is refused).
"""

from __future__ import annotations

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from authkit import ConfigError, SignInFailed, verify_access_token
from authkit.fastapi import require_bearer, unguarded_routes
from tests.conftest import CLIENT_ID, ISSUER, PROJECT, ROLES_CLAIM

GATEWAY = "gateway-client"
OTHER_APP = "proj-manager"


def access_token(idp, **overrides) -> str:
    """What Styx issues the gateway by token exchange with audience=<this project>."""
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": [PROJECT],
        "client_id": GATEWAY,
        "sub": "user-1",
        "iat": now,
        "exp": now + 600,
        "nbf": now,
        ROLES_CLAIM: {"player": {"org-1": "players.auth.test"}},
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, idp.signing_key, algorithm="RS256")


def verify(cfg, idp, token, clients=(GATEWAY,)):
    return verify_access_token(cfg, token, idp.keys, clients=clients)


class TestVerify:
    def test_a_token_for_this_app_alone_is_accepted(self, cfg, idp):
        bearer = verify(cfg, idp, access_token(idp))
        assert (bearer.subject, bearer.client) == ("user-1", GATEWAY)
        assert bearer.has_role("player")

    def test_the_bearer_names_its_verified_issuer(self, cfg, idp):
        bearer = verify(cfg, idp, access_token(idp))
        assert bearer.issuer == cfg.provider.issuer and bearer.issuer

    def test_a_single_string_audience_is_the_same(self, cfg, idp):
        assert verify(cfg, idp, access_token(idp, aud=PROJECT)).subject == "user-1"

    @pytest.mark.parametrize(
        "aud",
        [[PROJECT, OTHER_APP], [OTHER_APP], [CLIENT_ID, PROJECT]],
        ids=["also-another-app", "another-app", "id-token-shaped"],
    )
    def test_i1_any_audience_but_exactly_this_app_is_refused(self, cfg, idp, aud):
        with pytest.raises(SignInFailed):
            verify(cfg, idp, access_token(idp, aud=aud))

    def test_an_id_token_is_not_an_access_token(self, cfg, idp):
        with pytest.raises(SignInFailed):
            verify(cfg, idp, idp.token(with_nonce=False))

    def test_i2_a_token_living_longer_than_15_minutes_is_refused(self, cfg, idp):
        now = int(time.time())
        with pytest.raises(SignInFailed):
            verify(cfg, idp, access_token(idp, iat=now, exp=now + 12 * 3600))

    def test_an_expired_token_is_refused(self, cfg, idp):
        now = int(time.time())
        with pytest.raises(SignInFailed):
            verify(cfg, idp, access_token(idp, iat=now - 1200, nbf=now - 1200, exp=now - 600))

    @pytest.mark.parametrize("client", ["someone-else", None], ids=["untrusted", "absent"])
    def test_only_a_trusted_client_may_present_a_token(self, cfg, idp, client):
        with pytest.raises(SignInFailed):
            verify(cfg, idp, access_token(idp, client_id=client))

    def test_another_networks_token_is_refused(self, cfg, idp):
        with pytest.raises(SignInFailed):
            verify(cfg, idp, access_token(idp, iss="https://another-network.test"))

    def test_a_token_signed_by_another_key_is_refused(self, cfg, idp):
        stranger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        forged = jwt.encode(
            jwt.decode(access_token(idp), options={"verify_signature": False}),
            stranger,
            algorithm="RS256",
        )
        with pytest.raises(SignInFailed):
            verify(cfg, idp, forged)

    def test_a_symmetric_or_unsigned_token_is_refused(self, cfg, idp):
        claims = jwt.decode(access_token(idp), options={"verify_signature": False})
        for token in (
            jwt.encode(claims, "x" * 32, algorithm="HS256"),
            jwt.encode(claims, None, algorithm="none"),
        ):
            with pytest.raises(SignInFailed):
                verify(cfg, idp, token)

    def test_no_subject_is_refused(self, cfg, idp):
        with pytest.raises(SignInFailed):
            verify(cfg, idp, access_token(idp, sub=""))

    def test_only_this_projects_roles_count(self, cfg, idp):
        other = f"urn:zitadel:iam:org:project:{OTHER_APP}:roles"
        token = access_token(idp, **{ROLES_CLAIM: None, other: {"admin": {}}})
        assert verify(cfg, idp, token).roles == frozenset()

    def test_trusting_no_client_is_a_configuration_error(self, cfg, idp):
        with pytest.raises(ConfigError):
            verify(cfg, idp, access_token(idp), clients=[])


class TestRequireBearer:
    @pytest.fixture
    def client(self, cfg, idp):
        app = FastAPI()
        guard = require_bearer("player", cfg, clients=[GATEWAY], keys=idp.keys)

        @app.post("/run")
        def run(bearer=Depends(guard)):  # noqa: B008
            return {"subject": bearer.subject, "client": bearer.client}

        self.app = app
        return TestClient(app)

    def test_a_good_token_reaches_the_route(self, client, idp):
        r = client.post("/run", headers={"Authorization": f"Bearer {access_token(idp)}"})
        assert r.status_code == 200 and r.json() == {"subject": "user-1", "client": GATEWAY}

    @pytest.mark.parametrize("header", [None, "Basic abc", "Bearer ", "Bearer not-a-jwt"])
    def test_no_or_a_bad_token_is_401_with_a_challenge(self, client, header):
        r = client.post("/run", headers={"Authorization": header} if header else {})
        assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"

    def test_a_token_without_the_role_is_403(self, client, idp):
        token = access_token(idp, **{ROLES_CLAIM: None})
        assert client.post("/run", headers={"Authorization": f"Bearer {token}"}).status_code == 403

    def test_it_counts_as_a_guard(self, client):
        assert (
            unguarded_routes(
                self.app, public=["/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"]
            )
            == []
        )

    def test_an_apps_own_combined_guard_can_be_marked(self, cfg, idp):
        from authkit.fastapi import mark

        app = FastAPI()
        guard = require_bearer("player", cfg, clients=[GATEWAY], keys=idp.keys)

        def session_or_token(request: Request):
            return guard(request)

        @app.post("/run")
        def run(caller=Depends(mark(session_or_token, "player"))):  # noqa: B008
            return {}

        docs = ["/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"]
        assert unguarded_routes(app, public=docs) == []
        with pytest.raises(ValueError):
            mark(session_or_token, "owner")

    def test_trusting_no_client_fails_at_import(self, cfg):
        with pytest.raises(ValueError):
            require_bearer("player", cfg, clients=[])


@pytest.mark.parametrize("clients", [GATEWAY, ("*",), ("bad id",), ("", GATEWAY), (CLIENT_ID,)])
def test_malformed_or_browser_gateway_clients_are_not_registrations(cfg, idp, clients):
    with pytest.raises(ConfigError):
        verify(cfg, idp, access_token(idp), clients=clients)
    with pytest.raises(ValueError):
        require_bearer("player", cfg, clients=clients)


def test_an_explicit_owner_cannot_contradict_the_selected_organization(cfg, idp):
    from dataclasses import replace

    cfg = replace(cfg, org_id="players")
    org = "urn:zitadel:iam:user:resourceowner:id"
    assert verify(cfg, idp, access_token(idp, **{org: "players"})).has_role("player")
    # Legacy exchanged tokens carry only the app-specific role grant.
    assert verify(cfg, idp, access_token(idp)).has_role("player")
    with pytest.raises(SignInFailed):
        verify(cfg, idp, access_token(idp, **{org: "other"}))
