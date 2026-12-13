"""When each practice item comes back, derived only from the learner's attempt log."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo

LADDER_DAYS = (1, 1, 3, 7, 21)
RETIRE_AFTER = 5


@dataclass(frozen=True)
class Attempt:
    item_ref: str
    at: float
    correct: bool
    hinted: bool = False


@dataclass(frozen=True)
class ItemState:
    attempts: int
    solved: bool
    updated_at: float
    streak: int
    due_on: date
    retired: bool

    @property
    def missed_last(self) -> bool:
        return self.streak == 0

    def is_due(self, today: date) -> bool:
        return not self.retired and self.due_on <= today


def zone_named(name: str | None) -> tzinfo:
    if not name:
        return UTC
    try:
        return ZoneInfo(name)
    except (ValueError, KeyError, OSError):
        return UTC


def day_of(stamp: float, zone: tzinfo = UTC) -> date:
    return datetime.fromtimestamp(stamp, zone).date()


def item_state(attempts: list[Attempt], zone: tzinfo = UTC) -> ItemState:
    ordered = sorted(attempts, key=lambda attempt: attempt.at)
    first_by_day: dict[date, Attempt] = {}
    for attempt in ordered:
        first_by_day.setdefault(day_of(attempt.at, zone), attempt)
    streak = 0
    due_on = day_of(ordered[0].at, zone)
    for day, attempt in sorted(first_by_day.items()):
        if not attempt.correct or attempt.hinted:
            streak, due_on = 0, day + timedelta(days=LADDER_DAYS[0])
        elif day >= due_on:
            streak += 1
            due_on = day + timedelta(days=LADDER_DAYS[min(streak, len(LADDER_DAYS) - 1)])
    return ItemState(
        attempts=len(ordered),
        solved=any(attempt.correct for attempt in ordered),
        updated_at=ordered[-1].at,
        streak=streak,
        due_on=due_on,
        retired=streak >= RETIRE_AFTER,
    )


def item_states(attempts: list[Attempt], zone: tzinfo = UTC) -> dict[str, ItemState]:
    by_item: dict[str, list[Attempt]] = {}
    for attempt in attempts:
        by_item.setdefault(attempt.item_ref, []).append(attempt)
    return {item_ref: item_state(group, zone) for item_ref, group in by_item.items()}
