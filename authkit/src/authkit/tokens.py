"""Verifying what the auth service signs: ID tokens and back-channel logout tokens."""

from __future__ import annotations

import logging
import secrets
import time
from functools import lru_cache
from typing import Any, Protocol

import jwt

from authkit.config import AppConfig
from authkit.errors import SignInFailed, Unavailable

logger = logging.getLogger("authkit")

LOGOUT_EVENT = "http://schemas.openid.net/event/backchannel-logout"
LOGOUT_MAX_AGE_S = 5 * 60


class KeySource(Protocol):
    """Finds the public key a token was signed with."""

    def key_for(self, token: str) -> Any: ...


class JwksKeys:
    """Keys from the auth service's published JWKS, cached and refreshed on an unknown kid."""

    def __init__(self, jwks_uri: str) -> None:
        self._client = jwt.PyJWKClient(jwks_uri, cache_keys=True, lifespan=3600)

    def key_for(self, token: str) -> Any:
        return self._client.get_signing_key_from_jwt(token).key


@lru_cache(maxsize=8)
def jwks_keys(jwks_uri: str) -> JwksKeys:
    return JwksKeys(jwks_uri)


def _decode(cfg: AppConfig, token: str, keys: KeySource, require: list[str]) -> dict[str, Any]:
    if not isinstance(token, str) or not token.strip():
        raise SignInFailed("empty token")
    try:
        claims = jwt.decode(
            token,
            keys.key_for(token),
            algorithms=list(cfg.algorithms),
            audience=cfg.client_id,
            issuer=cfg.provider.issuer,
            leeway=cfg.leeway_s,
            options={"require": require},
        )
    except jwt.PyJWKClientConnectionError as exc:
        logger.warning("authkit_keys_unreachable app=%s", cfg.app)
        raise Unavailable("signing keys unreachable") from exc
    except Exception as exc:
        # Logs why the token was rejected, never the token.
        # nosemgrep: opengrep-rules.python.lang.security.audit.logging.python-logger-credential-disclosure  # noqa: E501
        logger.warning("authkit_token_rejected app=%s error=%s", cfg.app, exc)
        raise SignInFailed("token rejected") from exc
    # With several audiences (the app and its project), the token must still have been
    # issued to this client (OIDC Core 3.1.3.7).
    aud = claims.get("aud")
    if isinstance(aud, list) and len(aud) > 1 and claims.get("azp") != cfg.client_id:
        # Logs a fixed message, no token.
        # nosemgrep: opengrep-rules.python.lang.security.audit.logging.python-logger-credential-disclosure  # noqa: E501
        logger.warning("authkit_token_wrong_azp app=%s", cfg.app)
        raise SignInFailed("token issued to another client")
    return claims


def verify_id_token(
    cfg: AppConfig,
    token: str,
    keys: KeySource,
    *,
    nonce: str | None,
    subject: str | None = None,
) -> dict[str, Any]:
    """Verify an ID token from the auth service and return its claims.

    Args:
        nonce: The nonce this app stored when the sign-in started. Required for a
            sign-in; ``None`` only for a renewal, where ``subject`` is required instead.
        subject: On renewal, the subject the session belongs to; the token must match.
    """
    if nonce is None and subject is None:
        raise SignInFailed("a sign-in needs its nonce; a renewal needs its subject")
    claims = _decode(cfg, token, keys, ["exp", "iat", "sub", "aud", "iss"])
    if nonce is not None:
        claimed = claims.get("nonce")
        if not isinstance(claimed, str) or not secrets.compare_digest(claimed, nonce):
            logger.warning("authkit_nonce_mismatch app=%s", cfg.app)
            raise SignInFailed("nonce mismatch")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise SignInFailed("no subject")
    if subject is not None and claims["sub"] != subject:
        logger.warning("authkit_subject_changed app=%s", cfg.app)
        raise SignInFailed("renewal for another subject")
    return claims


def verify_logout_token(cfg: AppConfig, token: str, keys: KeySource) -> dict[str, Any]:
    """Verify a back-channel logout token (OIDC Back-Channel Logout 1.0, section 2.6)."""
    claims = _decode(cfg, token, keys, ["iat", "aud", "iss", "jti", "events"])
    events = claims.get("events")
    if not isinstance(events, dict) or LOGOUT_EVENT not in events:
        raise SignInFailed("not a logout token")
    if "nonce" in claims:
        raise SignInFailed("logout token must not carry a nonce")
    if not claims.get("sub") and not claims.get("sid"):
        raise SignInFailed("logout token names neither subject nor session")
    if not isinstance(claims.get("iat"), int) or claims["iat"] < time.time() - LOGOUT_MAX_AGE_S:
        raise SignInFailed("logout token too old")
    return claims
