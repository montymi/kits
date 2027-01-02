# ObservationKit

`montymi-observationkit` is the shared implementation of Montymi's bounded request and
authenticated-action telemetry. Apps install its release wheel by URL and SHA-256, then supply
their own fixed route maps. They do not copy `observation_events.py` or generate telemetry code.

The library preserves the existing `app_request_completed` and `app_action_completed` events,
the production-only switch, bounded queues, delayed worker startup, and privacy fields. Only
the application's fixed operation names, response class and duration are recorded for requests;
request bodies, authorization headers, query strings and raw paths are not sent. Action events
use the existing app-scoped actor identifier and accept the bounded `actor_kind` and `channel`
labels introduced by Sesh. Unclassified callers remain `unknown`.

## Usage

ASGI / FastAPI:

```python
from observationkit.asgi import instrument

instrument(app, "manager", {
    ("POST", "/api/language/run"): "language_run",
    ("GET", "/api/career"): "career_read",
})
```

Flask uses the same signature from `observationkit.flask`. Django keeps only its app-specific
configuration in a small module such as `sesh/telemetry.py`:

```python
from functools import partial
from observationkit.django import middleware as observe

middleware = partial(observe, app_id="sesh", routes={
    ("POST", "/styx/run"): "language_run",
    ("GET", "/clerk/tasks/"): "tasks_read",
})
```

Use `sesh.telemetry.middleware` in Django's `MIDDLEWARE`. The package contains the middleware
implementation; the app contains only its route configuration.

Successful authenticated language responses can retain their existing call:

```python
from observationkit import capture_actions

capture_actions("sesh", subject, status, answer, dry=dry,
                actor_kind="service", channel="gateway")
```

`record_action`, `capture_actions`, `actor_id` and `recorder` are available both at the package
root and in `observationkit.capture`. Classification is supplied by authenticated application
context. The library does not infer a person or service from command content.

## Runtime settings

The existing environment contract is unchanged: `POSTHOG_ENABLED=true`,
`POSTHOG_ENVIRONMENT=production`, a production `RAILWAY_ENVIRONMENT_NAME`, and
`POSTHOG_PROJECT_TOKEN` enable capture. `RAILWAY_GIT_COMMIT_SHA` or `APP_RELEASE` names a release.
Action identifiers retain the `AUTH_STATE_SECRET` then `CFM_AUTH_STATE_SECRET` fallback and
the deployed namespace bytes. Changing this package does not rotate actor identifiers.

Each queue remains bounded to 256 events. A full queue drops telemetry instead of blocking an
application request. Delivery uses a three-second timeout. Telemetry is best effort and does
not establish execution, audit completeness, or authorization.

## Source and verification

This package consolidates code owned by this project: the request recorder and framework
adapters from `montymi/mnemosyne` at `af475c53c267e58678c6eab064c52567604838dd`, the deployed
action recorder shared by all eight consumers, and the classification extension in
`montymi/sesh` at `cb982e661699e5904021453df2a1bd69dc3ceb6e`. The request and actor namespace
behavior is preserved; no generated copy becomes a second runtime source of truth.

`bash observationkit/ci/conformance.sh DIST OUTPUT` installs the exact wheel into a fresh
environment, verifies its installed modules against the archive, then drives FastAPI, Django
and Flask over their test clients. CI runs it at the Python floor and the current runtime.
The existing protected release workflow runs it before approval and again against the
published, hash- and attestation-verified wheel. These tests do not send real telemetry.
