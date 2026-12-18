# langkit

The montymi language contract (docs/contracts/language.md) as
plain Python functions. Each app keeps its own parser; langkit shapes what the parser says, so
every app answers `grammar`, `check` and `run` the same way. Standard library only.

| Function | For |
|---|---|
| `Verb`, `grammar(name, describe, verbs, examples, **own)` | `GET grammar`: the shared header, then the app's own keys |
| `token`, `accepted(grammar, canonical, tokens, effect=None)` | `GET check`, a sentence that reads |
| `refused(message, at, tokens, suggest)`, `suggest(word, options)` | `GET check`, a sentence that doesn't |
| `bind(answer, expect, canonical)`, `Refused` | `POST run`: 400 or 409 before anything runs |
| `ran(app_id, answer, result)`, `capability(app_id, verb)` | `POST run`, done |
| `dried(app_id, answer, would, notes, version)`, `note(level, message)` | `POST run` with `dry`: the check before |
| `runs(version=, batch=, atomic=, idempotency=)`, `grammar(…, run_options=runs(…))` | The grammar's `runs`: writes bound to a version, batches, idempotency keys |
| `run_request(body, grammar, app_id, read=, dry=, execute=, version=, atomic=, seen=, person=)` | The whole of `POST run`: one sentence or a batch, dry or not, with every rule of check before, batches and idempotency keys |
| `SQLKeys(run, dialect)` | The keys `run_request` has run and what they answered, in the app's own database, for 24 hours |
| `SeenKeys(ttl=86400)` | The same in memory, for tests: a restart forgets them |

An app gives `run_request` its own pieces, all as the signed-in person: `read` (its parse),
`dry` (every rule the run applies, returning what it would do; raise `Refused` for what it would
refuse), `execute` (the change), `version` and `atomic` (a transaction). langkit does the rest:
binding, the dry run of every item before any runs, the 428/409 on versions, all-or-nothing.
With `runs(idempotency=True)` it also takes `seen` and `person`: `Person.of(bearer)`, from the
authkit `Bearer` the app verified (its issuer and subject; never a value the request carries, and a
plain string is refused). A run with a key and no person (a browser session) is answered 400. It
runs each `idempotency_key` once per person. `seen` is where keys are kept: `SQLKeys(run, dialect)`
in the app's own database (table `SQLKeys.SCHEMA[dialect]`, `sqlite` or `postgres`; `run(sql,
params)` runs one `?`-placeholder statement in the open transaction, `sqlalchemy_run(session)`
makes one from a SQLAlchemy session, or from a function returning the session that holds the
change now; `SQLKeys.of_sqlalchemy(session)` does both and reads the dialect from the session's
database; `SQLKeys.of_connections(connect, dialect)` for a store that opens a connection per
call, each statement committed on its own, which is never in the change's transaction), or `SeenKeys()` in memory, for tests. When the store's
statements run in the change's own transaction (`with_change=True`, the default; the app passes
`atomic`), the claim, the change and the answer commit together, and a second copy of a request
waits for the first and gets its answer. When the change happens elsewhere (`with_change=False`),
the claim commits first: a refusal gives the key back, and a run that stopped after the change
leaves the key held, answered 409 "may already have run" (with `check_first`, the app's read
sentence that shows whether it happened, e.g. `"board"`, named as the way to find out), never run
twice; that mode needs
`runs(version=True)`, since a retry with a *new* key is then stopped only by its stale version.
On Postgres, SQLKeys claims only at READ COMMITTED (it refuses any other level): after waiting on
another request's row, it re-reads that request's committed answer. Every keyed run logs
`langkit_idempotency outcome=<one of OUTCOMES> key_age_s=<n>`.
`examples/inventory.py` is the smallest app built this way.

A sentence's verb is the first word of its canonical form. `refused` also returns today's
top-level `message` and `at` for one release.

Apps install a release by URL with its hash (see the [repository README](../README.md#installing)),
as they do authkit. Package `montymi-langkit`, imported as `langkit`.

## Expose one API operation with FastAPI

`langkit.fastapi` mounts the existing `grammar`, `check`, and `run` protocol with
AuthKit's bearer guard. Install both packages:

```sh
python -m pip install montymi-authkit 'montymi-langkit[fastapi]'  # by release URL, with hashes
```

In your existing FastAPI app, register a function and mount the router:

```python
from typing import Annotated

from pydantic import StringConstraints

from langkit.fastapi import StyxCaller, StyxRouter

ItemSlug = Annotated[str, StringConstraints(pattern=r"^[a-z]{1,40}$")]

styx = StyxRouter(
    "inventory",
    auth=styx_config,  # Your AuthKit AppConfig for this ZITADEL project
    gateway_clients=[gateway_client_id],  # The Charon gateway's allowed OAuth client ID
    name="Inventory",  # Matches language.name in the registry
    describe="Look up the current stock of an item.",
)

@styx.read("stock", examples=["stock apples", "stock pears", "stock oranges"])
def stock(item: ItemSlug, caller: StyxCaller) -> dict:
    """Read stock for an item."""
    return inventory.lookup(item=item, subject=caller.subject)

app.include_router(styx.router)
```

- Supply at least three valid examples across the declared actions and at least one
  per action. The router checks every example before it mounts. Invalid requests give
  agents a worked example to try. Use the function docstring or `about=` for discovery.
- The adapter supports synchronous read functions with `caller: StyxCaller` and up
  to one whitespace-delimited argument. Use `str`, constrained `str`, or a string
  `Literal`. Keep validators deterministic and side-effect free. Use the core LangKit
  functions for custom parsers, writes, and more complex inputs.
- Set the allowed gateway client explicitly. `/styx/run` requires a verified token and
  the configured role (`player` by default). Apply any per-record access rules inside
  your function using `caller.subject`. A handler can report a business refusal with
  `langkit.Refused(status, langkit.refused(message, at))`.
- Add `/styx/grammar`, `/styx/check?q={query}`, and `/styx/run` to the existing registry
  entry and generate the app card and capability pin using `scripts/conformance.py`.
  The router becomes callable through Charon once the app is admitted and allowed by
  policy. Library installation does not register an origin or grant access.

Prefer `POST /styx/check` with `Content-Type: application/json` and a body such as
`{"q":"stock apples"}`. The server returns the same check answer as the legacy GET,
without putting the sentence in the request URL. POST checks are public and never
execute an action. The response uses `Cache-Control: no-store`. Keep request bodies
out of application and proxy logs. Do not retry a private sentence via GET.

To test from a checkout of this repository:

```sh
python -m pip install ./authkit './langkit[fastapi,test]'  # from the repository root
python -m pytest -q langkit/tests
```

`tests/test_fastapi.py` uses a signed test token to exercise discovery, input correction,
and invocation. It verifies that wrong-audience and untrusted-client tokens, a missing
role, and a changed checked request cannot call the handler.
