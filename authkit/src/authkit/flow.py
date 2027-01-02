"""Sign-in, renewal and logout notices: the authorization-code flow with PKCE, on the server.

1. :func:`start_login` builds the redirect to the auth service and a signed login cookie
   (``state``, ``nonce``, PKCE verifier, where to return). The app sets the cookie and
   redirects.
2. :func:`finish_login` runs at the app's callback: it checks ``state`` against the cookie,
   exchanges the code over the back channel, verifies the ID token and its ``nonce``, and
   refuses anyone without a role in this app. The app then starts its own session.
3. :func:`renew` runs when that session is due for renewal (every ~15 minutes): a refresh
   at the auth service, re-checking the role. A removed role ends the session there.
4. :func:`logout_notice` reads a back-channel logout from the auth service; the app ends
   the sessions it names.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import httpx

from authkit import signed, zitadel
from authkit.config import AppConfig
from authkit.errors import NotPermitted, SignInFailed, Unavailable
from authkit.roles import PLAYER, has_role, parse_roles
from authkit.seal import SEAL_CLAIM, parse_seal
from authkit.tokens import KeySource, jwks_keys, verify_id_token, verify_logout_token

logger = logging.getLogger("authkit")

LOGIN_TTL_S = 10 * 60
RENEW_AFTER_S = 15 * 60
_NOT_ABOUT_THE_PERSON = {"server_error", "temporarily_unavailable", "invalid_client"}
_LOGIN_PURPOSE = "authkit-login"
_TOKEN_TIMEOUT_S = 10.0


@dataclass(frozen=True)
class LoginStart:
    """Where to send the browser, and the login cookie value to set (HttpOnly, ~10 min)."""

    url: str
    cookie: str = field(repr=False)


@dataclass(frozen=True)
class Identity:
    """Who signed in, as far as this app may know: an opaque subject and its roles here.

    ``refresh_token`` is a credential: keep it server-side with the app's session, never
    in a cookie or a response.
    """

    subject: str
    roles: frozenset[str]
    session_id: str | None
    refresh_token: str | None = field(repr=False)
    #: The player's Google ``sub``, only when ``AppConfig.google_sub`` asked for it: the key
    #: an app's accounts had before Charon. Read from the already verified ID token.
    google_sub: str | None = None
    #: The seal the member drew on Styx, ``{"form", "colour", "mark"}``: what designkit's
    #: ``ProfileSeal`` takes. ``None`` when they have none, or it is not one Styx offers.
    seal: dict[str, str] | None = None

    def has_role(self, role: str) -> bool:
        return has_role(self.roles, role)


@dataclass(frozen=True)
class SignedIn:
    identity: Identity
    return_to: str


@dataclass(frozen=True)
class LogoutNotice:
    """Sessions to end: every session of ``subject``, or the one tied to ``session_id``."""

    subject: str | None
    session_id: str | None
    token_id: str


def safe_return_to(value: str | None) -> str:
    """Only a path on this site; anything else (``//host``, ``/\\host``, a URL) is ``/``."""
    if not value or not value.startswith("/") or value.startswith(("//", "/\\")):
        return "/"
    parts = urlsplit(value)
    if parts.scheme or parts.netloc or any(ch in value for ch in "\r\n\t\\"):
        return "/"
    return value


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def start_login(cfg: AppConfig, return_to: str | None = None) -> LoginStart:
    """Begin a sign-in: the auth service URL to redirect to, and the login cookie."""
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    query = urlencode(
        {
            "client_id": cfg.client_id,
            "redirect_uri": cfg.redirect_uri,
            "response_type": "code",
            "scope": " ".join(cfg.scopes),
            "state": state,
            "nonce": nonce,
            "code_challenge": _challenge(verifier),
            "code_challenge_method": "S256",
            # Let a person with several Google accounts choose, so a refusal is not a loop.
            # VERIFY against a live instance: Zitadel passes this on to Google.
            "prompt": "select_account",
        }
    )
    cookie = signed.sign(
        cfg.state_secret,
        f"{_LOGIN_PURPOSE}:{cfg.app}",
        {
            "state": state,
            "nonce": nonce,
            "verifier": verifier,
            "return_to": safe_return_to(return_to),
        },
        LOGIN_TTL_S,
    )
    return LoginStart(url=f"{cfg.provider.authorization_endpoint}?{query}", cookie=cookie)


def _refuses(response: httpx.Response) -> bool:
    """Whether a failed answer is about this person's grant: an OAuth error that is neither the
    service's own failure nor about this app's registration. A proxy's error page is neither."""
    if not 400 <= response.status_code < 500:
        return False
    try:
        body = response.json()
    except ValueError:
        return False
    error = body.get("error") if isinstance(body, dict) else None
    return isinstance(error, str) and error not in _NOT_ABOUT_THE_PERSON


def _token_request(cfg: AppConfig, form: dict[str, str], http: httpx.Client | None) -> dict:
    auth = None
    if cfg.token_auth == "basic":  # noqa: S105 -- a method name, not a secret
        auth = (cfg.client_id, cfg.client_secret)
    elif cfg.token_auth == "none":  # noqa: S105 -- a public client: its id, no secret
        form = {**form, "client_id": cfg.client_id}
    else:
        form = {**form, "client_id": cfg.client_id, "client_secret": cfg.client_secret}
    client = http or httpx.Client(timeout=_TOKEN_TIMEOUT_S)
    try:
        response = client.post(
            cfg.provider.token_endpoint,
            data=form,
            auth=auth,
            headers={"Accept": "application/json"},
        )
    except httpx.HTTPError as exc:
        # Logs the transport error, which names the endpoint; the form and its secret are not in it.
        # nosemgrep: opengrep-rules.python.lang.security.audit.logging.python-logger-credential-disclosure  # noqa: E501
        logger.warning("authkit_token_endpoint_unreachable app=%s error=%s", cfg.app, exc)
        raise Unavailable("token endpoint unreachable") from exc
    if response.status_code != 200:
        # Logs what the provider answered, cut to 300 characters: expected to be an OAuth error,
        # which holds no token or secret, though nothing here checks that.
        # nosemgrep: opengrep-rules.python.lang.security.audit.logging.python-logger-credential-disclosure  # noqa: E501
        logger.warning(
            "authkit_token_endpoint_refused app=%s status=%s body=%s",
            cfg.app,
            response.status_code,
            response.text[:300],
        )
        if _refuses(response):
            raise SignInFailed("token endpoint refused")
        raise Unavailable("token endpoint failed")
    try:
        body = response.json()
    except ValueError as exc:
        raise Unavailable("token endpoint answered without JSON") from exc
    if not isinstance(body, dict) or not isinstance(body.get("id_token"), str):
        raise SignInFailed("no ID token")
    return body


def _identity(cfg: AppConfig, claims: dict, body: dict, fallback_refresh: str | None) -> Identity:
    # A person from any other organization (the owner's admin account, say) is never a
    # player here, whatever roles a token might carry.
    if cfg.org_id and claims.get(zitadel.ORG_CLAIM) != cfg.org_id:
        logger.warning("authkit_wrong_org app=%s", cfg.app)
        raise NotPermitted("user from another organization")
    roles = parse_roles(claims.get(cfg.roles_claim))
    if not has_role(roles, PLAYER):
        logger.info("authkit_no_role app=%s", cfg.app)
        raise NotPermitted()
    refresh = body.get("refresh_token")
    return Identity(
        subject=claims["sub"],
        roles=roles,
        session_id=claims.get("sid") if isinstance(claims.get("sid"), str) else None,
        refresh_token=refresh if isinstance(refresh, str) and refresh else fallback_refresh,
        google_sub=zitadel.metadata_value(claims, zitadel.GOOGLE_SUB_KEY)
        if cfg.google_sub
        else None,
        seal=parse_seal(claims.get(SEAL_CLAIM)),
    )


def finish_login(
    cfg: AppConfig,
    *,
    cookie: str | None,
    code: str | None,
    state: str | None,
    error: str | None = None,
    http: httpx.Client | None = None,
    keys: KeySource | None = None,
) -> SignedIn:
    """Finish a sign-in this browser started.

    Raises:
        NotPermitted: The person has no role in this app.
        SignInFailed: Anything else: a cookie that is missing, altered or expired, a
            mismatched ``state``, a refused exchange, an ID token that fails a check.
    """
    login = signed.unsign(cfg.state_secret, f"{_LOGIN_PURPOSE}:{cfg.app}", cookie)
    if login is None:
        logger.warning("authkit_no_matching_login app=%s", cfg.app)
        raise SignInFailed("no matching sign-in", kind="expired")
    if error or not code or not state:
        logger.info("authkit_declined_at_provider app=%s error=%s", cfg.app, error)
        raise SignInFailed("declined at the provider")
    if not secrets.compare_digest(state, str(login.get("state", ""))):
        logger.warning("authkit_state_mismatch app=%s", cfg.app)
        raise SignInFailed("state mismatch")

    body = _token_request(
        cfg,
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": str(login["verifier"]),
            "redirect_uri": cfg.redirect_uri,
        },
        http,
    )
    claims = verify_id_token(
        cfg, body["id_token"], keys or jwks_keys(cfg.provider.jwks_uri), nonce=str(login["nonce"])
    )
    identity = _identity(cfg, claims, body, None)
    logger.info("authkit_signed_in app=%s", cfg.app)
    return SignedIn(identity=identity, return_to=safe_return_to(login.get("return_to")))


def renew(
    cfg: AppConfig,
    identity: Identity,
    *,
    http: httpx.Client | None = None,
    keys: KeySource | None = None,
) -> Identity:
    """Renew a session at the auth service, re-reading its roles.

    Raises:
        NotPermitted: The role was removed (``kind == "removed"``); end the session and
            say so once.
        Unavailable: No answer (also a SignInFailed). The session may be kept, but nothing that
            needs a fresh answer may go ahead.
        SignInFailed: The refresh was refused or did not check out; end the session.
    """
    if not identity.refresh_token:
        raise SignInFailed("no refresh token")
    body = _token_request(
        cfg, {"grant_type": "refresh_token", "refresh_token": identity.refresh_token}, http
    )
    # Confirmed live (v4.20.3, 2026-11-13): a refresh returns a fresh ID token and a new
    # refresh token. Without an ID token the roles cannot be re-read, so renewal fails closed.
    claims = verify_id_token(
        cfg,
        body["id_token"],
        keys or jwks_keys(cfg.provider.jwks_uri),
        nonce=None,
        subject=identity.subject,
    )
    try:
        return _identity(cfg, claims, body, identity.refresh_token)
    except NotPermitted as exc:
        raise NotPermitted("role removed", kind="removed") from exc


def confirm_access(
    cfg: AppConfig,
    subject: str,
    refresh_token: str,
    *,
    http: httpx.Client | None = None,
    keys: KeySource | None = None,
) -> Identity:
    """Check that ``subject`` may still use this app, for an MCP connector's token refresh.

    Call it every time the app refreshes a connector's tokens, with the Charon refresh token
    stored for that person. It renews at the auth service and re-reads the roles.

    The auth service rotates refresh tokens: store the returned ``refresh_token`` in place of
    the old one, and make renewals for one person one at a time (a lock or a
    compare-and-swap on that row), or the second of two concurrent renewals fails.

    Raises:
        NotPermitted: The role was removed; revoke the connector's tokens.
        Unavailable: No answer (also a SignInFailed). Refuse this refresh and keep the tokens.
        SignInFailed: The renewal was refused; revoke the connector's tokens.
    """
    return renew(cfg, Identity(subject, frozenset(), None, refresh_token), http=http, keys=keys)


def logout_notice(
    cfg: AppConfig, logout_token: str, *, keys: KeySource | None = None
) -> LogoutNotice:
    """Read a back-channel logout request's ``logout_token``.

    The app should end the named sessions, answer 200, and may remember ``token_id`` for a
    few minutes to ignore a replay.

    Raises:
        SignInFailed: The token does not check out; answer 400 and end nothing.
    """
    claims = verify_logout_token(cfg, logout_token, keys or jwks_keys(cfg.provider.jwks_uri))
    return LogoutNotice(
        subject=claims.get("sub") or None,
        session_id=claims.get("sid") or None,
        token_id=str(claims["jti"]),
    )
