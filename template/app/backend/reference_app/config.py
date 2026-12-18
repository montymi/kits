"""Settings, from the environment. Validate the whole registration before serving."""

from __future__ import annotations

import os
import re
from urllib.parse import urlsplit


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


DEVELOPMENT = _env("APP_DEVELOPMENT") == "1"
PUBLIC_URL = _env("PUBLIC_URL").removesuffix("/")
AUTH_ISSUER = _env("AUTH_ISSUER")
AUTH_CLIENT_ID = _env("AUTH_CLIENT_ID")
AUTH_PROJECT_ID = _env("AUTH_PROJECT_ID")
AUTH_ORG_ID = _env("AUTH_ORG_ID")
# 32+ random bytes, hex: signs the short-lived login cookie.
AUTH_STATE_SECRET = _env("AUTH_STATE_SECRET")
# The Styx gateway's OAuth client ids allowed to call /styx/run for a person, comma-separated.
GATEWAY_CLIENTS = tuple(c.strip() for c in _env("GATEWAY_CLIENTS").split(","))
DB_PATH = _env("APP_DB", "app.db")
# The built frontend (template/app/frontend/dist), served at / when set. The API stays under /api.
FRONTEND_DIST = _env("APP_FRONTEND_DIST")
# Cookies need https; only a local http run turns this off.
SECURE_COOKIES = _env("APP_INSECURE_COOKIES") != "1"
# Stands in for sign-in on a developer's machine. Never set it in a deployment.
DEV_USER = _env("APP_DEV_USER") or None


def sign_in_configured() -> bool:
    return all(
        (
            PUBLIC_URL,
            AUTH_ISSUER,
            AUTH_CLIENT_ID,
            AUTH_PROJECT_ID,
            AUTH_ORG_ID,
            AUTH_STATE_SECRET,
        )
    )


def _origin(name: str, value: str) -> None:
    url = urlsplit(value)
    host = url.hostname or ""
    local = host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")
    if (
        not host
        or url.username is not None
        or url.port == 0
        or value != f"{url.scheme}://{url.netloc}"
        or re.search(r"[\\\s*]", value)
        or local != DEVELOPMENT
        or not (url.scheme == "https" or (local and url.scheme == "http"))
    ):
        raise ValueError(
            f"{name} requires an HTTPS origin, or local loopback in development"
        )


def validate() -> None:
    """No discovery or database access. Reject unsafe deployments before the first request."""
    _origin("PUBLIC_URL", PUBLIC_URL)
    if _env("SESSION_COOKIE_DOMAIN") or _env("APP_COOKIE_DOMAIN"):
        raise ValueError("Session cookies must be host-only")
    if DEVELOPMENT:
        if any(
            _env(key)
            for key in ("RAILWAY_ENVIRONMENT", "RAILWAY_ENVIRONMENT_ID", "VERCEL")
        ):
            raise ValueError("Development mode is local only")
        if not AUTH_ISSUER and DEV_USER:
            return  # local stand-in, with no provider
    elif DEV_USER or not SECURE_COOKIES:
        raise ValueError("Development identity and insecure cookies are local only")
    if not sign_in_configured():
        raise ValueError("A complete AUTH_* registration is required")
    _origin("AUTH_ISSUER", AUTH_ISSUER)
    if not re.fullmatch(r"(?:[a-fA-F0-9]{2}){32,}", AUTH_STATE_SECRET):
        raise ValueError("AUTH_STATE_SECRET requires at least 32 hex-encoded bytes")
    identifiers = (AUTH_CLIENT_ID, AUTH_PROJECT_ID, AUTH_ORG_ID, *GATEWAY_CLIENTS)
    if (
        not GATEWAY_CLIENTS
        or AUTH_CLIENT_ID in GATEWAY_CLIENTS
        or not all(re.fullmatch(r"[^*,\s]+", value) for value in identifiers)
    ):
        raise ValueError(
            "Set exact app, project, organization and distinct gateway IDs"
        )
