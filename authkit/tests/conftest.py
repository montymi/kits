"""A local stand-in for the auth service: a signing key and a token endpoint, no network."""

from __future__ import annotations

import threading
import time
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from authkit import AppConfig, Provider

ISSUER = "https://auth.test"
CLIENT_ID = "chess-client"
PROJECT = "proj-chess"
ROLES_CLAIM = f"urn:zitadel:iam:org:project:{PROJECT}:roles"


class StaticKeys:
    def __init__(self, key):
        self.key = key

    def key_for(self, _token):
        return self.key


class FakeIdp:
    """Answers the token endpoint with an ID token built from its current settings."""

    def __init__(self):
        self.signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.keys = StaticKeys(self.signing_key.public_key())
        self.subject = "user-1"
        self.roles = {"player": {"org-1": "players.auth.test"}}
        self.nonce = None  # None: echo the nonce the sign-in sent
        self.extra = {}
        self.status = 200
        self.error = "invalid_grant"  # the OAuth error of an answer other than 200
        self.down = False  # True: no answer at all
        self.single_use = False  # True: a refresh token works once, as Zitadel's do
        self.spent = set()
        self.before_answer = None  # called with the form once an answer is decided
        self._lock = threading.Lock()
        self.give_id_token = True
        self.requests = []
        self.sent_nonce = None

    def token(self, *, with_nonce=True, **overrides):
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": [CLIENT_ID, PROJECT],
            "azp": CLIENT_ID,
            "sub": self.subject,
            "iat": now,
            "exp": now + 600,
            "sid": "session-1",
            ROLES_CLAIM: self.roles,
            "urn:zitadel:iam:user:resourceowner:id": "org-players",
        }
        if with_nonce:
            claims["nonce"] = self.nonce or self.sent_nonce
        claims.update(self.extra)
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, self.signing_key, algorithm="RS256")

    def handler(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.requests.append({"form": form, "headers": dict(request.headers)})
        if self.down:
            raise httpx.ConnectTimeout("down", request=request)
        if self.status != 200:
            return httpx.Response(self.status, json={"error": self.error})
        fresh = "rt-2"
        if self.single_use:
            with self._lock:
                used = form.get("refresh_token")
                if used in self.spent:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                self.spent.add(used)
                fresh = f"rt-{len(self.spent) + 2}"
        body = {"access_token": "at", "token_type": "Bearer", "refresh_token": fresh}
        if self.give_id_token:
            body["id_token"] = self.token(with_nonce=form.get("grant_type") != "refresh_token")
        if self.before_answer:
            self.before_answer(form)
        return httpx.Response(200, json=body)

    @property
    def http(self):
        return httpx.Client(transport=httpx.MockTransport(self.handler))


@pytest.fixture
def idp():
    return FakeIdp()


@pytest.fixture
def cfg():
    return AppConfig(
        app="chess",
        provider=Provider(
            issuer=ISSUER,
            authorization_endpoint=f"{ISSUER}/oauth/v2/authorize",
            token_endpoint=f"{ISSUER}/oauth/v2/token",
            jwks_uri=f"{ISSUER}/oauth/v2/keys",
        ),
        client_id=CLIENT_ID,
        client_secret="shh",
        redirect_uri="https://chess.test/api/auth/callback",
        project_id=PROJECT,
        state_secret=b"s" * 32,
    )
