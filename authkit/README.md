# authkit

Package `montymi-authkit`, imported as `authkit`. A TypeScript half (`@montymi/authkit`, in [web/](web/)) is released with it, under the same version. Install a release by URL with its hash (see the
[repository README](../README.md#installing)).

How every app signs people in through the central auth service (Zitadel). The only way an
app authenticates: it gets an opaque subject and this app's roles — never an email — and
refuses anyone without a role here.

## Use in an app

```python
from authkit import AppConfig, discover, start_login, finish_login, renew, logout_notice
from authkit import NotPermitted, SignInFailed, PLAYER, RENEW_AFTER_S

cfg = AppConfig(
    app="chess",
    provider=discover("https://auth.example.com"),
    client_id=os.environ["AUTH_CLIENT_ID"],
    client_secret=os.environ["AUTH_CLIENT_SECRET"],
    redirect_uri=f"{PUBLIC_URL}/api/auth/callback",
    project_id=os.environ["AUTH_PROJECT_ID"],
    org_id=os.environ["AUTH_ORG_ID"],  # the `players` org: its sign-in page, and only its people
    google_sub=True,  # migration only: Identity.google_sub links a player's pre-Charon account
    state_secret=bytes.fromhex(os.environ["AUTH_STATE_SECRET"]),  # 32+ random bytes
)
```

### A public client (a member's published app)

When Charon publishes a member's app, it gives the app a **public** client: a client id and no
secret (code flow with PKCE, redirects on the app's own origin). Say so with
`token_auth="none"` and an empty `client_secret`; the token endpoint then gets the client id
alone, and PKCE, which every sign-in uses, binds the code to the browser that started it. The
rest is the same, renewal included. The four values are on the publisher's page in Charon
(`/publisher`):

```python
cfg = AppConfig(
    app="birds",
    provider=discover(os.environ["AUTH_ISSUER"]),
    client_id=os.environ["AUTH_CLIENT_ID"],
    client_secret="",
    token_auth="none",
    redirect_uri=f"{PUBLIC_URL}/api/auth/callback",
    project_id=os.environ["AUTH_PROJECT_ID"],
    org_id=os.environ["AUTH_ORG_ID"],
    state_secret=bytes.fromhex(os.environ["AUTH_STATE_SECRET"]),
)
```

A secret with `token_auth="none"`, or no secret with `basic` or `post`, is a `ConfigError`.

### An admitted app: its ids from Charon

An app the owner admits (`propose_admit`) needn't be given its ids at all. Charon serves them,
signed with its catalog key, at `<charon>/.well-known/montymi/apps/<id>/signin`, and
`authkit.network.signin` reads them and checks them as the gateway checks the catalog. The app
pins only the network key, which is public:

```python
from authkit import network

found = network.signin(
    "gym",                                   # the app's id in the catalog (its card's id)
    PUBLIC_URL,                              # the document must name this address
    os.environ["AUTH_NETWORK_KEY"],          # ed25519:…, never taken from Charon
)
cfg = AppConfig(
    app="gymini",
    provider=discover(found.issuer),
    client_id=found.client_id,
    client_secret="",
    token_auth="none",
    redirect_uri=f"{PUBLIC_URL}/api/auth/callback",
    project_id=found.project_id,
    org_id=found.org_id,
    state_secret=bytes.fromhex(os.environ["AUTH_STATE_SECRET"]),
)
```

Before the app is admitted, and whenever anything fails to check out, `signin` raises
`ConfigError`: keep sign-in closed and try again later (a minute is plenty). Once admitted, the
app signs people in on its next try, with no redeploy.

| Route | Does |
|---|---|
| `GET /api/auth/start` | `start_login(cfg, return_to)`; set `cookie` as an HttpOnly, SameSite=Lax login cookie (10 min); redirect to `url`. |
| `GET /api/auth/callback` | `finish_login(cfg, cookie=…, code=…, state=…, error=…)`; on success start the app's own session holding `identity.subject`, `roles`, `session_id`, `refresh_token`; on `SignInFailed` (incl. `NotPermitted`) clear the cookie and redirect to the failure page. |
| every request | if the session is older than `RENEW_AFTER_S`, `renew(cfg, identity)`; before a write, always. On `Unavailable` answer 503 and keep the session; on any other `SignInFailed` end it. |
| MCP connector token refresh | `confirm_access(cfg, subject, stored_refresh_token)`; store the rotated `refresh_token` it returns (one renewal per person at a time); on `Unavailable` refuse this refresh and keep the tokens; on any other `SignInFailed` revoke the connector's tokens. |
| `POST /api/auth/backchannel-logout` | `logout_notice(cfg, form["logout_token"])`; end sessions matching `session_id` (or all of `subject`); 200. `SignInFailed` → 400. |

### The five routes, written once (`authkit.sessions`)

A FastAPI app need not write the table above. `BrowserSessions` is those routes, the cookie, the
hashed-token session and the renewal, for any store with four methods (`web_session`,
`start_web_session`, `renew_web_session`, `end_web_sessions`; see `SessionStore`):

```python
from authkit.sessions import BrowserSessions

sessions = BrowserSessions(app="docs", config=auth_config, store=get_store,
                           secure_cookies=True, dev_subject=lambda: None)
app.include_router(sessions.router)                       # /api/auth/{me,start,callback,...}
Reader = Annotated[str, Depends(sessions.current)]        # 401 without a session
MaybeReader = Annotated[str | None, Depends(sessions.optional)]   # None for a guest
```

`current` counts as a role check for `unguarded_routes`. Cookies are named `<app>_session` and
`<app>_login`. Needs the `fastapi` extra (it brings `python-multipart` for the logout notice).

### SQLite browser handles (`authkit.sqlite_sessions`)

`Sessions` provides the persisted browser handles used by Observation and Ariadne. Install
the `fastapi` extra and keep each app's existing private SQLite path shared by all its workers:

```python
from pathlib import Path
from authkit.sqlite_sessions import RECHECK_S, TTL_S, Sessions

sessions = Sessions(Path("/private/browser-sessions.sqlite3"))
token = sessions.start(cfg, identity)
subject = sessions.subject(cfg, token, "admin")  # None means sign in again
sessions.logout(token)
sessions.end(notice)  # a verified AuthKit back-channel logout notice
```

The app continues to own its routes and cookies. Handles have an eight-hour absolute lifetime
(`TTL_S`); renewal rechecks the requested role after 60 seconds (`RECHECK_S`). Workers coordinate
renewal through a 30-second SQLite lease without holding a database lock across the HTTP call.
A concurrent request receives HTTP 503 while renewal is active; a stale lease ends the session.
Logout may delete the row during renewal, and a late renewal cannot recreate it.

Call `sessions.profile(cfg, token, role)` for the same revalidation plus the display seal,
or `None` if the handle is no longer valid. A renewal with no valid seal retains the last valid
one for that handle; a newly signed-in handle starts with only its own verified claim.
The additive `browser_session_seals` table leaves the original seven-column table intact.
Existing sessions without a seal acquire it at their next successful provider renewal.

### Upgrading to 0.8.0

`BrowserSessions` asks the auth service for the person's roles before **every** write (any method
but `GET`, `HEAD` and `OPTIONS`), so a removed role stops the next write. It used to rely on roles
up to 60 seconds old. Reads are unchanged: 15 minutes, `role_age_s` if shorter, 60 seconds for
roles above player. No setting, store or schema changes. What to expect:

- **A write takes one more call to the auth service.** Requests from one session are checked one at
  a time, and those that wait share a check that began after they arrived.
- **A write is refused with a 503 while the auth service doesn't answer.** The session is kept, and
  so it is when a read is due a check. Both used to end the session. Show the person that nothing
  was changed and let them try again. `signed_in` raises this `HTTPException` too, `/me` included.
- **`renew` and `confirm_access` raise `Unavailable` when there was no answer.** It is a
  `SignInFailed`, so code that only knows that one still fails closed. Catch it first to keep a
  session or a connector's tokens through an outage.
- **Workers still need one shared store.** A worker refused because another one just used the
  refresh token takes the new token from the store and asks again.

`authkit.sqlite_sessions` is unchanged: it is not told whether a request writes, and keeps its
60-second check. An app with its own session code is unchanged too. The web package shares the
release version; it is unchanged.

### Upgrading to 0.7.0

The `<profile-seal>` element that `profile_seal_js()` serves offers the member's TVs when its button is
held and one is on, and a chosen TV follows them (designkit's README says how). An app with a
Content-Security-Policy adds `https://edge.montymi.com` to `connect-src`; without it a hold goes
straight to the dial, as before. The web package shares the release version; it is unchanged.

### Upgrading to 0.6.0

`Identity.seal` and `seal` in `BrowserSessions`' `/api/auth/me` (see "The member's seal"). Nothing to
change: no store, scope or setting. The web package shares the release version; it is unchanged.

### Upgrading to 0.5.1

Apps with the copied `browser_sessions.py` module can replace its imports with
`from authkit.sqlite_sessions import Sessions, TTL_S` and delete the local copy. Tests that patch
the module's clock or renewal function can use `from authkit import sqlite_sessions as browser_sessions`.
Keep the database path, registration and state secret unchanged: the table schema, opaque token
format, credential context and persisted row representation are preserved, so existing sessions
remain readable without a database migration. The package tests include a persisted row produced
by the original implementation and identify its immutable source revision.

`authkit.sessions.BrowserSessions` continues to support its existing `SessionStore` integration.
This release adds the SQLite API without changing that adapter, dependencies or proof profiles.
The web package shares the release version; its implementation is unchanged.

### Upgrading to 0.5.0

The optional `authkit.proofs` adapter verifies serialized CryptoKit evidence and
returns its exact payload bytes. Install the separately released `montymi-cryptokit`
wheel with its release checksum when enabling this adapter; existing OIDC and
session callers do not need it. A missing verifier or invalid proof raises
`NotPermitted`.

Supply the trusted key pair, epoch and expected operation purpose independently of
the incoming envelope. Apply the application's existing authority, audience, expiry
and replay rules after verification. A verified proof alone grants no permission.
The [CryptoKit transport and release contract](../cryptokit/README.md) defines the
experimental profile and conformance evidence. This release does not activate the
profile on existing sign-in or protected execution routes.

### Upgrading to 0.4.1

In Python, `BrowserSessions` checks the registration on each request and rechecks roles
at 60 seconds for writes and elevated roles. Player reads keep a 15-minute ceiling.
For sensitive reads, pass `role_age_s=60` or a shorter positive interval. Share one
session store across workers. Its renewal must update only a live row. Return `None`
from the configuration getter when a signed registration expires or is withdrawn.

Before rollout, check that each gateway client ID is distinct from the browser client.
Use exact string IDs, a byte string for the state secret and a registered callback URL.
For an issuer without organizations, omit `org_id` or use the empty string.
An explicit token organization must match the configured organization.

### Say which kits run (`authkit.kits`)

`authkit.evidence.runtime_report` extends `kits.document(runtime=report)` with selected
effective login/role/logout settings, immutable secret **version references**, the exact
revision and installed/vendored package digest. It accepts `AppConfig` plus explicit public
access settings, never an environment dump or secret values. Existing `document()` and its
public route retain format 1. Runtime reports are application claims, not admission authority.

The shared digest rules in `authkit.digests` cover every package file, including bytecode,
with bounded tree sizes and no symlinks. Observe the same immutable image before executing
candidate code. Charon's independent operator verifier compares provider observations,
reviewed settings and CI evidence; only that operator writes receipts read-only to Hades.
See the [shared promotion contract](../scripts/promotion.md).

Hades reads `/.well-known/montymi/kits.json` from every app and checks it against the network's
floor (see the `kits` contract in Charon). `app.include_router(authkit.kits.router)` serves it,
public, from what is installed: `{"montymi": 1, "kits": {"authkit": "0.3.1", ...}}`. List the path
among the public paths in the app's `unguarded_routes` test.

Guard routes with `authkit.fastapi.require(PLAYER, current_identity)`, and add to the app's
tests:

```python
from authkit.fastapi import unguarded_routes
assert unguarded_routes(app, PUBLIC_PATHS) == []
```

For API calls from Charon, use `authkit.fastapi.require_bearer` with the app's
ZITADEL project and an explicit list of trusted gateway OAuth client IDs. This verifies
the app-specific audience and required role and supplies the caller's subject to the
handler. LangKit's FastAPI router uses the same guard when mounting a declared read action.

In every deployment, load gateway client IDs from that environment. The allowlist must
be a collection of individual IDs, never a bare string, a wildcard or the browser client.
Configure the application's own issuer, project and organization. An explicit resource owner
on an exchanged token must agree with that organization. Some exchanges omit this claim.
They still require an exact project audience and a role in that project.

The reference app validates these settings before startup, keeps cookies secure and
host-only, verifies the origin of browser writes and logout, and limits the test user
to explicit local development. Copy these deployment checks along with the session routes.

## The member's seal
`Identity.seal` is the icon the member drew on Styx, as `{"form", "colour", "mark"}`, or `None`.
It comes in the verified ID token at sign-in and at each renewal; there is no scope to ask for.
`BrowserSessions` keeps it beside the session and `/api/auth/me` returns it as `seal` when there is
one, with nothing for the app's store to add. Give that to designkit's `<ProfileSeal seal={...} />`,
which draws a person mark without it. An app with no npm build serves `authkit.seal.profile_seal_js()`
as a module and writes `<profile-seal me="/api/auth/me">`. A seal changed on Styx shows here after the next renewal that
`/me` makes, or the next sign-in.

## Linking accounts from before Charon
With `google_sub=True`, `Identity.google_sub` is the player's Google `sub`, read from the
verified ID token. An app keys its accounts by Charon's `subject`; on a subject's first sign-in
it may look up the old account whose Google credential has this `sub` and bind the two, once.
Enforce that once in the database: unique on the Charon subject and unique on the old account.
Turn it off (and drop the old credentials) when every account is linked or abandoned.

## Where Zitadel lives
Only `authkit/zitadel.py` names Zitadel (its scopes and claims); a test fails if any other
module does. Moving to another identity provider means replacing that one module.

## Guarantees (each has a test)
- PKCE (S256), `state` and `nonce` checked; the login cookie is signed per app and expires.
- A public client (`token_auth="none"`) sends its client id and never a secret or an
  `Authorization` header; only it may have no secret.
- ID tokens: RS256 only, issuer, audience, `azp` when several audiences, expiry, nonce.
- With `org_id` set, the sign-in names that organization, and a token for anyone from
  another organization is refused.
- Roles come only from this app's project claim; unknown role names are ignored; no role →
  `NotPermitted`. `admin` includes `player`.
- Renewal re-reads roles and fails closed: refused refresh, no ID token, another subject.
- Logout tokens: the logout event, no nonce, a subject or session, at most 5 minutes old.
- `safe_return_to` allows only a path on this site.

## Develop

```
python3 -m venv .venv && .venv/bin/pip install -e '.[test]'
.venv/bin/pytest -q && .venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests
```

The roles claim, the scopes and refresh returning a fresh ID token were confirmed against
the live Zitadel on 2026-11-13. One `# VERIFY` remains: that Google honours
`prompt=select_account` when Zitadel passes it on.
