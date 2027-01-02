"""The existing event contract, exercised through the shared implementation."""

from queue import Queue
from types import SimpleNamespace

import httpx
import pytest

from observationkit import capture


@pytest.fixture
def configured(monkeypatch):
    for key, value in {
        "POSTHOG_ENABLED": "true",
        "POSTHOG_ENVIRONMENT": "production",
        "RAILWAY_ENVIRONMENT_NAME": "production",
        "AUTH_STATE_SECRET": "ab" * 32,
        "POSTHOG_PROJECT_TOKEN": "phc_testonly0000000",
        "APP_RELEASE": "0123456789abcdef",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("RAILWAY_GIT_COMMIT_SHA", raising=False)


@pytest.fixture
def action_queue(monkeypatch, configured):
    pending = Queue(maxsize=256)
    monkeypatch.setattr(capture, "_ACTION_QUEUE", pending)
    monkeypatch.setattr(capture, "_ACTION_WORKER", SimpleNamespace(is_alive=lambda: True))
    return pending


@pytest.mark.parametrize(
    "setting",
    ["POSTHOG_ENABLED", "POSTHOG_ENVIRONMENT", "RAILWAY_ENVIRONMENT_NAME", "POSTHOG_PROJECT_TOKEN"],
)
def test_unconfigured_or_nonproduction_capture_stays_disabled(monkeypatch, setting, action_queue):
    monkeypatch.setenv(setting, "disabled")
    assert capture.recorder("sesh", {("POST", "/styx/run"): "language_run"}) is None
    capture.record_action("sesh", "private-account", "watch", "read")
    assert action_queue.empty()


def test_actor_id_preserves_the_existing_namespace(monkeypatch, configured):
    # This is the deployed namespace, including the literal backslash-zero delimiters.
    import hashlib
    import hmac

    expected = hmac.new(
        bytes.fromhex("ab" * 32), b"mnemosyne-actor-v1\\0sesh\\0private-account", hashlib.sha256
    ).hexdigest()
    assert capture.actor_id("sesh", "private-account") == "sesh:" + expected
    assert capture.actor_id("manager", "private-account") != "sesh:" + expected
    monkeypatch.delenv("AUTH_STATE_SECRET")
    monkeypatch.setenv("CFM_AUTH_STATE_SECRET", "ab" * 32)
    assert capture.actor_id("sesh", "private-account") == "sesh:" + expected
    monkeypatch.setenv("CFM_AUTH_STATE_SECRET", "not-hex")
    assert capture.actor_id("sesh", "private-account") is None


def test_actions_keep_only_fixed_labels(action_queue):
    capture.record_action(
        "sesh", "private-account", "watch", "read", actor_kind="service", channel="gateway"
    )
    item = action_queue.get_nowait()
    assert item["event"] == "app_action_completed"
    props = item["properties"]
    assert props["actor_kind"] == "service" and props["channel"] == "gateway"
    assert props["action"] == "watch" and props["effect"] == "read"
    assert "private-account" not in str(item)
    capture.record_action(
        "sesh",
        "private-account",
        "watch",
        "read",
        actor_kind="private-class",
        channel="private-channel",
    )
    item = action_queue.get_nowait()
    assert item["properties"]["actor_kind"] == "unknown"
    assert item["properties"]["channel"] == "unknown"
    assert "private-" not in str(item)


def test_capture_records_only_successful_live_application_operations(action_queue):
    answer = {
        "items": [
            {"ok": True, "capability": "sesh.watch", "effect": "read"},
            {"ok": False, "capability": "sesh.claim", "effect": "write"},
            {"ok": True, "dry": True, "capability": "sesh.claim", "effect": "write"},
            {"ok": True, "capability": "other.claim", "effect": "write"},
            {"ok": True, "capability": "sesh.private content", "effect": "write"},
        ]
    }
    capture.capture_actions(
        "sesh", "private-account", 200, answer, actor_kind="person", channel="browser"
    )
    assert action_queue.get_nowait()["properties"]["action"] == "watch"
    capture.capture_actions("sesh", "private-account", 200, answer, dry=True)
    capture.capture_actions("sesh", "private-account", 500, answer)
    assert action_queue.empty()


def test_full_action_queue_drops_without_blocking(action_queue):
    for _ in range(action_queue.maxsize):
        action_queue.put_nowait({})
    capture.record_action("sesh", "private-account", "watch", "read")
    assert action_queue.qsize() == 256


def test_request_events_keep_fixed_operations_and_no_payload(monkeypatch, configured):
    received = Queue()

    def intercepted(url, **kw):
        assert url == "https://us.i.posthog.com/capture/" and kw["timeout"] == 3
        received.put(kw["json"])
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "post", intercepted)
    record = capture.recorder("sesh", {("POST", "/styx/run"): "language_run"})
    record("GET", "/private-account", 200, capture.time.monotonic())
    assert received.empty()
    record("POST", "/styx/run", 202, capture.time.monotonic())
    item = received.get(timeout=2)
    assert item["distinct_id"] == "service:sesh"
    assert item["event"] == "app_request_completed"
    assert item["properties"]["http_class"] == "2xx"
    assert set(item["properties"]) == {
        "app_id",
        "environment",
        "release",
        "operation",
        "http_class",
        "duration_ms",
        "$process_person_profile",
        "$geoip_disable",
    }
    assert "private" not in str(item)


def test_single_action_records_a_bounded_duration(action_queue):
    one = {"items": [{"ok": True, "capability": "sesh.watch", "effect": "read"}]}
    capture.capture_actions("sesh", "private-account", 200, one, duration_ms=42)
    assert action_queue.get_nowait()["properties"]["duration_ms"] == 42
    capture.capture_actions(
        "sesh",
        "private-account",
        200,
        {"ok": True, "capability": "sesh.watch", "effect": "read"},
        duration_ms=0,
    )
    assert action_queue.get_nowait()["properties"]["duration_ms"] == 0
    capture.capture_actions("sesh", "private-account", 200, one)
    assert "duration_ms" not in action_queue.get_nowait()["properties"]


@pytest.mark.parametrize("bad", [-1, 3_600_001, 1.5, True, "12", float("nan"), None])
def test_implausible_durations_are_dropped_not_raised(action_queue, bad):
    capture.record_action("sesh", "private-account", "watch", "read", duration_ms=bad)
    item = action_queue.get_nowait()
    assert "duration_ms" not in item["properties"]
    assert item["properties"]["action"] == "watch"


def test_a_batch_never_gives_each_action_the_batch_total(action_queue):
    batch = {
        "items": [
            {"ok": True, "capability": "sesh.watch", "effect": "read"},
            {"ok": True, "capability": "sesh.tasks", "effect": "read"},
        ]
    }
    capture.capture_actions("sesh", "private-account", 200, batch, duration_ms=900)
    first, second = action_queue.get_nowait(), action_queue.get_nowait()
    assert {first["properties"]["action"], second["properties"]["action"]} == {"watch", "tasks"}
    assert "duration_ms" not in first["properties"] and "duration_ms" not in second["properties"]
