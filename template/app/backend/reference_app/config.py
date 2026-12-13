"""Settings, from the environment. Sign-in is on only when every sign-in value is set."""

from __future__ import annotations

import os


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


PUBLIC_URL = _env("PUBLIC_URL").rstrip("/")
AUTH_ISSUER = _env("AUTH_ISSUER")
AUTH_CLIENT_ID = _env("AUTH_CLIENT_ID")
AUTH_PROJECT_ID = _env("AUTH_PROJECT_ID")
# 32+ random bytes, hex: signs the short-lived login cookie.
AUTH_STATE_SECRET = _env("AUTH_STATE_SECRET")
# The Styx gateway's OAuth client ids allowed to call /styx/run for a person, comma-separated.
GATEWAY_CLIENTS = tuple(
    c.strip() for c in _env("GATEWAY_CLIENTS").split(",") if c.strip()
)
DB_PATH = _env("APP_DB", "app.db")
# The built frontend (template/app/frontend/dist), served at / when set. The API stays under /api.
FRONTEND_DIST = _env("APP_FRONTEND_DIST")
# Cookies need https; only a local http run turns this off.
SECURE_COOKIES = _env("APP_INSECURE_COOKIES") != "1"
# Stands in for sign-in on a developer's machine. Never set it in a deployment.
DEV_USER = _env("APP_DEV_USER") or None


def sign_in_configured() -> bool:
    return all(
        (PUBLIC_URL, AUTH_ISSUER, AUTH_CLIENT_ID, AUTH_PROJECT_ID, AUTH_STATE_SECRET)
    )
