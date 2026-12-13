"""Rules-lesson progress: which levels of which lessons a learner has finished, and how well.

Kept in the coach's attempt log under its own prefix, one attempt per finished level, so the
coach can see it and it follows the learner between devices. The lessons themselves run in the
browser; a finished level is the browser's report, not something the server re-checks. That
is acceptable while nothing rides on it -- no rating, no block measure -- and must change if
the coach ever does.
"""

from __future__ import annotations

import re

from coachkit.store import CoachStore

# Under the domain's own name: learn:<domain>:<stage>:<level>:<rank> (coachkit.day counts it).
PREFIX = "learn:"
STAGE = re.compile(r"^[A-Za-z0-9]{1,30}$")
MAX_LEVEL = 30
RANKS = (1, 2, 3)

LessonProgress = dict[str, dict[int, int]]


def prefix(domain_id: str) -> str:
    return f"{PREFIX}{domain_id}:"


def record_lesson(
    store: CoachStore, user_id: str, domain_id: str, stage: str, level: int, rank: int
) -> None:
    if not STAGE.match(stage) or not 1 <= level <= MAX_LEVEL or rank not in RANKS:
        raise ValueError("Not a lesson level.")
    store.record_attempt(user_id, f"{prefix(domain_id)}{stage}:{level}:{rank}", correct=True)


def lesson_progress(store: CoachStore, user_id: str, domain_id: str) -> LessonProgress:
    """Each finished level's best result (1 is best), by lesson."""
    progress: LessonProgress = {}
    own = prefix(domain_id)
    for attempt in store.attempts(user_id, own):
        parts = attempt.item_ref.removeprefix(own).split(":")
        if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
            continue
        stage, level, rank = parts[0], int(parts[1]), int(parts[2])
        best = progress.setdefault(stage, {}).get(level)
        progress[stage][level] = rank if best is None else min(best, rank)
    return progress
