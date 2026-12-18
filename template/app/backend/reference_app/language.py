"""The app's language: one sentence reads or changes a person's notes, for an assistant through the
Styx gateway (langkit's contract).

Reads: ``notes``. Writes: ``add "text"``, which makes a note. Quoted text escapes ``\\n``, ``\\"``
and ``\\\\``.
"""

from __future__ import annotations

import re
from contextlib import suppress
from typing import Annotated, Any

from authkit.fastapi import mark, require_bearer
from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

import langkit
from authkit import Bearer
from reference_app import config
from reference_app.store import MAX_BODY, Store

APP_ID = "reference"
NAME = "the reference language"
DESCRIBE = "Read and add a person's private notes."
BATCH = 20
VERBS = [
    langkit.Verb("notes", "question", "read", "The person's notes, newest first."),
    langkit.Verb("add", "command", "write", "Add a note."),
]
EXAMPLES = ["notes", 'add "call the lab about samples"', 'add "line one\\nline two"']
GUIDE = [
    "Read notes before adding one, so you do not repeat what is there.",
    "Quote the text of a note, and write a new line inside it as backslash n.",
]
GRAMMAR = langkit.grammar(
    NAME,
    DESCRIBE,
    VERBS,
    EXAMPLES,
    run_options=langkit.runs(version=True, batch=BATCH, idempotency=True),
    guide=GUIDE,
)

TOKEN = re.compile(r'"((?:[^"\\\n]|\\.)*)"|(\S+)')


class NotASentence(Exception):
    def __init__(self, message: str, at: int, suggest: list[str] | None = None) -> None:
        super().__init__(message)
        self.at = at
        self.suggest = suggest or []


def _unescape(raw: str) -> str:
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), raw)


def _escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )


def _words(q: str) -> list[tuple[str, int, bool, str]]:
    """(text, at, quoted, raw as written)"""
    found = []
    for m in TOKEN.finditer(q):
        if m.group(1) is not None:
            found.append((_unescape(m.group(1)), m.start(1), True, m.group(1)))
        else:
            found.append((m.group(2), m.start(2), False, m.group(2)))
    return found


def parse(q: str) -> tuple[str, str, dict[str, Any]]:
    """(verb, canonical, args)"""
    words = _words(q)
    if not words or words[0][2]:
        raise NotASentence("Start with a verb from the grammar.", 0, EXAMPLES[:2])
    verb, rest = words[0][0].lower(), words[1:]
    if verb == "notes":
        if rest:
            raise NotASentence("notes takes nothing after it.", rest[0][1])
        return verb, "notes", {}
    if verb == "add":
        if len(rest) != 1 or not rest[0][2] or not rest[0][0].strip():
            raise NotASentence(
                'Quote the note: add "text".', rest[0][1] if rest else len(q)
            )
        return verb, f'add "{_escape(rest[0][0])}"', {"body": rest[0][0]}
    raise NotASentence("Start with a verb from the grammar.", words[0][1], EXAMPLES[:2])


def check(q: str) -> dict[str, Any]:
    try:
        _, canonical, _ = parse(q)
    except NotASentence as no:
        return langkit.refused(str(no), no.at, suggest=no.suggest)
    tokens = [
        langkit.token(w[3], w[1], "verb" if i == 0 else "value")
        for i, w in enumerate(_words(q))
    ]
    return langkit.accepted(GRAMMAR, canonical, tokens)


class Runner:
    def __init__(self, store: Store, owner: str) -> None:
        self.store, self.owner = store, owner

    def dry(self, answer: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
        verb, _, args = parse(answer["canonical"])
        if verb == "add":
            if len(args["body"]) > MAX_BODY:
                raise langkit.Refused(
                    200, langkit.refused(f"Use at most {MAX_BODY} characters.", 0)
                )
            return "Add a note.", []
        return "Read.", []

    def execute(self, answer: dict[str, Any]) -> Any:
        verb, _, args = parse(answer["canonical"])
        if verb == "notes":
            return {
                "notes": [
                    {"id": n.note_id, "body": n.body}
                    for n in self.store.notes(self.owner)
                ]
            }
        note = self.store.add_note(self.owner, args["body"])
        return {"id": note.note_id, "characters": len(note.body)}


router = APIRouter(prefix="/styx")


def gateway(request: Request) -> Bearer:
    """The Styx gateway's token for a person, verified; 503 while sign-in is not set up."""
    from reference_app.auth import auth_config

    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Not signed in.",
            {"WWW-Authenticate": "Bearer"},
        )
    cfg = auth_config()
    if cfg is None or not config.GATEWAY_CLIENTS:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The assistant is not set up here."
        )
    return require_bearer("player", cfg, clients=config.GATEWAY_CLIENTS)(request)


mark(
    gateway, "player"
)  # it refuses unless require_bearer passes: count it as a role check


@router.get("/grammar")
def read_grammar() -> dict[str, Any]:
    return GRAMMAR


@router.get("/check")
def read_check(q: str = "") -> dict[str, Any]:
    return check(q)


@router.post("/check")
async def check_body(request: Request) -> JSONResponse:
    # Manual validation keeps malformed input out of framework validation responses.
    headers = {"Cache-Control": "no-store"}
    media = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    body = None
    if media == "application/json" and not request.query_params:
        with suppress(ValueError, RecursionError):
            body = await request.json()
    if not isinstance(body, dict) or set(body) != {"q"} or not isinstance(body["q"], str):
        return JSONResponse(
            langkit.refused("Send a JSON object with one string field q.", 0),
            status_code=400,
            headers=headers,
        )
    return JSONResponse(check(body["q"]), headers=headers)


@router.post("/run")
def run(
    body: Annotated[Any, Body()], caller: Annotated[Bearer, Depends(gateway)]
) -> JSONResponse:
    from reference_app.app import get_store

    store = get_store()
    runner = Runner(store, caller.subject)
    status_code, answer = langkit.run_request(
        body,
        GRAMMAR,
        APP_ID,
        read=check,
        dry=runner.dry,
        execute=runner.execute,
        version=lambda: store.mark(caller.subject),
        seen=langkit.SQLKeys.of_connections(store.connect, "sqlite"),
        person=langkit.Person.of(caller),
        check_first="reference",
    )
    return JSONResponse(jsonable_encoder(answer), status_code=status_code)
