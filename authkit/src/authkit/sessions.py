"""Browser sessions for a FastAPI app: the sign-in routes, and who is asking.

Install with the ``fastapi`` extra. Every app that signs people in through charon had the same
~200 lines: a cookie holding a random token, a table holding its hash, the subject, the roles
here and the auth service's refresh token (which never leaves the server), roles confirmed
again before every write and at most 15 minutes before reads, and five routes.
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
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic, sleep
from typing import Annotated, Any, Protocol
from weakref import WeakValueDictionary

import httpx
from fastapi import APIRouter, Form, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse

from authkit.config import AppConfig
from authkit.errors import MESSAGES, NotPermitted, SignInFailed, Unavailable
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
# When another worker used this session's refresh token first: how often to take the new one,
# and how long to wait for it to be stored.
_ROTATION_TRIES = 3
_ROTATION_WAIT_S = 1.0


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


class _Check:
    """One session's checks at the auth service, one at a time in this process: parallel requests
    would spend the same single-use refresh token. Those that waited share the answer."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.began_at = float("-inf")
        self.answered: bool | None = None  # True: confirmed. False: no answer. None: neither.


def _unavailable() -> HTTPException:
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "Your sign-in can't be checked just now. Nothing was changed. Please try again.",
        headers={"Retry-After": "5"},
    )


@dataclass
class BrowserSessions:
    """One app's browser sign-in.

    ``config`` and ``store`` are called per request, so an app may build them late (they are
    responsible for expiring any signed registration and returning None when retired).
    ``role_age_s`` can tighten the read window for apps with sensitive GET endpoints.
    Roles above player read within 60 seconds. A write always asks the auth service first.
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
        self._checks: WeakValueDictionary[str, _Check] = WeakValueDictionary()
        self._checks_lock = threading.Lock()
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
        """The subject this browser is signed in as, None when nobody is (or the role is gone).

        A write is allowed only by roles the auth service confirmed after the request came in;
        a read, by roles confirmed within the read window. Raises HTTP 503, and keeps the
        session, when that confirmation is due and the auth service doesn't answer.
        """
        token = request.cookies.get(self.session_cookie)
        if not token:
            return None
        asked_at = getattr(request.state, "asked_at", None)
        if asked_at is None:
            asked_at = request.state.asked_at = monotonic()
        key, store = hash_token(token), self.store()
        found = store.web_session(key)
        if found is None or self.config() is None:
            return None
        if self._recent(request, found):
            return self._holder(found)
        # Held by the request too, so asking twice in one request is one check.
        check = request.state.role_check = self._check(key)
        with check.lock:
            # What the last check did, if this request waited for it.
            found, cfg = store.web_session(key), self.config()
            if found is None or cfg is None:
                return None
            if self._recent(request, found):
                return self._holder(found)
            if check.began_at >= asked_at and check.answered is not None:
                if not check.answered:
                    raise _unavailable()
                return self._holder(found)
            check.began_at, check.answered = monotonic(), None
            try:
                subject = self._confirm(request, store, cfg, found)
            except Unavailable:
                check.answered = False
                raise _unavailable() from None
            check.answered = subject is not None or None
            return subject

    def _recent(self, request: Request, found: StoredSession) -> bool:
        """Whether the stored roles are recent enough for this request. Never for a write."""
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            return False
        window = self.role_age_s
        if self.role != PLAYER:
            window = min(window, SENSITIVE_RECHECK_S)
        return 0 <= time.time() - found.renewed_at < window

    def _holder(self, found: StoredSession) -> str | None:
        held = Identity(found.subject, found.roles, found.session_id, None)
        return found.subject if held.has_role(self.role) else None

    def _check(self, key: str) -> _Check:
        with self._checks_lock:
            return self._checks.setdefault(key, _Check())

    def _confirm(
        self, request: Request, store: SessionStore, cfg: AppConfig, found: StoredSession
    ) -> str | None:
        """Ask the auth service for the roles now, and store what it says."""
        for _ in range(_ROTATION_TRIES):
            used = found.refresh_token
            try:
                renewed = renew(
                    cfg,
                    Identity(found.subject, found.roles, found.session_id, used),
                    http=self.http,
                    keys=self.keys,
                )
                break
            except Unavailable:
                raise
            except SignInFailed as refused:
                # A refresh token works once. Another worker may have just used this one.
                if used and not isinstance(refused, NotPermitted):
                    now = self._rotated(store, found.token_hash, used)
                    if now is None:
                        return None
                    if now.refresh_token != used:
                        found = now
                        continue
                # A role taken away says so; anything else is a session that ran out.
                store.end_web_sessions(token_hash=found.token_hash)
                request.state.ended = "removed" if isinstance(refused, NotPermitted) else "expired"
                return None
        else:
            raise Unavailable("other workers kept renewing this session")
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

    @staticmethod
    def _rotated(store: SessionStore, key: str, used: str) -> StoredSession | None:
        """The session once its refresh token is no longer ``used``, or as it is after a moment:
        the worker that won may not have stored the new one yet."""
        until = monotonic() + _ROTATION_WAIT_S
        while True:
            found = store.web_session(key)
            if found is None or found.refresh_token != used or monotonic() >= until:
                return found
            sleep(0.05)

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
