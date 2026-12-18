"""Expose declared read actions over Charon's existing language protocol."""

import inspect
import re
from collections.abc import Callable, Collection, Sequence
from contextlib import suppress
from dataclasses import dataclass
from functools import cached_property
from typing import Annotated, Any, Literal, get_args, get_origin, get_type_hints

from authkit import PLAYER, AppConfig
from authkit import Bearer as StyxCaller
from authkit.fastapi import require_bearer
from authkit.tokens import KeySource
from fastapi import APIRouter, Body, Depends, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import TypeAdapter, ValidationError

import langkit

__all__ = ["StyxCaller", "StyxRouter"]

MAX_QUERY_CHARS = 512
WORD = re.compile(r"\S+")


@dataclass(frozen=True)
class _Argument:
    name: str
    validator: TypeAdapter


@dataclass(frozen=True)
class _ReadAction:
    verb: langkit.Verb
    examples: tuple[str, ...]
    handler: Callable[..., Any]
    argument: _Argument | None


def _argument(handler: Callable[..., Any]) -> _Argument | None:
    if inspect.iscoroutinefunction(handler) or inspect.isgeneratorfunction(handler):
        raise ValueError("Declare a synchronous read function that returns a result.")
    hints = get_type_hints(handler, include_extras=True)
    params = dict(inspect.signature(handler).parameters)
    caller = params.pop("caller", None)
    if caller is None or hints.get("caller") is not StyxCaller:
        raise ValueError("Declare caller: StyxCaller to receive the verified identity.")
    if len(params) > 1 or any(
        p.kind not in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY) for p in (caller, *params.values())
    ):
        raise ValueError("Declare caller and at most one named string argument.")
    if not params:
        return None
    name, parameter = next(iter(params.items()))
    annotation = hints.get(name)
    base = get_args(annotation)[0] if get_origin(annotation) is Annotated else annotation
    is_string = base is str or (
        get_origin(base) is Literal and all(isinstance(v, str) for v in get_args(base))
    )
    if not is_string or parameter.default is not inspect.Parameter.empty:
        raise ValueError(f"Declare {name} as a required str, constrained str, or string Literal.")
    return _Argument(name, TypeAdapter(annotation))


class StyxRouter:
    """Mount grammar, check and authenticated run for an explicitly declared read API.

    Register reads before mounting ``router``. Paths are relative to ``prefix``. ``name``
    must match the registry's language name. A read takes ``caller: StyxCaller`` and an
    optional single string argument. Include at least three valid examples across the
    grammar, with at least one for each action.
    """

    def __init__(
        self,
        app_id: str,
        *,
        auth: AppConfig,
        gateway_clients: Collection[str],
        name: str,
        describe: str,
        role: str = PLAYER,
        prefix: str = "/styx",
        keys: KeySource | None = None,
    ) -> None:
        if re.fullmatch(r"[a-z][a-z0-9-]{1,30}", app_id) is None:
            raise ValueError("app_id must be a Styx registry ID.")
        if isinstance(gateway_clients, str):
            raise ValueError("Supply gateway_clients as a collection of client IDs.")
        self._app_id = app_id
        self._name = name
        self._describe = describe
        self._prefix = prefix
        self._guard = require_bearer(role, auth, clients=tuple(gateway_clients), keys=keys)
        self._actions: dict[str, _ReadAction] = {}

    def read(
        self,
        verb: str,
        *,
        examples: Sequence[str],
        about: str | None = None,
        services: bool = False,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Register a read; service access is opt-in and still requires gateway policy."""
        if (
            isinstance(examples, str)
            or not examples
            or not all(isinstance(example, str) for example in examples)
        ):
            raise ValueError("Supply one or more example sentences for this action.")
        examples = tuple(examples)

        def register(handler: Callable[..., Any]) -> Callable[..., Any]:
            if "router" in vars(self):
                raise ValueError("Register reads before mounting the Styx router.")
            if verb in self._actions:
                raise ValueError(f"Read action {verb!r} is already registered.")
            description = about if about is not None else inspect.getdoc(handler) or ""
            self._actions[verb] = _ReadAction(
                langkit.Verb(verb, "question", "read", description, services=services),
                examples,
                handler,
                _argument(handler),
            )
            return handler

        return register

    def _check(self, q: str, grammar: dict[str, Any]) -> dict[str, Any]:
        if len(q) > MAX_QUERY_CHARS:
            return langkit.refused(f"Use at most {MAX_QUERY_CHARS} characters.", 0)
        words = list(WORD.finditer(q))
        first = words[0] if words else None
        action = self._actions.get(first[0].lower()) if first else None
        if action is None:
            return langkit.refused(
                "Choose an action from this app's grammar.",
                first.start() if first else 0,
                suggest=grammar["examples"][:3],
            )
        tokens = [langkit.token(first[0], first.start(), "verb")]
        if len(words) != (2 if action.argument else 1):
            return langkit.refused(
                "Use the action as shown in its examples.", len(q), tokens, action.examples
            )
        canonical = action.verb.word
        if action.argument:
            word = words[1]
            tokens.append(langkit.token(word[0], word.start(), "value"))
            try:
                value = action.argument.validator.validate_python(word[0], strict=True)
            except ValidationError:
                value = None
            if not isinstance(value, str) or value != word[0]:
                return langkit.refused(
                    f"'{action.argument.name}' is invalid. Try an example.",
                    word.start(),
                    tokens,
                    action.examples,
                )
            canonical += f" {value}"
        return langkit.accepted(grammar, canonical, tokens)

    @cached_property
    def router(self) -> APIRouter:
        grammar = langkit.grammar(
            self._name,
            self._describe,
            [action.verb for action in self._actions.values()],
            [example for action in self._actions.values() for example in action.examples],
            run_options=langkit.runs(),
        )
        for action in self._actions.values():
            for example in action.examples:
                answer = self._check(example, grammar)
                if not answer["ok"] or answer["verb"] != action.verb.word:
                    raise ValueError(f"Invalid example for {action.verb.word!r}: {example!r}")

        router = APIRouter(prefix=self._prefix)
        guard = self._guard

        @router.get("/grammar")
        def describe() -> dict[str, Any]:
            return grammar

        @router.get("/check")
        def check(q: str = "") -> dict[str, Any]:
            return self._check(q, grammar)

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
        def run(body: Annotated[Any, Body()], caller: Annotated[StyxCaller, Depends(guard)]):
            def execute(answer: dict[str, Any]) -> Any:
                action = self._actions[answer["verb"]]
                kwargs = {}
                if action.argument:
                    kwargs[action.argument.name] = answer["canonical"].split(" ", 1)[1]
                return action.handler(caller=caller, **kwargs)

            try:
                status, result = langkit.run_request(
                    body,
                    grammar,
                    self._app_id,
                    read=check,
                    dry=lambda answer: (self._actions[answer["verb"]].verb.about, []),
                    execute=execute,
                )
            except langkit.Refused as error:
                status, result = error.status, error.answer
            return JSONResponse(jsonable_encoder(result), status_code=status)

        return router
