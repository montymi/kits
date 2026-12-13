"""Habits the coach asks about in the moment, kept as a plain record of answers.

The domain names its habits (a chess app: the steps of its routine); each answer is an attempt
under ``<domain>:habit:<kind>``, so the day leaves them out of its steps."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from coachkit.spacing import Attempt
from coachkit.store import CoachStore

# The latest answers a habit is judged on now: the routine drops a step once these are right.
RECENT = 20


def habit_prefix(domain_id: str, kind: str) -> str:
    return f"{domain_id}:habit:{kind}"


def record_habit(
    store: CoachStore, learner: str, domain_id: str, kind: str, correct: bool, ref: str = ""
) -> None:
    item = habit_prefix(domain_id, kind) + (f":{ref}" if ref else "")
    store.record_attempt(learner, item, correct=correct)


def summary(attempts: list[Attempt]) -> dict[str, int]:
    streak = 0
    for attempt in reversed(attempts):
        if not attempt.correct:
            break
        streak += 1
    recent = attempts[-RECENT:]
    return {
        "asked": len(attempts),
        "right": sum(1 for attempt in attempts if attempt.correct),
        "streak": streak,
        "recent_asked": len(recent),
        "recent_right": sum(1 for attempt in recent if attempt.correct),
    }


def habits(store: CoachStore, learner: str, domain_id: str, kinds: Iterable[str]) -> dict[str, Any]:
    return {kind: summary(store.attempts(learner, habit_prefix(domain_id, kind))) for kind in kinds}
