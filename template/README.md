# template

A reference app that uses every kit for real, and a test suite that drives it over HTTP. If a kit
release breaks an app, it breaks **this** first, before any real app does.

```
template/
  app/backend/       the starter: private notes, signed in through charon, with a language for an
                     assistant. Small on purpose. Copy this to start a new app.
  contract/          tests that run the app as a real server beside a real (fake) auth service.
                     Never copied: they are the kits' promises, written as what an app sees.
```

## What the app uses, and the test that holds it

| Kit feature | Where the app uses it | Contract test |
|---|---|---|
| authkit login flow (PKCE, state, nonce, no email scope, public client) | `auth.py` | `test_signin_flow.py` |
| `BrowserSessions`: cookie, hashed token, `/api/auth/*`, `ended`, back-channel logout | `auth.py`, `store.py` (a real SQLite `SessionStore`) | `test_signin_flow.py` |
| `kits.router`: `/.well-known/montymi/kits.json` | `app.py` | `test_kits_json.py` |
| langkit grammar, check, run; a write bound to a version; an idempotency key | `language.py` | `test_language.py` |
| `langkit.conformance` (the contract's own checks) | run over the served grammar | `test_language.py` |
| `unguarded_routes`, `mark` | `language.py`, `test_guards.py` | `test_guards.py` |

`contract/fake_idp.py` is the auth service: a local HTTP server that does discovery, the authorize
redirect, PKCE, the token endpoint, a refresh and the JWKS. Offline, deterministic, over the wire.

## Run it

```sh
scripts/template.sh source        # the kits as they are in this checkout (CI, every pull request)
```

The tests do not know how the kits were installed, which is the point. Two more ways are planned,
with the same tests: the wheels a release just built (before anyone approves it), and the published
release URL with its hash (right after).

## Keep it honest

- It is a **necessary** condition for a release, not a proof that every app works: Docs, Zettel and
  Chess use things it does not, and keep their own tests.
- `contract/` is the promises. A pull request that changes a kit and the tests that hold it needs
  the owner's review (`.github/CODEOWNERS`): a test that changes with the code it checks can always pass.
- A test is only worth keeping if breaking the kit fails it. Break a kit on purpose and see:
  logout that does not end the session, an `email` scope, an idempotency key that replays nothing.
  Each is caught today. The first one found a weak test (the browser's own cookie jar hid the bug).

## Start a new app

Copy `app/` and rename `reference_app`. The Charon side (DNS, admission, the ids in `app-vars.sh`)
stays in Charon's `scripts/new_app.py`.
