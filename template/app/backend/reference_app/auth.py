"""Who is asking: a person signed in through charon, in this browser. authkit does the work
(`BrowserSessions`: the cookie, the hashed-token session, renewal, and the five /api/auth routes);
this module is the app's registration with the auth service and nothing more."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from authkit.sessions import BrowserSessions
from fastapi import Depends

from authkit import AppConfig, discover
from reference_app import config


@lru_cache(maxsize=1)
def auth_config() -> AppConfig | None:
    """This app's registration with the auth service, or None while sign-in is off."""
    if not config.sign_in_configured():
        return None
    return AppConfig(
        app="reference",
        provider=discover(config.AUTH_ISSUER),
        client_id=config.AUTH_CLIENT_ID,
        client_secret="",
        token_auth="none",  # a public client: PKCE, no secret
        redirect_uri=f"{config.PUBLIC_URL}/api/auth/callback",
        project_id=config.AUTH_PROJECT_ID,
        org_id=config.AUTH_ORG_ID,
        state_secret=bytes.fromhex(config.AUTH_STATE_SECRET),
    )


def _store():
    from reference_app.app import get_store

    return get_store()


# Each argument is a function, not a value, so a test may change the config underneath.
sessions = BrowserSessions(
    app="reference",
    config=lambda: auth_config(),
    store=_store,
    secure_cookies=lambda: not config.DEVELOPMENT or config.SECURE_COOKIES,
    dev_subject=lambda: config.DEV_USER if config.DEVELOPMENT else None,
    app_name="the reference app",
)
router = sessions.router
Reader = Annotated[str, Depends(sessions.current)]
