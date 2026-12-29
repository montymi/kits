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
| designkit: tokens, the Tailwind preset, `Button`, `.field`, `Note`, `Section`, daily goal `Sheet` and focus return | `app/frontend` | `test_frontend.py`, and the frontend's own `App.test.tsx` |
| designkit's and coachkit's classes reach the built CSS (Tailwind must read each package) | `tailwind.config.js` | `test_frontend.py` |
| coachkit: a Domain, the day and the daily goal, the plan, a training block and its verdict | `domain.py` (a journal that coaches spelling), `coach.py` (the routes its screens call) | `test_coach.py` |
| coachkit's screens (`DayCard`, `DailyGoalSetting`) fed by those routes | `app/frontend` | the frontend's `App.test.tsx`, `test_frontend.py` |

`contract/fake_idp.py` is the auth service: a local HTTP server that does discovery, the authorize
redirect, PKCE, the token endpoint, a refresh and the JWKS. Offline, deterministic, over the wire.

## Run it

```sh
scripts/template.sh source                  # the kits as they are in this checkout (every pull request)
scripts/template.sh artifacts dist          # the wheels a release just built (the release gate)
scripts/template.sh released authkit 0.3.1  # what was published (the check right after)
```

`artifacts` and `released` also build the app into an image (`app/Dockerfile`: the lock installed
with `--require-hashes`, the candidate wheels copied in, the built frontend beside it) and run the
whole suite a second time against the container, with the app started from the image on the host's
network. A kit can pass every install above and still break in the image an app ships: a write next
to its own files at import (fine as the developer, fatal as the non-root user), a file the image
does not copy. `TEMPLATE_IMAGE=0` skips it (no docker); CI's `gate` job runs `artifacts` on every
pull request, so a packaging or image problem shows before anyone tags.

The backend installs from its hash lock; the frontend (`app/frontend`, Vite, React and Tailwind on
`@montymi/designkit`) is built and its own tests run against the installed kit, and the contract
tests then drive both, served together, over HTTP. The tests do not know how the kits were
installed, which is the point.

- **`source`** is fast and catches API breaks.
- **`artifacts`** installs the wheels a release just built from the app's hash lock
  (`app/backend/requirements.txt`, with the candidate swapped in by `scripts/pin_candidate.py`), as
  an app would. First it checks every file of the kit's source is in the wheel
  (`scripts/check_wheel.py`): a source install sees all of them, so a data file the build left out
  passes every other test and breaks only the apps that install the release. It runs in the release
  workflow before the approval is requested, so you approve only a release that already works in an
  app. For an npm kit (designkit) `scripts/check_tarball.py` checks the same of the tarball: every
  source file shipped, and every `exports` entry points at a file that is in it. A kit with no wheel
  (designkit) leaves the backend on the last releases, and the other way round.
- **`released`** downloads the published wheel, checks it against the release's `SHA256SUMS` and its
  build attestation, and runs the same tests. It cannot stop a release that is already out, so a
  failure is an alarm.

Break-glass: set the repository variable `SKIP_TEMPLATE_GATE` to `true` for one release (a security
fix that cannot wait on a flaky test). The release notes then say the gate was skipped. Unset it.

When a kit is released, bump its line in `app/backend/requirements.in` and run the `uv pip compile`
in that file's header; `artifacts` swaps in the candidate for the kit being released, but the other
kits stay at the last release the lock names.

## Keep it honest

- It is a **necessary** condition for a release, not a proof that every app works: Docs, Zettel and
  Chess use things it does not, and keep their own tests.
- `contract/` is the promises. A pull request that changes a kit and the tests that hold it needs
  the owner's review (`.github/CODEOWNERS`): a test that changes with the code it checks can always pass.
- A test is only worth keeping if breaking the kit fails it. Break a kit on purpose and see:
  logout that does not end the session, an `email` scope, an idempotency key that replays nothing,
  package data left out of a wheel, a built wheel whose logout ends nothing, the kit left out of
  Tailwind's `content`, the tokens import dropped, an `exports` entry pointing at nothing, a
  packaged `Button` that loses its classes, a kit that writes next to its own files at import (only
the image run sees it). Each is caught today.
  The first one found a weak test (the browser's own cookie jar hid the bug). Test in a fresh
  virtualenv: pip does not reinstall a package whose version is already there, so a reused one hides
  a broken wheel.

Not yet exercised: coachkit's push reminder (`coachkit[push]`) and a real browser (the tests read
the built files and the served page, not a rendered one).

## Start a new app

Copy `app/` and rename `reference_app`. The Charon side (DNS, admission, the ids in `app-vars.sh`)
stays in Charon's `scripts/new_app.py`.

### Identity settings

The server checks its registration before serving requests. Set the following on each deployment.

- Set `PUBLIC_URL` and `AUTH_ISSUER` to the exact HTTPS origins. Register the callback
  at `<PUBLIC_URL>/api/auth/callback` and the signed logout endpoint at
  `<PUBLIC_URL>/api/auth/backchannel-logout`.
- Set `AUTH_CLIENT_ID`, `AUTH_PROJECT_ID` and `AUTH_ORG_ID` for this application and tenant.
  The reference app uses a public client with PKCE. Generate `AUTH_STATE_SECRET` from at
  least 32 random bytes encoded as hex.
- Set `GATEWAY_CLIENTS` to a comma-separated list of the gateway client IDs approved for
  this environment. Use different IDs for the browser and gateway.
- Keep cookies secure and host-only. Session writes and browser logout need a matching
  Origin or, if Origin is absent, a same-origin Fetch Metadata header.

For a local stand-in only, use `APP_DEVELOPMENT=1`, `PUBLIC_URL=http://127.0.0.1:8000`
and `APP_DEV_USER=local`. A local provider must also use a loopback origin. Set
`APP_INSECURE_COOKIES=1` only when running that local setup over HTTP.
The contract tests use a local provider and two separate users.

## An app we did not write for the gate

The reference app is built to exercise the kits. `scripts/consumer.sh <dist>` is the other
direction: it clones `montymi/next-template` (its own `main`), puts the candidate `@montymi/authkit`
tarball into `node_modules` only, checks that is what got installed, then runs that app's
typecheck, its plain-Node network tests and its `next build`. It runs in the `gate` job on every
pull request and in the release gate before anyone approves. It catches an API a real app uses
disappearing or changing; a removed check is the kit's own tests' job (the issue-pin and
state-check mutations live in `authkit/web/tests`). Playwright's browser tests are not run.
