"""Disposable staging-only wrapper; refuse to run outside its isolated project."""
import os
import secrets
import time
from functools import lru_cache

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

PROJECT = "e400214a-ebc1-4d73-92e2-49546dfce92c"
ENVIRONMENT = "b565bc7a-d9d6-435f-99f8-21e0ae223acc"
ORIGIN = "https://promotion-pilot.montymi.com"
ISOLATED_ISSUER = "https://zitadel-staging-a0fc6d0f.up.railway.app"
LETHE_ISSUER = "https://lethe.montymi.com"
TRACK = os.environ.get("PILOT_TRACK", "isolated")
if TRACK not in ("isolated", "lethe"):
    raise RuntimeError("Invalid pilot track")
ISSUER = LETHE_ISSUER if TRACK == "lethe" else ISOLATED_ISSUER

if (os.environ.get("RAILWAY_PROJECT_ID") != PROJECT
        or os.environ.get("RAILWAY_ENVIRONMENT_ID") != ENVIRONMENT
        or os.environ.get("PUBLIC_URL") != ORIGIN
        or os.environ.get("AUTH_ISSUER") != ISSUER):
    raise RuntimeError("Pilot requires the isolated Railway environment and issuer")

mode = os.environ.get("PILOT_ACTIVATED", "0")
if mode not in ("0", "1"):
    raise RuntimeError("Invalid pilot activation mode")

if TRACK == "lethe":
    if mode != "0":
        raise RuntimeError("Lethe track never activates the agent pilot")
    # Lethe is the member-publishing track, not a Connect/service-principal issuer.
    # No reference application, language router, gateway token path or user-data API.
    from fastapi import Depends, Request, Response
    from authkit import AppConfig, discover
    from authkit.errors import ConfigError
    from authkit.network import signin
    from authkit.sessions import BrowserSessions
    from reference_app.store import Store, sqlite_connect

    APP_ID = "promotion-pilot"
    NETWORK_KEY = "ed25519:CEgriTlrmJyM21iIAadlX04YJBKPwiI8KkRys246VgU"
    # This single-replica disposable pilot intentionally loses sessions on redeploy.
    state_secret = secrets.token_bytes(32)

    @lru_cache(maxsize=1)
    def store():
        return Store(sqlite_connect("/data/pilot-lethe.db"))

    @lru_cache(maxsize=1)
    def provider():
        return discover(LETHE_ISSUER)

    @lru_cache(maxsize=1)
    def registration(bucket):
        try:
            signed = signin(APP_ID, ORIGIN, NETWORK_KEY, issuer=LETHE_ISSUER)
            return signed, AppConfig(
                app=APP_ID, provider=provider(), client_id=signed.client_id,
                client_secret="", token_auth="none",
                redirect_uri=ORIGIN + "/api/auth/callback",
                project_id=signed.project_id, org_id=signed.org_id,
                state_secret=state_secret,
            )
        except ConfigError:
            return None

    def auth_config():
        result = registration(int(time.time()) // 5)
        if result is None or result[0].expires_at <= time.time():
            return None
        return result[1]

    sessions = BrowserSessions(
        app="promotion_pilot", config=auth_config, store=store,
        secure_cookies=True, role_age_s=1, app_name="Promotion pilot",
    )
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def browser_origin(request: Request, call_next):
        if request.url.path == "/api/auth/logout" and request.method == "POST":
            if request.headers.get("origin") != ORIGIN:
                return Response(status_code=403)
        return await call_next(request)

    app.include_router(sessions.router)

    @app.get("/health")
    def health():
        return {"status": "ok", "service": APP_ID, "track": "lethe"}

    @app.get("/api/probe")
    def probe(_reader: str = Depends(sessions.current)):
        return {"authenticated": True, "track": "lethe"}

    @app.get("/", response_class=HTMLResponse)
    def index():
        if auth_config() is None:
            return (
                '<h1>Promotion pilot</h1><p>Awaiting signed Lethe registration.</p>'
                '<a href="https://charon.montymi.com/publish?app_id=promotion-pilot'
                '&amp;name=Promotion%20pilot&amp;about=Disposable%20browser%20auth%20test'
                '&amp;url=https%3A%2F%2Fpromotion-pilot.montymi.com">Request publishing</a>'
            )
        return (
            '<h1>Promotion pilot</h1><a href="/api/auth/start?return_to=/api/probe">Sign in</a>'
            '<p><a href="/api/probe">Check session</a></p>'
            '<form method="post" action="/api/auth/logout"><button>Sign out</button></form>'
        )

elif mode == "0":
    # No application router, mock identity, registration, or test-data write path
    # is installed until the real staging registration has been supplied.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health():
        return {"status": "awaiting_staging_registration", "service": "promotion-pilot"}

    @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def closed(path: str):
        return JSONResponse({"error": "staging_registration_required"}, status_code=503)

else:
    from reference_app.app import app
    from reference_app import config

    # Keep the existing full identity validation and fail at startup if IDs are missing.
    config.validate()

    @app.get("/.well-known/montymi.json")
    def card():
        return {
            "montymi": 2, "id": "reference", "project": "reference",
            "name": "Promotion pilot", "about": "Disposable isolated release test.",
            "url": ORIGIN, "health": ORIGIN + "/health", "repo": "montymi/kits",
            "visibility": "private",
            "language": {
                "name": "the reference language", "check": ORIGIN + "/styx/check?q={query}",
                "grammar": ORIGIN + "/styx/grammar", "run": ORIGIN + "/styx/run",
            },
        }

    @app.get("/", response_class=HTMLResponse)
    def index():
        return '<h1>Isolated promotion pilot</h1><a href="/api/auth/start?return_to=/">Sign in</a>'
