"""The app: /health, the kits endpoint, sign-in, notes, and the language at /styx."""

from __future__ import annotations

from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from authkit import kits
from reference_app import auth, coach, config, language
from reference_app.auth import Reader
from reference_app.store import MAX_BODY, Store, sqlite_connect


@lru_cache(maxsize=1)
def get_store() -> Store:
    return Store(sqlite_connect(config.DB_PATH))


class NoteBody(BaseModel):
    body: str = Field(min_length=1, max_length=MAX_BODY)


api = APIRouter(prefix="/api")


@api.get("/notes")
def list_notes(reader: Reader) -> dict[str, list[dict[str, str]]]:
    return {
        "notes": [{"id": n.note_id, "body": n.body} for n in get_store().notes(reader)]
    }


@api.post("/notes", status_code=201)
def add_note(body: NoteBody, reader: Reader) -> dict[str, str]:
    note = get_store().add_note(reader, body.body)
    return {"id": note.note_id, "body": note.body}


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.validate()
    yield


app = FastAPI(
    title="Reference app",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)


@app.middleware("http")
async def browser_origin(request: Request, call_next):
    """A browser session cannot authorize a cross-origin write or logout."""
    path = request.url.path
    if (
        request.method not in {"GET", "HEAD", "OPTIONS"}
        and path.startswith("/api/")
        and path != "/api/auth/backchannel-logout"
        and (auth.sessions.session_cookie in request.cookies or config.DEV_USER)
    ):
        origin = request.headers.get("origin")
        same_origin = (
            origin == config.PUBLIC_URL
            if origin is not None
            else request.headers.get("sec-fetch-site") == "same-origin"
        )
        if not same_origin:
            return Response(status_code=403)
    return await call_next(request)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "reference"}


app.include_router(api)
app.include_router(coach.router)
app.include_router(auth.router)
app.include_router(language.router)
app.include_router(kits.router)  # what Hades reads daily to check the running kits

# The page itself, last, so no route above is shadowed. Public: it holds no one's data.
if config.FRONTEND_DIST and Path(config.FRONTEND_DIST).is_dir():
    app.mount(
        "/", StaticFiles(directory=config.FRONTEND_DIST, html=True), name="frontend"
    )
