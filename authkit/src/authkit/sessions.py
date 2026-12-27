"""Browser sessions for a FastAPI app: the sign-in routes, and who is asking.

Install with the ``fastapi`` extra. Every app that signs people in through charon had the same
~200 lines: a cookie holding a random token, a table holding its hash, the subject, the roles
here and the auth service's refresh token (which never leaves the server), roles confirmed
again at most 60 seconds before writes or 15 minutes before reads, and five routes.
:class:`BrowserSessions` provides this logic. The app supplies a :class:`SessionStore`
and its registration (:class:`~authkit.config.AppConfig`) to get a router and dependencies.

    sessions = BrowserSessions(app="docs", config=auth_config, store=get_store,
                               secure_cookies=True)
    app.include_router(sessions.router)          # /api/auth/{me,start,callback,logout,...}
    Reader = Annotated[str, Depends(sessions.current)]          # 401 when nobody is signed in
    Maybe = Annotated[str | None, Depends(sessions.optional)]   # None for a guest
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Protocol

import httpx
from fastapi import APIRouter, Form, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse

from authkit.config import AppConfig
from authkit.errors import MESSAGES, NotPermitted, SignInFailed
from authkit.fastapi import mark
from authkit.flow import (
    LOGIN_TTL_S,
    RENEW_AFTER_S,
    Identity,
    finish_login,
    logout_notice,
    renew,
    safe_return_to,
    start_login,
)
from authkit.roles import PLAYER
from authkit.seal import format_seal, parse_seal
from authkit.tokens import KeySource

logger = logging.getLogger(__name__)

SESSION_TTL_S = 30 * 24 * 60 * 60
SENSITIVE_RECHECK_S = 60


class StoredSession(Protocol):
    """What :meth:`SessionStore.web_session` returns."""

    token_hash: str
    subject: str
    roles: frozenset[str]
    session_id: str | None
    refresh_token: str | None
    renewed_at: float


class SessionStore(Protocol):
    """All replicas must share the same session and logout state.

    Store only a hash of the cookie. A renewal must update an existing, live row
    and never recreate a session that was concurrently ended.
    """

    def web_session(self, token_hash: str) -> StoredSession | None: ...

    def start_web_session(
        self,
        token_hash: str,
        subject: str,
        roles: frozenset[str],
        session_id: str | None,
        refresh_token: str | None,
    ) -> None: ...

    def renew_web_session(
        self, token_hash: str, roles: frozenset[str], refresh_token: str | None
    ) -> None: ...

    def end_web_sessions(
        self,
        *,
        token_hash: str | None = None,
        subject: str | None = None,
        session_id: str | None = None,
    ) -> int: ...


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class BrowserSessions:
    """One app's browser sign-in.

    ``config`` and ``store`` are called per request, so an app may build them late (they are
    responsible for expiring any signed registration and returning None when retired).
    ``role_age_s`` can tighten the read window for apps with sensitive GET endpoints.
    Writes and roles above player always have a maximum 60-second window.
    ``dev_subject`` (a local-development stand-in) wins over any session and must never be set in
    a deployment. ``http`` and ``keys`` replace the network for tests.
    """

    app: str
    config: Callable[[], AppConfig | None]
    store: Callable[[], SessionStore]
    secure_cookies: bool | Callable[[], bool] = True
    role: str = PLAYER
    dev_subject: Callable[[], str | None] = lambda: None
    # Extra fields for /me, from the subject (the dev stand-in, the signed-in person, or None).
    me_extra: Callable[[str | None], dict[str, Any]] | None = None
    prefix: str = "/api/auth"
    # Where a refused sign-in lands; {kind} is authkit's (failed, expired, no_role, removed).
    failed_url: str = "/?signin={kind}"
    # With these, /me carries authkit's MESSAGES worded for this app (its display name) and where
    # someone with no role asks for access, so the page can say why a sign-in was refused.
    app_name: str | None = None
    request_access_url: str | None = None
    http: httpx.Client | None = None
    keys: KeySource | None = None
    role_age_s: int = RENEW_AFTER_S

    def __post_init__(self) -> None:
        if not 0 < self.role_age_s <= RENEW_AFTER_S:
            raise ValueError("role_age_s must be between 1 and RENEW_AFTER_S")
        self.session_cookie = f"{self.app}_session"
        self.login_cookie = f"{self.app}_login"
        # The member's seal, for /me. A cookie and not a column, so no app's store changes: it
        # is a picture, read back only through parse_seal and trusted for nothing.
        self.seal_cookie = f"{self.app}_seal"

        # The dependencies are built once, so they can be marked as role checks for
        # authkit.fastapi.unguarded_routes: `current` refuses unless the role is held.
        def current(request: Request) -> str:
            subject = self._optional(request)
            if subject is None:
                raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in first.")
            return subject

        def optional(request: Request) -> str | None:
            return self._optional(request)

        self.current: Callable[..., str] = mark(current, self.role)
        self.optional: Callable[..., str | None] = optional
        self.router = self._router()

    # -- who is asking ---------------------------------------------------------------------

    def signed_in(self, request: Request) -> str | None:
        """The subject this browser is signed in as, renewing its roles when they are due;
        None when nobody is (or the role is gone)."""
        token = request.cookies.get(self.session_cookie)
        if not token:
            return None
        store = self.store()
        found = store.web_session(hash_token(token))
        if found is None:
            return None
        cfg = self.config()
        if cfg is None:
            return None
        window = self.role_age_s
        if self.role != PLAYER or request.method not in {"GET", "HEAD", "OPTIONS"}:
            window = min(window, SENSITIVE_RECHECK_S)
        if 0 <= time.time() - found.renewed_at < window:
            held = Identity(found.subject, found.roles, found.session_id, None)
            return found.subject if held.has_role(self.role) else None
        try:
            renewed = renew(
                cfg,
                Identity(found.subject, found.roles, found.session_id, found.refresh_token),
                http=self.http,
                keys=self.keys,
            )
        except SignInFailed as refused:
            # A role taken away says so; anything else is a session that ran out.
            store.end_web_sessions(token_hash=found.token_hash)
            request.state.ended = "removed" if isinstance(refused, NotPermitted) else "expired"
            return None
        if not renewed.has_role(self.role):
            store.end_web_sessions(token_hash=found.token_hash)
            request.state.ended = "removed"
            return None
        # Provider I/O can overlap a logout on another worker or app retirement.
        if self.config() != cfg:
            store.end_web_sessions(token_hash=found.token_hash)
            return None
        if store.web_session(found.token_hash) is None:
            return None
        store.renew_web_session(found.token_hash, renewed.roles, renewed.refresh_token)
        request.state.renewed_seal = (renewed.seal,)
        current = store.web_session(found.token_hash)
        return found.subject if current is not None and current.subject == found.subject else None

    def messages(self) -> dict[str, dict[str, str]]:
        """authkit's MESSAGES for this app: one title, body and action for each kind."""
        return {
            kind: {part: text.format(app=self.app_name) for part, text in message.items()}
            for kind, message in MESSAGES.items()
        }

    def _optional(self, request: Request) -> str | None:
        return self.dev_subject() or self.signed_in(request)

    def _secure(self) -> bool:
        return self.secure_cookies() if callable(self.secure_cookies) else self.secure_cookies

    def _set_seal(self, response: Response, seal: dict[str, str] | None) -> None:
        if seal is None:
            response.delete_cookie(self.seal_cookie, path=self.prefix)
            return
        response.set_cookie(
            self.seal_cookie,
            format_seal(seal),
            max_age=SESSION_TTL_S,
            httponly=True,
            secure=self._secure(),
            samesite="lax",
            path=self.prefix,
        )

    def _cfg(self) -> AppConfig:
        cfg = self.config()
        if cfg is None:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Sign-in is not set up here.")
        return cfg

    # -- the routes ------------------------------------------------------------------------

    def _router(self) -> APIRouter:
        router = APIRouter(prefix=self.prefix)

        @router.get("/me")
        def me(request: Request, response: Response) -> dict[str, Any]:
            """Whether this browser is signed in, and whether it could be."""
            dev = self.dev_subject()
            who = dev or self.signed_in(request)
            found: dict[str, Any] = {
                "signed_in": who is not None,
                "dev": bool(dev),
                "can_sign_in": not dev and self.config() is not None,
                # Why a session just ended ("removed", "expired"), once; else None.
                "ended": None if dev else getattr(request.state, "ended", None),
            }
            if self.app_name:
                found["messages"] = self.messages()
            if self.request_access_url:
                found["request_access"] = self.request_access_url
            if who is not None and not dev:
                found["subject"] = who
                seal = parse_seal(request.cookies.get(self.seal_cookie))
                # This request renewed the session: the token just read has the seal as it is now.
                renewed = getattr(request.state, "renewed_seal", None)
                if renewed is not None and renewed[0] != seal:
                    seal = renewed[0]
                    self._set_seal(response, seal)
                if seal is not None:
                    found["seal"] = seal
            if self.me_extra:
                found.update(self.me_extra(who))
            return found

        @router.get("/start")
        def start(return_to: str | None = None) -> RedirectResponse:
            begun = start_login(self._cfg(), safe_return_to(return_to))
            response = RedirectResponse(begun.url, status.HTTP_303_SEE_OTHER)
            response.set_cookie(
                self.login_cookie,
                begun.cookie,
                max_age=LOGIN_TTL_S,
                httponly=True,
                secure=self._secure(),
                samesite="lax",
                path=self.prefix,
            )
            return response

        @router.get("/callback")
        def callback(
            request: Request,
            code: str | None = None,
            state: str | None = None,
            error: str | None = None,
        ) -> RedirectResponse:
            cfg = self._cfg()
            try:
                done = finish_login(
                    cfg,
                    cookie=request.cookies.get(self.login_cookie),
                    code=code,
                    state=state,
                    error=error,
                    http=self.http,
                    keys=self.keys,
                )
            except SignInFailed as failed:
                logger.info("sign_in_failed", extra={"kind": failed.kind, "reason": failed.reason})
                kind = failed.kind if failed.kind in MESSAGES else "failed"
                response = RedirectResponse(
                    self.failed_url.format(kind=kind), status.HTTP_303_SEE_OTHER
                )
                response.delete_cookie(self.login_cookie, path=self.prefix)
                return response
            token = secrets.token_urlsafe(32)
            identity = done.identity
            self.store().start_web_session(
                hash_token(token),
                identity.subject,
                identity.roles,
                identity.session_id,
                identity.refresh_token,
            )
            response = RedirectResponse(done.return_to, status.HTTP_303_SEE_OTHER)
            response.delete_cookie(self.login_cookie, path=self.prefix)
            response.set_cookie(
                self.session_cookie,
                token,
                max_age=SESSION_TTL_S,
                httponly=True,
                secure=self._secure(),
                samesite="lax",
                path="/",
            )
            self._set_seal(response, identity.seal)
            return response

        @router.post("/logout")
        def logout(request: Request) -> RedirectResponse:
            token = request.cookies.get(self.session_cookie)
            if token:
                self.store().end_web_sessions(token_hash=hash_token(token))
            response = RedirectResponse("/", status.HTTP_303_SEE_OTHER)
            response.delete_cookie(self.session_cookie, path="/")
            response.delete_cookie(self.seal_cookie, path=self.prefix)
            return response

        @router.post("/backchannel-logout")
        def backchannel_logout(logout_token: Annotated[str, Form()]) -> dict[str, int]:
            """The auth service ending a session (a sign-out elsewhere, a removed role)."""
            cfg = self._cfg()
            try:
                notice = logout_notice(cfg, logout_token, keys=self.keys)
            except SignInFailed:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Not a logout notice.") from None
            ended = self.store().end_web_sessions(
                session_id=notice.session_id, subject=notice.subject
            )
            return {"ended": ended}

        return router


__all__ = ["BrowserSessions", "SessionStore", "StoredSession", "hash_token", "SESSION_TTL_S"]
