"""Disposable staging-only wrapper; refuse to run outside its isolated project."""
import os

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

PROJECT = "e400214a-ebc1-4d73-92e2-49546dfce92c"
ENVIRONMENT = "b565bc7a-d9d6-435f-99f8-21e0ae223acc"
ORIGIN = "https://promotion-pilot.montymi.com"
ISSUER = "https://zitadel-staging-a0fc6d0f.up.railway.app"

if (os.environ.get("RAILWAY_PROJECT_ID") != PROJECT
        or os.environ.get("RAILWAY_ENVIRONMENT_ID") != ENVIRONMENT
        or os.environ.get("PUBLIC_URL") != ORIGIN
        or os.environ.get("AUTH_ISSUER") != ISSUER):
    raise RuntimeError("Pilot requires the isolated Railway environment and issuer")

mode = os.environ.get("PILOT_ACTIVATED", "0")
if mode not in ("0", "1"):
    raise RuntimeError("Invalid pilot activation mode")

if mode == "0":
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
