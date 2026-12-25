"""FastAPI helpers: role-checking dependencies, and a check that no route forgot one.

Install with the ``fastapi`` extra. :func:`require` guards a browser route: the app supplies
how to find the signed-in :class:`~authkit.flow.Identity` (its own session lookup).
:func:`require_bearer` guards a route a gateway calls with an access token
(:mod:`authkit.bearer`).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable
from typing import Any

from fastapi import HTTPException, Request, status

from authkit.bearer import MAX_LIFETIME_S, Bearer, gateway_clients, verify_access_token
from authkit.config import AppConfig
from authkit.errors import ConfigError, SignInFailed
from authkit.flow import Identity
from authkit.roles import has_role
from authkit.tokens import KeySource, jwks_keys

_MARK = "__authkit_role__"


def require(role: str, current: Callable[[Request], Identity | None]) -> Callable[..., Identity]:
    """A dependency that yields the signed-in identity if it holds ``role`` here.

    401 when nobody is signed in, 403 when the role is missing.
    """
    has_role((), role)  # raises on an unknown role name, at import time

    def dependency(request: Request) -> Identity:
        identity = current(request)
        if identity is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in.")
        if not identity.has_role(role):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed.")
        return identity

    setattr(dependency, _MARK, role)
    return dependency


def require_bearer(
    role: str,
    cfg: AppConfig,
    *,
    clients: Collection[str],
    keys: KeySource | None = None,
    max_lifetime_s: int = MAX_LIFETIME_S,
) -> Callable[..., Bearer]:
    """A dependency that yields the :class:`~authkit.bearer.Bearer` of a gateway's access
    token, if it holds ``role`` here. Sets ``request.state.authkit_bearer`` so the route knows
    a token, not a browser, is calling (a token must use the checked form of a request).

    401 (with ``WWW-Authenticate: Bearer``) when the token is missing or refused, 403 when the
    role is missing. ``keys`` defaults to the auth service's JWKS.
    """
    has_role((), role)
    try:
        trusted = gateway_clients(cfg, clients)
    except ConfigError as exc:
        raise ValueError(str(exc)) from exc
    challenge = {"WWW-Authenticate": "Bearer"}

    def dependency(request: Request) -> Bearer:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in.", challenge)
        try:
            bearer = verify_access_token(
                cfg,
                token.strip(),
                keys or jwks_keys(cfg.provider.jwks_uri),
                clients=trusted,
                max_lifetime_s=max_lifetime_s,
            )
        except SignInFailed:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in.", challenge) from None
        if not bearer.has_role(role):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed.")
        request.state.authkit_bearer = bearer
        return bearer

    setattr(dependency, _MARK, role)
    return dependency


def mark(dependency: Callable[..., Any], role: str) -> Callable[..., Any]:
    """Count an app's own dependency as a role check for :func:`unguarded_routes`.

    Only for a dependency that itself refuses (401/403) unless :func:`require` or
    :func:`require_bearer` passes, such as "a browser session, or a gateway's token".
    """
    has_role((), role)
    setattr(dependency, _MARK, role)
    return dependency


def _guarded(dependant: Any) -> bool:
    if getattr(dependant.call, _MARK, None):
        return True
    return any(_guarded(sub) for sub in dependant.dependencies)


def _flatten(routes: Iterable[Any]) -> Iterable[Any]:
    """Every route an app serves, with routers added by ``include_router`` opened up.

    Newer FastAPI keeps an included router as one entry. ``iter_route_contexts``, which FastAPI's
    own OpenAPI page is built from, opens it into routes with their prefix and the router's
    dependencies applied. Older FastAPI copies the routes onto the app, so there is nothing to open.
    """
    from fastapi import routing

    contexts = getattr(routing, "iter_route_contexts", None)
    if contexts is None:
        yield from routes
        return
    for route in contexts(list(routes)):
        # Before 0.168 a WebSocket route kept its full path and merged dependencies only here.
        inner = getattr(route, "starlette_route", None)
        yield route if inner is None else inner


def unguarded_routes(app: Any, public: Iterable[str]) -> list[str]:
    """Paths of routes that neither use :func:`require` nor are listed in ``public``.

    For each app's test suite: ``assert unguarded_routes(app, PUBLIC) == []``. Routes without
    FastAPI dependencies (plain Starlette routes, mounts such as static files, the docs) are
    reported too, so list the ones that are meant to be public. An entry with no path is reported
    by its type, such as ``<Host>``.
    """
    allowed = set(public)
    missing = set()
    for route in _flatten(app.routes):
        path = getattr(route, "path", None)
        if path is None:
            # Reported, not skipped: an entry this can't read must never pass as checked.
            path = f"<{type(getattr(route, 'original_route', route)).__name__}>"
        if path in allowed:
            continue
        dependant = getattr(route, "dependant", None)
        if dependant is None or not _guarded(dependant):
            missing.add(path)
    return sorted(missing)
