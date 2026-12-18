"""Access tokens a gateway presents on a person's behalf (charon docs/contracts/gateway-tokens.md).

A browser signs in with the code flow (:mod:`authkit.flow`); an agent's gateway instead sends
``Authorization: Bearer <token>``, a token it exchanged at the auth service for **this app
alone**. :func:`verify_access_token` accepts exactly that and nothing else:

- signed by this app's own auth service (``cfg.provider``): another network's token is refused
  until that network is trusted on purpose;
- ``aud`` is exactly this app's project (invariant I1), so neither an ID token nor a token that
  another app would also accept gets in;
- obtained by a client this app trusts, named in ``client_id`` (access tokens carry no ``azp``);
- short-lived: at most ``max_lifetime_s`` between ``iat`` and ``exp`` (invariant I2), so a
  suspension still takes effect within minutes even if the auth service's setting drifts;
- for a subject, with this project's roles (only this project's claim counts).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

import jwt

from authkit.config import AppConfig
from authkit.errors import ConfigError, SignInFailed
from authkit.roles import has_role, parse_roles
from authkit.tokens import KeySource
from authkit.zitadel import ORG_CLAIM

logger = logging.getLogger("authkit")

MAX_LIFETIME_S = 15 * 60


@dataclass(frozen=True)
class Bearer:
    """Who an access token speaks for, and which trusted client presented it. ``issuer`` is the
    token's ``iss``, checked to be this app's provider: with ``subject`` it names the person
    (langkit.Person.of), since the same subject at another identity provider is someone else."""

    subject: str
    roles: frozenset[str]
    client: str
    issuer: str = ""

    def has_role(self, needed: str) -> bool:
        return has_role(self.roles, needed)


def gateway_clients(cfg: AppConfig, clients: Collection[str]) -> frozenset[str]:
    """Freeze this deployment's allowlist. A single string is never a collection of IDs."""
    if (
        not clients
        or isinstance(clients, str | bytes)
        or any(
            not isinstance(c, str) or not re.fullmatch(r"[^*,\s]+", c) or c == cfg.client_id
            for c in clients
        )
    ):
        raise ConfigError("clients: name this environment's distinct gateway clients")
    return frozenset(clients)


def verify_access_token(
    cfg: AppConfig,
    token: str,
    keys: KeySource,
    *,
    clients: Collection[str],
    max_lifetime_s: int = MAX_LIFETIME_S,
) -> Bearer:
    """Verify a gateway's access token for this app and return whom it speaks for.

    Args:
        clients: The client ids allowed to present tokens here (the gateway's). Required:
            an empty list is a configuration error, never "any client".

    Raises:
        ConfigError: If ``clients`` is empty.
        SignInFailed: If the token is not one this app accepts. The reason is logged, not
            returned, so a caller learns nothing about which check failed.
    """
    trusted = gateway_clients(cfg, clients)
    if not isinstance(token, str) or not token.strip():
        raise SignInFailed("empty token")

    def refuse(reason: str, **detail: Any) -> SignInFailed:
        extra = "".join(f" {k}={v}" for k, v in detail.items())
        logger.warning("authkit_bearer_rejected app=%s reason=%s%s", cfg.app, reason, extra)
        return SignInFailed("token rejected")

    try:
        claims = jwt.decode(
            token,
            keys.key_for(token),
            algorithms=list(cfg.algorithms),
            audience=cfg.project_id,
            issuer=cfg.provider.issuer,
            leeway=cfg.leeway_s,
            options={"require": ["exp", "iat", "sub", "aud", "iss", "client_id"]},
        )
    except Exception as exc:
        raise refuse("invalid", error=type(exc).__name__) from exc

    aud = claims["aud"]
    if (aud if isinstance(aud, list) else [aud]) != [cfg.project_id]:
        raise refuse("audience_not_exactly_this_app")
    if not isinstance(claims["client_id"], str) or claims["client_id"] not in trusted:
        raise refuse("untrusted_client")
    # The exchange can omit the resource owner. Never accept an explicit mismatch.
    if cfg.org_id and ORG_CLAIM in claims and claims[ORG_CLAIM] != cfg.org_id:
        raise refuse("wrong_organization")
    lifetime = (
        claims["exp"] - claims["iat"]
        if all(isinstance(claims[k], int) for k in ("exp", "iat"))
        else None
    )
    if lifetime is None or lifetime > max_lifetime_s:
        raise refuse("lifetime_too_long", lifetime=lifetime)
    if not isinstance(claims["sub"], str) or not claims["sub"]:
        raise refuse("no_subject")
    return Bearer(
        subject=claims["sub"],
        roles=parse_roles(claims.get(cfg.roles_claim)),
        client=claims["client_id"],
        issuer=claims["iss"],  # jwt.decode checked it is cfg.provider.issuer
    )
