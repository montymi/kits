"""Shared request and authenticated-action telemetry. Only fixed operations leave the app."""

import hashlib
import hmac
import logging
import os
import re
import time
from datetime import UTC, datetime
from queue import Full, Queue
from threading import Lock, Thread

import httpx

_log = logging.getLogger(__name__)

# Product actions use an app-scoped HMAC actor. Raw account subjects never leave the service.
_ACTION_QUEUE = Queue(maxsize=256)
_ACTION_LOCK = Lock()
_ACTION_WORKER = None


def actor_id(app_id, subject):
    if not isinstance(subject, str) or not subject:
        return None
    secret = (os.getenv("AUTH_STATE_SECRET") or os.getenv("CFM_AUTH_STATE_SECRET") or "").strip()
    try:
        key = bytes.fromhex(secret)
    except ValueError:
        return None
    if len(key) < 32:
        return None
    digest = hmac.new(
        key, f"mnemosyne-actor-v1\\0{app_id}\\0{subject}".encode(), hashlib.sha256
    ).hexdigest()
    return f"{app_id}:{digest}"


def _deliver_actions():
    while True:
        item = _ACTION_QUEUE.get()
        try:
            response = httpx.post("https://us.i.posthog.com/capture/", json=item, timeout=3)
            response.raise_for_status()
        except httpx.HTTPError:
            _log.warning("PostHog action delivery failed")
        finally:
            _ACTION_QUEUE.task_done()


def record_action(
    app_id, subject, action, effect, *, actor_kind="unknown", channel="unknown", duration_ms=None
):
    global _ACTION_WORKER
    if (
        os.getenv("POSTHOG_ENABLED") != "true"
        or os.getenv("POSTHOG_ENVIRONMENT") != "production"
        or os.getenv("RAILWAY_ENVIRONMENT_NAME", "production") != "production"
    ):
        return
    # These labels are supplied by the authenticated application, never command text.
    actor_kind = actor_kind if actor_kind in ("person", "service") else "unknown"
    channel = channel if channel in ("browser", "gateway", "chat") else "unknown"
    identity = actor_id(app_id, subject)
    if (
        not identity
        or effect not in ("read", "write")
        or not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", str(action))
    ):
        return
    token = os.getenv("POSTHOG_PROJECT_TOKEN", "").strip()
    if not re.fullmatch(r"phc_[a-zA-Z0-9_-]{10,}", token):
        return
    sha = (os.getenv("RAILWAY_GIT_COMMIT_SHA") or os.getenv("APP_RELEASE", "")).lower()
    release = sha if re.fullmatch("[0-9a-f]{7,40}", sha) else "unknown"
    properties = {
        "app_id": app_id,
        "environment": "production",
        "release": release,
        "action": action,
        "effect": effect,
        "actor_kind": actor_kind,
        "channel": channel,
        "$process_person_profile": False,
        "$geoip_disable": True,
    }
    # Optional elapsed time for one action. Anything that is not a plausible whole number of
    # milliseconds is dropped, never an error: telemetry must not affect the request.
    if type(duration_ms) is int and 0 <= duration_ms <= 3_600_000:
        properties["duration_ms"] = duration_ms
    item = {
        "api_key": token,
        "event": "app_action_completed",
        "distinct_id": identity,
        "timestamp": datetime.now(UTC).isoformat(),
        "properties": properties,
    }
    try:
        with _ACTION_LOCK:
            if _ACTION_WORKER is None or not _ACTION_WORKER.is_alive():
                _ACTION_WORKER = Thread(target=_deliver_actions, daemon=True)
                _ACTION_WORKER.start()
        _ACTION_QUEUE.put_nowait(item)
    except Full:
        return


def capture_actions(
    app_id,
    subject,
    status,
    answer,
    *,
    dry=False,
    actor_kind="unknown",
    channel="unknown",
    duration_ms=None,
):
    if (
        dry
        or not isinstance(status, int)
        or status < 200
        or status >= 300
        or not isinstance(answer, dict)
    ):
        return
    rows = answer.get("items")
    if not isinstance(rows, list):
        rows = [answer]
    prefix = app_id + "."
    done = [
        row
        for row in rows
        if isinstance(row, dict)
        and row.get("ok") is True
        and row.get("dry") is not True
        and isinstance(row.get("capability"), str)
        and row["capability"].startswith(prefix)
    ]
    # One elapsed time covers the whole call, so it describes a single action only. A batch
    # records counts without a duration rather than giving each action the batch total.
    duration = duration_ms if len(done) == 1 else None
    for row in done:
        record_action(
            app_id,
            subject,
            row["capability"][len(prefix) :],
            row.get("effect"),
            actor_kind=actor_kind,
            channel=channel,
            duration_ms=duration,
        )


def recorder(app_id, routes):
    token = os.getenv("POSTHOG_PROJECT_TOKEN", "").strip()
    if (
        os.getenv("POSTHOG_ENABLED") != "true"
        or os.getenv("POSTHOG_ENVIRONMENT") != "production"
        or os.getenv("RAILWAY_ENVIRONMENT_NAME", "production") != "production"
        or not re.fullmatch(r"phc_[a-zA-Z0-9_-]{10,}", token)
    ):
        return None
    sha = (os.getenv("RAILWAY_GIT_COMMIT_SHA") or os.getenv("APP_RELEASE", "")).lower()
    release = sha if re.fullmatch("[0-9a-f]{7,40}", sha) else "unknown"
    pending = Queue(maxsize=256)
    lock = Lock()
    worker = None

    def deliver():
        while True:
            item = pending.get()
            try:
                response = httpx.post("https://us.i.posthog.com/capture/", json=item, timeout=3)
                response.raise_for_status()
            except httpx.HTTPError:
                # Never log upstream content, credentials or request data.
                _log.warning("PostHog delivery failed")
            finally:
                pending.task_done()

    def record(method, path, status, started):
        nonlocal worker
        operation = routes.get((method, path))
        if not operation:
            return
        try:
            event = {
                "api_key": token,
                "event": "app_request_completed",
                "distinct_id": "service:" + app_id,
                "timestamp": datetime.now(UTC).isoformat(),
                "properties": {
                    "app_id": app_id,
                    "environment": "production",
                    "release": release,
                    "operation": operation,
                    "http_class": f"{status // 100}xx",
                    "duration_ms": round((time.monotonic() - started) * 1000),
                    "$process_person_profile": False,
                    "$geoip_disable": True,
                },
            }
            # Start after fork. Network delays never block application workers.
            with lock:
                if worker is None or not worker.is_alive():
                    worker = Thread(target=deliver, daemon=True)
                    worker.start()
            pending.put_nowait(event)
        except Full:
            return
        except RuntimeError:
            _log.warning("PostHog capture unavailable")

    return record
