"""A fake auth service that is a real HTTP server on a local port, deterministic and offline.

The apps' tests of sign-in are usually mocks of an HTTP client. This answers over the wire, as
Zitadel does, so what a kit does with discovery, the authorize redirect, PKCE, the token endpoint,
a refresh and the JWKS is exercised end to end, in the app's own process or another.

    idp = FakeIdp().start()           # idp.issuer is its address
    idp.roles = {}                    # the next sign-in is a person with no role here
    token = idp.gateway_token("user-1")   # what Styx issues the gateway for a person
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

CLIENT_ID = "reference-client"
PROJECT = "proj-reference"
GATEWAY_CLIENT = "gateway-client"
ROLES_CLAIM = f"urn:zitadel:iam:org:project:{PROJECT}:roles"
KID = "fake-key-1"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class FakeIdp:
    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.subject = "user-1"
        self.roles: dict = {"player": {"org-1": "players.auth.test"}}
        self.session_id = "session-1"
        self.deny = False  # the next authorize answers access_denied
        self.codes: dict[str, dict] = {}
        # Whose each unused refresh token is: (subject, session id). Each works once.
        self.refresh_tokens: dict[str, tuple[str, str]] = {}
        self.requests: list[dict] = []  # what each endpoint was asked, for assertions
        self._server: ThreadingHTTPServer | None = None
        self.issuer = ""

    # -- lifecycle ---------------------------------------------------------------------

    def start(self) -> FakeIdp:
        idp = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args) -> None:
                pass

            def _json(self, body: dict, status: int = 200) -> None:
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                parts = urlsplit(self.path)
                query = {k: v[0] for k, v in parse_qs(parts.query).items()}
                if parts.path == "/.well-known/openid-configuration":
                    self._json(idp.discovery())
                elif parts.path == "/oauth/v2/keys":
                    self._json(idp.jwks())
                elif parts.path == "/oauth/v2/authorize":
                    self._redirect(idp.authorize(query))
                else:
                    self._json({"error": "not found"}, 404)

            def do_POST(self) -> None:
                length = int(self.headers.get("content-length") or 0)
                form = {
                    k: v[0]
                    for k, v in parse_qs(self.rfile.read(length).decode()).items()
                }
                if urlsplit(self.path).path == "/oauth/v2/token":
                    status, body = idp.token(form)
                    self._json(body, status)
                else:
                    self._json({"error": "not found"}, 404)

            def _redirect(self, location: str) -> None:
                self.send_response(302)
                self.send_header("location", location)
                self.send_header("content-length", "0")
                self.end_headers()

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.issuer = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()

    # -- the documents and endpoints --------------------------------------------------

    def discovery(self) -> dict:
        return {
            "issuer": self.issuer,
            "authorization_endpoint": f"{self.issuer}/oauth/v2/authorize",
            "token_endpoint": f"{self.issuer}/oauth/v2/token",
            "jwks_uri": f"{self.issuer}/oauth/v2/keys",
            "end_session_endpoint": f"{self.issuer}/oidc/v1/end_session",
        }

    def jwks(self) -> dict:
        numbers = self.key.public_key().public_numbers()
        size = (numbers.n.bit_length() + 7) // 8
        return {
            "keys": [
                {
                    "kty": "RSA",
                    "use": "sig",
                    "alg": "RS256",
                    "kid": KID,
                    "n": _b64(numbers.n.to_bytes(size, "big")),
                    "e": _b64(
                        numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")
                    ),
                }
            ]
        }

    def authorize(self, query: dict) -> str:
        """The browser's trip to the auth service: where it is sent back to, with a code."""
        self.requests.append({"endpoint": "authorize", **query})
        redirect = query["redirect_uri"]
        if self.deny:
            self.deny = False
            return f"{redirect}?{urlencode({'error': 'access_denied', 'state': query['state']})}"
        code = secrets.token_urlsafe(16)
        self.codes[code] = {
            "nonce": query.get("nonce"),
            "challenge": query.get("code_challenge"),
            "redirect": redirect,
        }
        return f"{redirect}?{urlencode({'code': code, 'state': query['state']})}"

    def token(self, form: dict) -> tuple[int, dict]:
        self.requests.append({"endpoint": "token", **form})
        if form.get("grant_type") == "refresh_token":
            whose = self.refresh_tokens.pop(form.get("refresh_token", ""), None)
            if whose is None:
                return 400, {"error": "invalid_grant"}
            return 200, self._tokens(*whose, nonce=None)
        found = self.codes.pop(form.get("code", ""), None)
        if found is None:
            return 400, {"error": "invalid_grant"}
        verifier = form.get("code_verifier", "")
        if found["challenge"] != _b64(hashlib.sha256(verifier.encode()).digest()):
            return 400, {
                "error": "invalid_grant",
                "error_description": "PKCE verifier mismatch",
            }
        if form.get("redirect_uri") != found["redirect"]:
            return 400, {
                "error": "invalid_grant",
                "error_description": "redirect_uri mismatch",
            }
        return 200, self._tokens(self.subject, self.session_id, nonce=found["nonce"])

    # -- tokens ------------------------------------------------------------------------

    def _sign(self, claims: dict) -> str:
        claims = {k: v for k, v in claims.items() if v is not None}
        # A fake identity provider for tests; its tokens carry test claims only.
        # nosemgrep: opengrep-rules.python.jwt.security.audit.jwt-python-exposed-data
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": KID})

    def _tokens(self, subject: str, session_id: str, *, nonce: str | None) -> dict:
        now = int(time.time())
        refresh = f"refresh-{secrets.token_urlsafe(8)}"
        self.refresh_tokens[refresh] = (subject, session_id)
        return {
            "access_token": "opaque-access-token",
            "token_type": "Bearer",
            "refresh_token": refresh,
            "id_token": self._sign(
                {
                    "iss": self.issuer,
                    "aud": [CLIENT_ID, PROJECT],
                    "azp": CLIENT_ID,
                    "sub": subject,
                    "iat": now,
                    "exp": now + 600,
                    "sid": session_id,
                    "nonce": nonce,
                    ROLES_CLAIM: self.roles,
                    "urn:zitadel:iam:user:resourceowner:id": "org-players",
                }
            ),
        }

    def gateway_token(self, subject: str = "user-1", **overrides) -> str:
        """What Styx issues the gateway for a person: an access token for this project."""
        now = int(time.time())
        claims = {
            "iss": self.issuer,
            "aud": [PROJECT],
            "client_id": GATEWAY_CLIENT,
            "sub": subject,
            "iat": now,
            "exp": now + 600,
            "nbf": now,
            ROLES_CLAIM: self.roles,
        }
        claims.update(overrides)
        return self._sign(claims)

    def logout_token(self, **overrides) -> str:
        """A back-channel logout notice, as the auth service posts it to /api/auth/backchannel-logout."""
        now = int(time.time())
        claims = {
            "iss": self.issuer,
            "aud": [CLIENT_ID, PROJECT],
            "azp": CLIENT_ID,
            "iat": now,
            "jti": secrets.token_hex(8),
            "sid": self.session_id,
            "events": {"http://schemas.openid.net/event/backchannel-logout": {}},
        }
        claims.update(overrides)
        return self._sign(claims)
