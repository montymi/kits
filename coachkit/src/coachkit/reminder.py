"""The daily reminder: one push a day, at the minute the learner chose, never in their quiet
hours, naming what today actually holds -- and none on a day whose goal is already met.

Opt-in only: a reminder exists once the learner turns it on, which subscribes their browser
(Web Push) and keeps the subscription in the coach's store. :func:`run_once` sends what is due;
a day is claimed in the database before its push goes, so two workers never send the same day
twice. The app supplies the words (``message``, from its own plan for the day) and the key.

The push goes only to the browsers' own push services (:data:`PUSH_HOSTS`): the endpoint comes
from the browser, and an address of the learner's choosing would make this server post to it.

Needs httpx and anyio besides the push extra (coachkit.push).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from datetime import date, datetime
from typing import Any
from urllib.parse import urlsplit

import anyio
import httpx

from coachkit.push import TTL_S, Vapid, encrypt
from coachkit.spacing import zone_named
from coachkit.store import CoachStore, Reminder

logger = logging.getLogger(__name__)

# What today holds for one learner (their user id and time zone), and what to say about it:
# a dict of title, body and url, or None for nothing to say (the day's goal is met).
PlanFor = Callable[[str, str], dict[str, Any]]
Message = Callable[[dict[str, Any]], dict[str, str] | None]

TICK_S = 60
MINUTES_A_DAY = 24 * 60
# The push services of Chrome/Edge/Android, Firefox, Windows and Safari/iOS.
PUSH_HOSTS = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    ".push.services.mozilla.com",
    ".notify.windows.com",
    "web.push.apple.com",
    ".push.apple.com",
)


def push_endpoint_allowed(endpoint: str) -> bool:
    """Whether ``endpoint`` is a browser push service's https address."""
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(
        host == allowed or (allowed.startswith(".") and host.endswith(allowed))
        for allowed in PUSH_HOSTS
    )


def in_quiet(minute: int, quiet_from: int | None, quiet_to: int | None) -> bool:
    """Whether ``minute`` of the day falls in the quiet hours, which may wrap past midnight."""
    if quiet_from is None or quiet_to is None or quiet_from == quiet_to:
        return False
    if quiet_from < quiet_to:
        return quiet_from <= minute < quiet_to
    return minute >= quiet_from or minute < quiet_to


def due_on(reminder: Reminder, local: datetime) -> date | None:
    """The day a reminder is due for at ``local`` (the learner's own time), or None: due once
    the chosen minute has come, unless today's is sent or it is quiet. A minute chosen inside
    the quiet hours waits for them to end."""
    today = local.date()
    minute = local.hour * 60 + local.minute
    if reminder.last_sent_on == today.isoformat() or minute < reminder.at_minute:
        return None
    if in_quiet(minute, reminder.quiet_from, reminder.quiet_to):
        return None
    return today


def send(reminder: Reminder, payload: dict[str, str], key: Vapid) -> int:
    """Push ``payload`` to the reminder's browser; the push service's status code."""
    if not push_endpoint_allowed(reminder.endpoint):
        return 400
    body = encrypt(json.dumps(payload).encode(), reminder.p256dh, reminder.auth)
    response = httpx.post(
        reminder.endpoint,
        content=body,
        headers={
            **key.headers(reminder.endpoint),
            "TTL": str(TTL_S),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "Urgency": "normal",
        },
        timeout=10,
    )
    return response.status_code


def run_once(
    store: CoachStore,
    key: Vapid,
    plan_for: PlanFor,
    message: Message,
    now: float | None = None,
) -> int:
    """Send every reminder due now; how many went."""
    stamp = time.time() if now is None else now
    sent = 0
    for reminder in store.reminders():
        local = datetime.fromtimestamp(stamp, zone_named(reminder.tz))
        today = due_on(reminder, local)
        if today is None or not store.claim_reminder(reminder.user_id, today.isoformat()):
            continue
        try:
            payload = message(plan_for(reminder.user_id, reminder.tz))
            if payload is None:
                continue  # the goal is met: the day is claimed, and nothing is said
            status = send(reminder, payload, key)
        except Exception:
            logger.exception("reminder_failed", extra={"user_id": reminder.user_id})
            continue
        if status in (404, 410):
            # The browser unsubscribed or the subscription expired: it will never arrive.
            store.clear_reminder(reminder.user_id)
            logger.info("reminder_gone", extra={"user_id": reminder.user_id, "status": status})
        elif status >= 400:
            logger.warning(
                "reminder_refused", extra={"user_id": reminder.user_id, "status": status}
            )
        else:
            sent += 1
    return sent


async def reminder_loop(tick: Callable[[], int]) -> None:
    """Once a minute, run ``tick`` (a :func:`run_once` with the app's pieces) off the event
    loop."""
    while True:
        try:
            await anyio.to_thread.run_sync(tick)
        except Exception:
            logger.exception("reminder_tick_failed")
        await asyncio.sleep(TICK_S)
