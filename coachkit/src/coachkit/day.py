"""The learner's day: steps done toward a daily goal, and the streak of days the goal was met.

A step is something finished: an item tried, a lesson played, a performance (a game, a
conversation) played to its end. Steps are read from what is already kept -- attempts and
performances -- so nothing new is recorded for them. Days are the learner's own, in their
time zone.

The streak forgives one missed day a week (Monday to Sunday): a habit, not a chain that one
busy weekend breaks. Today counts once its goal is met; until then the streak stands on the
days before it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta, tzinfo

from coachkit.domain import Domain
from coachkit.spacing import day_of
from coachkit.store import CoachStore

GOALS = (3, 5, 10)
DEFAULT_GOAL = 5
# One missed day a week keeps the streak.
REST_DAYS_PER_WEEK = 1
# How far back a streak is counted; a streak longer than this reads as this long.
LOOKBACK_DAYS = 120
WEEK_SHOWN = 7


def _week_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def steps_by_day(moments: Iterable[float], zone: tzinfo) -> Counter[date]:
    """Steps per day, from the moments they were finished. A moment recorded twice in the
    same second (a puzzle kept for itself and for the position it stands for) is one step."""
    return Counter(day_of(at, zone) for at in {round(at) for at in moments})


def streak(by_day: Counter[date], goal: int, today: date) -> tuple[int, int]:
    """Days in a row with the goal met, counting back from today (or from yesterday while
    today is still under way), with one missed day a week forgiven; and the rest days left
    this week."""
    count = 0
    rests: Counter[date] = Counter()
    # Rest days taken since the last day met: they count only if an older day was met.
    unbridged: list[date] = []
    day = today if by_day[today] >= goal else today - timedelta(days=1)
    earliest = today - timedelta(days=LOOKBACK_DAYS)
    while day >= earliest:
        if by_day[day] >= goal:
            count += 1
            unbridged.clear()
        elif rests[_week_of(day)] < REST_DAYS_PER_WEEK:
            rests[_week_of(day)] += 1
            unbridged.append(day)
        else:
            break
        day -= timedelta(days=1)
    for rested in unbridged:
        rests[_week_of(rested)] -= 1
    return count, REST_DAYS_PER_WEEK - rests[_week_of(today)]


def day_summary(
    domain: Domain, store: CoachStore, learner: str, *, now: float, zone: tzinfo
) -> dict[str, object]:
    today = day_of(now, zone)
    start = datetime.combine(today - timedelta(days=LOOKBACK_DAYS), time.min, zone).timestamp()
    attempts = [
        attempt.at
        for prefix in (f"{domain.id}:", f"learn:{domain.id}:")
        for attempt in store.attempts(learner, prefix)
        if attempt.at >= start and ":habit:" not in attempt.item_ref
    ]
    played = [perf.occurred_at for perf in domain.performances(learner, since=start)]
    by_day = steps_by_day([*attempts, *played], zone)
    goal = store.daily_goal(learner) or DEFAULT_GOAL
    days, rest_left = streak(by_day, goal, today)
    week = [today - timedelta(days=back) for back in range(WEEK_SHOWN - 1, -1, -1)]
    return {
        "date": today.isoformat(),
        "goal": goal,
        "goals": list(GOALS),
        "done": by_day[today],
        "met": by_day[today] >= goal,
        "streak": days,
        "rest_left": rest_left,
        # Every day the goal was met, as far back as the streak is counted: the preseason's
        # path lights its days from these.
        "met_days": sorted(day.isoformat() for day, done in by_day.items() if done >= goal),
        "week": [
            {"date": day.isoformat(), "done": by_day[day], "met": by_day[day] >= goal}
            for day in week
        ],
    }
