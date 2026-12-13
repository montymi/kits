"""What a learner can see of their training working, game by game rather than only at the end.

A block is judged once, after its games (coachkit.plan.advance). Between, a rate per 100
chances barely moves from one day to the next, so on its own it reads as nothing happening.
This module says what each game did for the block the moment its review lands:

* the verdict on one game: the chances there were, the ones taken, the ones missed;
* the trend: each reviewed game in the block, with the rate over the last few;
* positions mastered: practice positions of the skill retired by spaced repetition;
* practice that paid off: a chance taken in a game after practising that kind of position;
* rates in words: "about 1 in 3 of the forks you had", not "33.3".

Every number here is read from what the coach already keeps (reviews, attempts, blocks).
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import UTC, datetime, time, tzinfo
from typing import Any

from coachkit.domain import Domain, Nouns, Performance, Review
from coachkit.plan import (
    MIN_BLOCK_PERFORMANCES,
    PER,
    _hits,
    in_block,
    judged_baseline,
    measure,
)
from coachkit.spacing import Attempt, ItemState, day_of, item_states
from coachkit.store import Block, CoachStore

# Reviewed games the trend's rate is taken over: few enough to move, enough not to jump.
TREND_WINDOW = 5
# Practice counts toward a game's chance taken when it came this many days before the game.
TRANSFER_DAYS = 14


def in_words(rate: float | None, chance: str, nouns: Nouns) -> str | None:
    """A rate per 100 as a reader says it: per chance ("about 1 in 3 of the forks you had")
    when the skill counts chances, otherwise per turn ("about once every 25 moves")."""
    if rate is None:
        return None
    if rate <= 0:
        return f"none of the {chance}" if chance else "not once"
    every = max(1, int(PER / rate + 0.5))  # half up, as the browser rounds (lib/track.ts)
    if chance:
        return f"every one of the {chance}" if every == 1 else f"about 1 in {every} of the {chance}"
    return f"every {nouns.turn}" if every == 1 else f"about once every {every} {nouns.turns}"


def game_line(review: Review, skill: str) -> dict[str, Any]:
    """What one reviewed game did for a skill: how often it went wrong and, when the skill
    counts chances, out of how many and how many were taken."""
    hits = _hits(review, skill)
    chances = review.chances.get(skill) if skill in review.chances else None
    taken = max(0, chances - hits) if chances is not None else None
    return {"hits": hits, "chances": chances, "taken": taken, "clean": hits == 0}


def trend(
    skill: str, refs: list[str], reviews: dict[str, Review], performances: list[Performance]
) -> list[dict[str, Any]]:
    """Each reviewed game of the block, oldest first, with the rate over the last few of them.

    The rate is the block's own measure (coachkit.plan.measure) over a sliding window, so
    the last point of the trend and the block's verdict are the same kind of number."""
    when = {perf.ref: perf.occurred_at for perf in performances}
    reviewed = sorted((ref for ref in refs if ref in reviews), key=lambda ref: when.get(ref, 0.0))
    points = []
    for index, ref in enumerate(reviewed):
        window = reviewed[max(0, index + 1 - TREND_WINDOW) : index + 1]
        points.append(
            {
                "ref": ref,
                "at": when.get(ref),
                **game_line(reviews[ref], skill),
                "rate": measure(skill, window, reviews).rate,
            }
        )
    return points


def skill_items(
    skill: str, reviews: dict[str, Review], states: dict[str, ItemState], standing: Collection[str]
) -> list[str]:
    """The practice positions of a skill: its moments in reviewed games, and the bank puzzles on
    its theme the learner has met (`standing`, already narrowed to the skill by the caller)."""
    mine = [
        moment.item_ref
        for review in reviews.values()
        for moment in review.moments
        if moment.skill == skill
    ]
    return list(dict.fromkeys([*mine, *standing]))


def mastered(items: list[str], states: dict[str, ItemState]) -> int:
    """Positions retired by spaced repetition: solved on enough separate days to stop coming back."""
    return sum(1 for ref in items if ref in states and states[ref].retired)


def practised_before(
    attempts: list[Attempt], items: Collection[str], before: float, days: int = TRANSFER_DAYS
) -> list[Attempt]:
    """Attempts at these positions in the `days` before a moment."""
    wanted = set(items)
    since = before - days * 86_400
    return [
        attempt
        for attempt in attempts
        if attempt.item_ref in wanted and since <= attempt.at < before
    ]


def block_of(
    store: CoachStore, learner: str, domain: Domain, perf: Performance, zone: tzinfo
) -> Block | None:
    """The block a game counts toward: the running one if the game is inside its dates, else the
    closed one it fell in (the game may be what closed it)."""
    played_on = day_of(perf.occurred_at, zone)
    for block in store.blocks(learner, domain.id):
        if (
            block.state in ("active", "checking", "closed")
            and block.starts_on <= played_on <= block.ends_on
        ):
            return block
    return None


def standing_for(domain: Domain, skill: str, states: dict[str, ItemState]) -> list[str]:
    """The bank puzzles on a skill's theme the learner has met, when the domain names them."""
    themed = getattr(domain, "standing_items_for", None)
    return list(themed(skill, list(states))) if themed is not None else []


def game_verdict(
    domain: Domain,
    store: CoachStore,
    learner: str,
    perf: Performance,
    *,
    zone: tzinfo = UTC,
) -> dict[str, Any]:
    """What one game did for the block it falls in, said as plainly as the numbers allow.

    ``status`` is ``none`` (no block covers the game), ``reviewing`` (the review has not landed:
    ask again), or ``done``."""
    block = block_of(store, learner, domain, perf, zone)
    if block is None:
        return {"status": "none", "ref": perf.ref}
    skill = domain.skills().get(block.skill)
    chance = skill.chance if skill else ""
    performances = domain.performances(
        learner,
        since=datetime.combine(block.starts_on, time.min, zone).timestamp(),
        refs=[*block.baseline_refs, perf.ref],
    )
    reviews = domain.reviews(performances)
    head = {
        "ref": perf.ref,
        "skill": block.skill,
        "skill_label": skill.label if skill else block.skill,
        "chance": chance,
        "block_state": block.state,
    }
    if perf.ref not in reviews:
        return {"status": "reviewing", **head}
    refs = in_block(block, performances, zone)
    played = measure(block.skill, refs, reviews)
    judged = judged_baseline(block, reviews)
    baseline_rate, target_rate = judged or (block.baseline_rate, block.target_rate)
    line = game_line(reviews[perf.ref], block.skill)
    clean = sum(1 for ref in refs if ref in reviews and _hits(reviews[ref], block.skill) == 0)

    attempts = store.attempts(learner, f"{domain.id}:")
    states = item_states(attempts, zone)
    items = skill_items(block.skill, reviews, states, standing_for(domain, block.skill, states))
    taken = taken_in(domain, perf, block.skill) if line["taken"] else []
    practice = practised_before(attempts, items, perf.occurred_at)
    return {
        "status": "done",
        **head,
        "game": {**line, "taken_at": taken},
        "block": {
            "games": played.total,
            "reviewed": played.reviewed,
            "needed": max(0, MIN_BLOCK_PERFORMANCES - played.total),
            "clean": clean,
            "rate": played.rate if played.reviewed else None,
            "baseline_rate": baseline_rate,
            "target_rate": target_rate,
            "rate_words": in_words(played.rate if played.reviewed else None, chance, domain.nouns),
            "baseline_words": in_words(baseline_rate, chance, domain.nouns),
            "target_words": in_words(target_rate, chance, domain.nouns),
            "mastered": mastered(items, states),
        },
        "practice": (
            {"attempts": len(practice), "days": TRANSFER_DAYS} if taken and practice else None
        ),
        "say": verdict_lines(
            domain.nouns,
            line,
            chance,
            skill.label if skill else block.skill,
            clean,
            played.total,
            bool(taken and practice),
        ),
    }


def taken_in(domain: Domain, perf: Performance, skill: str) -> list[dict[str, Any]]:
    """Where in one game a skill's chance was taken, when the domain can say."""
    found = getattr(domain, "chances_taken", None)
    return list(found(perf, skill)) if found is not None else []


def verdict_lines(
    nouns: Nouns,
    line: dict[str, Any],
    chance: str,
    label: str,
    clean: int,
    games: int,
    paid_off: bool,
) -> list[str]:
    """The verdict in a sentence or two, for the game-over screen and for Claude."""
    one, item = nouns.performance, nouns.item
    said = []
    if line["chances"] is not None:
        if line["chances"] == 0:
            said.append(f"No {chance} this {one}.")
        else:
            said.append(f"You took {line['taken']} of {line['chances']} {chance}.")
    elif line["hits"] == 0:
        said.append(f"{label}: not once this {one}.")
    else:
        times = "once" if line["hits"] == 1 else f"{line['hits']} times"
        said.append(f"{label}: {times} this {one}.")
    if line["clean"] and (line["chances"] is None or line["chances"] > 0):
        said.append(f"Clean {one} {clean} of {games} in this block.")
    if paid_off:
        said.append(f"You practised this kind of {item} before the {one}, and it showed.")
    return said


def before_after(
    domain: Domain,
    block: Block,
    performances: list[Performance],
    reviews: dict[str, Review],
    zone: tzinfo = UTC,
) -> dict[str, Any] | None:
    """For a finished block: a position the skill went wrong in before it, and one where it was
    taken during it. Two boards say more than two rates. None until both exist."""
    by_ref = {perf.ref: perf for perf in performances}
    missed = [
        moment
        for ref in block.baseline_refs
        if ref in reviews
        for moment in reviews[ref].moments
        if moment.skill == block.skill
    ]
    if not missed:
        return None
    before = max(missed, key=lambda moment: moment.severity)
    for ref in in_block(block, performances, zone):  # newest first: the latest one taken
        if ref in reviews and ref in by_ref:
            taken = taken_in(domain, by_ref[ref], block.skill)
            if taken:
                return {
                    "before": {"title": before.title, "detail": before.detail},
                    "after": taken[0],
                }
    return None
