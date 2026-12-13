"""The coach's day: recovery first, then what is due, the latest debrief, and the block's focus."""

from __future__ import annotations

import logging
import math
from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any

from coachkit.domain import Domain, LedSkill, Moment, Performance, Review
from coachkit.spacing import ItemState, day_of, item_states
from coachkit.store import Block, CoachStore

logger = logging.getLogger(__name__)

PER = 100
# Reviewed performances a proposal looks at: the latest RECENT_WINDOW confirm the skill and
# set its baseline; the ones before them choose it.
PROPOSAL_WINDOW = 100
RECENT_WINDOW = 20
Z_95 = 1.96
MIN_REVIEWED_TO_PROPOSE = 6
BLOCK_DAYS = 14
TARGET_SHARE = 0.6
MIN_BLOCK_PERFORMANCES = 10
MIN_COVERAGE = 0.8
DEBRIEF_MOMENTS = 2
RECENT_LOSS_S = 15 * 60
RECOVERY_WINDOW_S = 24 * 60 * 60
SLIP_WINDOW_S = 7 * 24 * 60 * 60
OPEN_STATES = ("active", "checking")
# A measured baseline this far from the stored one means the rules moved under the block.
RULES_DRIFT = 0.05


@dataclass(frozen=True)
class Measure:
    rate: float
    cost: float
    reviewed: int
    total: int
    hits: int = 0
    chances: int = 0

    @property
    def coverage(self) -> float:
        return self.reviewed / self.total if self.total else 0.0


def _hits(review: Review, skill: str) -> int:
    """Times the skill went wrong in one review: its moments, and misses that are not moments."""
    return sum(1 for moment in review.moments if moment.skill == skill) + review.misses.get(
        skill, 0
    )


def measure(skill: str, refs: list[str], reviews: dict[str, Review]) -> Measure:
    """How often the skill went wrong, per 100 chances at it, and what that cost per 100 turns.

    The rate counts against chances when the domain counts them for this skill (a fork missed
    out of the forks there were), otherwise against every turn that could have gone wrong. The
    cost is always per turn, so skills measured either way can be compared by what they cost.
    """
    found = [reviews[ref] for ref in refs if ref in reviews]
    opportunities = sum(review.opportunities for review in found)
    by_chance = any(skill in review.chances for review in found)
    chances = sum(review.chances.get(skill, 0) for review in found) if by_chance else opportunities
    hits = sum(_hits(review, skill) for review in found)
    severity = sum(
        moment.severity for review in found for moment in review.moments if moment.skill == skill
    ) + sum(review.miss_cost.get(skill, 0) for review in found)
    rate = round(PER * hits / chances, 1) if chances else 0.0
    cost = PER * severity / opportunities if opportunities else 0.0
    return Measure(
        rate=rate, cost=cost, reviewed=len(found), total=len(refs), hits=hits, chances=chances
    )


def cost_floor(found: Measure) -> float:
    """The low end of a cost's 95% range, as a Poisson count of its hits would put it: a few
    costly blunders in a handful of games should not outrank a habit seen many times.

    The lower bound is Wilson and Hilferty's, close to the exact one even for a count of
    three (0.60 against 0.62), where `n - z*sqrt(n)` would call it nothing at all."""
    n = found.hits
    if n == 0:
        return 0.0
    low = n * max(0.0, 1 - 1 / (9 * n) - Z_95 / (3 * math.sqrt(n))) ** 3
    return found.cost * low / n


def led_skill_of(domain: Domain, learner: str) -> LedSkill | None:
    """The skill the domain asks the coach to prepare the learner for. A domain that has none,
    or whose skill is not one the coach can focus on, leads nothing: today's ranking stands."""
    ask = getattr(domain, "led_skill", None)
    led = ask(learner) if callable(ask) else None
    if led is None:
        return None
    skill = domain.skills().get(led.skill)
    return led if skill is not None and skill.focusable else None


def propose(
    domain: Domain,
    performances: list[Performance],
    reviews: dict[str, Review],
    led: LedSkill | None = None,
) -> dict[str, Any] | None:
    window = [perf for perf in performances if perf.ref in reviews][:PROPOSAL_WINDOW]
    if len(window) < MIN_REVIEWED_TO_PROPOSE:
        return None
    # Choosing the worst-looking skill picks out a bad run as well as a weakness, and a bad run
    # ends on its own. So the older performances choose the skill, ranked by the low end of
    # its cost (many games say more than a few), and the latest ones -- which played no part
    # in the choice -- check it is still there and set the baseline the block is judged on.
    size = min(RECENT_WINDOW, len(window) // 2)
    recent = window[:size]
    choosing = [perf.ref for perf in window[size:]]
    baseline = [perf.ref for perf in recent]
    measures = {
        skill_id: measure(skill_id, choosing, reviews)
        for skill_id, skill in domain.skills().items()
        if skill.focusable
    }
    if led is not None:
        # Evidence before the floor: its skill is proposed only when the latest games show it
        # going wrong. Otherwise the ranking below stands, unchanged.
        rate = measure(led.skill, baseline, reviews).rate
        if rate > 0:
            return {
                "skill": led.skill,
                "baseline_refs": baseline,
                "baseline_pools": sorted({perf.pool for perf in recent}),
                "baseline_rate": rate,
                "target_rate": round(rate * TARGET_SHARE, 1),
                "led_by": {"floor": led.floor, "guardian": led.name, "reason": led.reason},
            }
    costly = sorted(
        ((skill_id, found) for skill_id, found in measures.items() if found.rate > 0),
        key=lambda item: (cost_floor(item[1]), item[1].cost),
        reverse=True,
    )
    for skill_id, _ in costly:
        rate = measure(skill_id, baseline, reviews).rate
        if rate > 0:
            return {
                "skill": skill_id,
                "baseline_refs": baseline,
                "baseline_pools": sorted({perf.pool for perf in recent}),
                "baseline_rate": rate,
                "target_rate": round(rate * TARGET_SHARE, 1),
            }
    return None


def in_block(block: Block, performances: list[Performance], zone: tzinfo = UTC) -> list[str]:
    """The performances a block is judged on: every one within its dates, against any kind of
    opponent. A habit is a habit whoever is across the board, and the rate is per move or per
    chance, so a game is not left out for being against someone new. (`baseline_pools` still
    records whom the baseline was measured against.)"""
    return [
        perf.ref
        for perf in performances
        if block.starts_on <= day_of(perf.occurred_at, zone) <= block.ends_on
    ]


def judged_baseline(block: Block, reviews: dict[str, Review]) -> tuple[float, float] | None:
    """The block's baseline and goal, measured now, by the same rules as its result.

    The rates stored when the block started were measured by the rules of that day; the
    rules can change while it runs (what counts as a turn, what counts as a fork). Both
    sides of the verdict are therefore measured afresh from the baseline's own games.
    None while too few of those games are reviewed to say.
    """
    before = measure(block.skill, block.baseline_refs, reviews)
    if before.coverage < MIN_COVERAGE:
        return None
    return before.rate, round(before.rate * TARGET_SHARE, 1)


def advance(
    store: CoachStore,
    block: Block,
    today: date,
    performances: list[Performance],
    reviews: dict[str, Review],
    zone: tzinfo = UTC,
    skills: Collection[str] | None = None,
) -> Block:
    if skills is not None and block.skill not in skills and block.state in OPEN_STATES:
        # The skill is no longer one the domain names, so the block cannot be judged
        # fairly; it ends without a verdict rather than as a failure.
        logger.info(
            "coach_block_skill_gone",
            extra={"block_id": block.block_id, "skill": block.skill},
        )
        store.move_block(block.block_id, from_state=block.state, to_state="abandoned")
        return replace(block, state="abandoned")
    if block.state == "active" and (
        today > block.ends_on or clearly_met(block, performances, reviews, zone)
    ):
        store.move_block(block.block_id, from_state="active", to_state="checking")
        block = replace(block, state="checking")
    if block.state != "checking":
        return block
    played = measure(block.skill, in_block(block, performances, zone), reviews)
    baseline = judged_baseline(block, reviews)
    ready = (
        played.total >= MIN_BLOCK_PERFORMANCES
        and played.coverage >= MIN_COVERAGE
        and baseline is not None
    )
    if not ready or baseline is None:
        return block
    baseline_rate, target_rate = baseline
    if abs(baseline_rate - block.baseline_rate) > RULES_DRIFT:
        logger.info(
            "coach_block_rules_changed",
            extra={
                "block_id": block.block_id,
                "skill": block.skill,
                "stored_rate": block.baseline_rate,
                "measured_rate": baseline_rate,
            },
        )
    if store.move_block(
        block.block_id,
        from_state="checking",
        to_state="closed",
        result_rate=played.rate,
        baseline_rate=baseline_rate,
        target_rate=target_rate,
    ):
        return replace(
            block,
            state="closed",
            result_rate=played.rate,
            baseline_rate=baseline_rate,
            target_rate=target_rate,
        )
    return block


def rate_ceiling(found: Measure) -> float:
    """The high end of a rate's 95% range, its hits read as a Poisson count (Wilson and
    Hilferty's upper bound): what the rate could still be, given so few chances."""
    if found.chances == 0:
        return math.inf
    n = found.hits + 1
    high = n * (1 - 1 / (9 * n) + Z_95 / (3 * math.sqrt(n))) ** 3
    return PER * high / found.chances


def clearly_met(
    block: Block, performances: list[Performance], reviews: dict[str, Review], zone: tzinfo = UTC
) -> bool:
    """Whether a running block has already met its goal beyond doubt, so it can be judged now
    rather than at the end of its days: enough games, enough of them reviewed, and even the
    high end of the rate's range at or under the target. Only success ends a block early; a
    block going badly keeps its days to turn it round."""
    played = measure(block.skill, in_block(block, performances, zone), reviews)
    baseline = judged_baseline(block, reviews)
    return (
        baseline is not None
        and played.total >= MIN_BLOCK_PERFORMANCES
        and played.coverage >= MIN_COVERAGE
        and rate_ceiling(played) <= baseline[1]
    )


def recovery(performances: list[Performance], now: float) -> str | None:
    recent = [perf for perf in performances if now - perf.occurred_at <= RECOVERY_WINDOW_S]
    if len(recent) >= 2 and recent[0].outcome == "loss" and recent[1].outcome == "loss":
        return "losses-in-a-row"
    if recent and recent[0].outcome == "loss" and now - recent[0].occurred_at <= RECENT_LOSS_S:
        return "just-lost"
    return None


def _moment_dict(moment: Moment) -> dict[str, Any]:
    return {
        "item_ref": moment.item_ref,
        "skill": moment.skill,
        "title": moment.title,
        "detail": moment.detail,
    }


def slipped(
    performances: list[Performance],
    reviews: dict[str, Review],
    now: float,
    finished: Collection[str] = (),
) -> tuple[Performance, Moment] | None:
    """The newest win that got away within the week, skipping those already finished:
    ``finished`` holds the item refs the learner has played (or been shown) to the end."""
    for perf in performances:
        if now - perf.occurred_at > SLIP_WINDOW_S:
            return None
        review = reviews.get(perf.ref)
        if (
            perf.outcome != "win"
            and review is not None
            and review.slip is not None
            and review.slip.item_ref not in finished
        ):
            return perf, review.slip
    return None


def _performance_dict(perf: Performance) -> dict[str, Any]:
    return {
        "ref": perf.ref,
        "occurred_at": perf.occurred_at,
        "outcome": perf.outcome,
        "title": perf.title,
        "detail": perf.detail,
    }


def _goal_in(
    domain: Domain, block: Block, perf: Performance, review: Review | None
) -> dict[str, Any]:
    """What one performance did for the running block: whether it counts, and once reviewed,
    how often the block's skill went wrong in it (and out of how many chances, if counted so)."""
    skill = domain.skills().get(block.skill)
    # Every game within the block counts (see `in_block`).
    counted = True
    hits = _hits(review, block.skill) if review is not None else None
    return {
        "skill": block.skill,
        "skill_label": skill.label if skill else block.skill,
        "chance": skill.chance if skill else "",
        "counted": counted,
        "counted_pools": [],
        "hits": hits,
        "chances": review.chances.get(block.skill) if review is not None else None,
    }


def _debrief(
    domain: Domain,
    perf: Performance,
    reviews: dict[str, Review],
    block: Block | None = None,
) -> dict[str, Any]:
    review = reviews.get(perf.ref)
    skills = domain.skills()
    moments = (
        sorted(review.moments, key=lambda moment: moment.severity, reverse=True)[:DEBRIEF_MOMENTS]
        if review is not None
        else []
    )
    return {
        "performance": _performance_dict(perf),
        "reviewed": review is not None,
        "moments": [
            {
                **_moment_dict(moment),
                "skill_label": skills[moment.skill].label if moment.skill in skills else None,
            }
            for moment in moments
        ],
        "goal": _goal_in(domain, block, perf, review) if block is not None else None,
    }


def _repetition(item_refs: list[str], states: dict[str, ItemState], today: date) -> dict[str, int]:
    due = sum(1 for ref in item_refs if ref in states and states[ref].is_due(today))
    new = sum(1 for ref in item_refs if ref not in states)
    retired = sum(1 for ref in item_refs if ref in states and states[ref].retired)
    return {"due": due, "new": new, "retired": retired, "total": len(item_refs)}


def _block_dict(
    domain: Domain,
    block: Block,
    today: date,
    performances: list[Performance],
    reviews: dict[str, Review],
    zone: tzinfo = UTC,
    states: dict[str, ItemState] | None = None,
) -> dict[str, Any]:
    skill = domain.skills().get(block.skill)
    refs = in_block(block, performances, zone)
    in_window = [
        perf
        for perf in performances
        if block.starts_on <= day_of(perf.occurred_at, zone) <= block.ends_on
    ]
    items = list(
        dict.fromkeys(
            moment.item_ref
            for review in reviews.values()
            for moment in review.moments
            if moment.skill == block.skill
        )
    )
    known = states or {}
    # An open block shows its baseline and goal by the rules its current rate uses.
    judged = judged_baseline(block, reviews) if block.state in OPEN_STATES else None
    baseline_rate, target_rate = judged or (block.baseline_rate, block.target_rate)
    played = measure(block.skill, refs, reviews)
    clean = sum(1 for ref in refs if ref in reviews and _hits(reviews[ref], block.skill) == 0)
    return {
        "id": block.block_id,
        "state": block.state,
        "skill": block.skill,
        "skill_label": skill.label if skill else block.skill,
        "hint": skill.hint if skill else "",
        "chance": skill.chance if skill else "",
        "starts_on": block.starts_on.isoformat(),
        "ends_on": block.ends_on.isoformat(),
        "days_left": max(0, (block.ends_on - today).days),
        "baseline_rate": baseline_rate,
        "target_rate": target_rate,
        "current_rate": played.rate if played.reviewed else None,
        "performances": played.total,
        "needed": max(0, MIN_BLOCK_PERFORMANCES - played.total),
        "reviewed": played.reviewed,
        "clean": clean,
        "others": len(in_window) - len(refs),
        "counted": [],
        "practice": {
            "done": sum(1 for ref in items if ref in known and known[ref].solved),
            "total": len(items),
        },
        "result_rate": block.result_rate,
        "met": block.result_rate is not None and block.result_rate <= block.target_rate,
        "activities": [
            {"kind": activity.kind, "label": activity.label, "detail": activity.detail}
            for activity in domain.activities(block.skill)
        ],
        **_evidence(domain, block, performances, reviews, refs, played, known, zone),
    }


def _evidence(
    domain: Domain,
    block: Block,
    performances: list[Performance],
    reviews: dict[str, Review],
    refs: list[str],
    played: Measure,
    states: dict[str, ItemState],
    zone: tzinfo,
) -> dict[str, Any]:
    """What the card shows of the block working (coachkit.evidence): the rates in words,
    the trend game by game, positions mastered, and once it is over, a before and an after."""
    from coachkit import evidence

    skill = domain.skills().get(block.skill)
    chance = skill.chance if skill else ""
    judged = judged_baseline(block, reviews) if block.state in OPEN_STATES else None
    baseline_rate, target_rate = judged or (block.baseline_rate, block.target_rate)
    items = evidence.skill_items(
        block.skill, reviews, states, evidence.standing_for(domain, block.skill, states)
    )
    return {
        "words": {
            "baseline": evidence.in_words(baseline_rate, chance, domain.nouns),
            "target": evidence.in_words(target_rate, chance, domain.nouns),
            "current": evidence.in_words(
                played.rate if played.reviewed else None, chance, domain.nouns
            ),
            "result": evidence.in_words(block.result_rate, chance, domain.nouns),
        },
        "trend": evidence.trend(block.skill, refs, reviews, performances),
        "mastered": evidence.mastered(items, states),
        "before_after": (
            evidence.before_after(domain, block, performances, reviews, zone)
            if block.state == "closed"
            else None
        ),
    }


def _finish_dict(found: tuple[Performance, Moment] | None) -> dict[str, Any] | None:
    if found is None:
        return None
    perf, moment = found
    return {"performance": _performance_dict(perf), "moment": _moment_dict(moment)}


def _proposal_dict(domain: Domain, proposal: dict[str, Any]) -> dict[str, Any]:
    skill = domain.skills()[proposal["skill"]]
    led = proposal.get("led_by")
    return {
        "led_by": led,
        "skill": proposal["skill"],
        "skill_label": skill.label,
        "hint": skill.hint,
        "chance": skill.chance,
        "baseline_rate": proposal["baseline_rate"],
        "target_rate": proposal["target_rate"],
        "performances": len(proposal["baseline_refs"]),
        "days": BLOCK_DAYS,
    }


def today_plan(
    domain: Domain,
    store: CoachStore,
    learner: str,
    *,
    now: float,
    zone: tzinfo = UTC,
) -> dict[str, Any]:
    today = day_of(now, zone)
    block = store.open_block(learner, domain.id)
    # The plan reads the recent performances; a running block also needs every one since it
    # began and the ones it is compared with, however far back those have slipped.
    performances = (
        domain.performances(
            learner,
            since=datetime.combine(block.starts_on, time.min, zone).timestamp(),
            refs=block.baseline_refs,
        )
        if block is not None
        else domain.performances(learner)
    )
    reviews = domain.reviews(performances)
    states = item_states(store.attempts(learner, f"{domain.id}:"), zone)
    item_refs = list(
        dict.fromkeys(
            [
                *(moment.item_ref for review in reviews.values() for moment in review.moments),
                *domain.standing_items(list(states)),
            ]
        )
    )

    if block is not None:
        block = advance(store, block, today, performances, reviews, zone, domain.skills())
        if block.state == "abandoned":
            block = None
    finished = block if block is not None and block.state == "closed" else None
    if finished is not None:
        block = None
    if finished is None and block is None:
        finished = store.last_closed_block(learner, domain.id)
    proposal = (
        propose(domain, performances, reviews, led_skill_of(domain, learner))
        if block is None
        else None
    )
    recovery_on = store.recovery_on(learner)

    found: dict[str, Any] = {
        "domain": {"id": domain.id, "label": domain.label, "unit": domain.nouns.turns},
        "date": today.isoformat(),
        "recovery": recovery(performances, now) if recovery_on else None,
        "settings": {"recovery": recovery_on},
        "latest": _debrief(domain, performances[0], reviews, block) if performances else None,
        "repetition": _repetition(item_refs, states, today),
        "block": (
            _block_dict(domain, block, today, performances, reviews, zone, states)
            if block
            else None
        ),
        "finished": (
            _block_dict(domain, finished, today, performances, reviews, zone, states)
            if finished
            else None
        ),
        "proposal": _proposal_dict(domain, proposal) if proposal else None,
        "finish": _finish_dict(slipped(performances, reviews, now, states)),
        "routines": domain.routines(performances, today, zone),
        "pacing": domain.pacing(performances),
    }
    found["next"] = {scope: next_step(found, scope) for scope in NEXT_SCOPES}
    return found


NEXT_SCOPES = ("home", "practice")


def next_step(found: dict[str, Any], scope: str) -> str:
    """What leads the day, from today's plan, so Home, Practice and Claude never disagree.

    Home: the turning point after a loss, a win that slipped away, the preseason's practice,
    the clock habit, positions due, a proposal, then the latest game. Practice holds only
    what is practised: the preseason's practice, the clock habit, positions due, then
    puzzles."""
    waiting = found["repetition"]["due"] + found["repetition"]["new"]
    if scope == "practice":
        if found["block"] and found["block"]["activities"]:
            return "block"
        if found["pacing"]:
            return "clock"
        return "repetition" if waiting > 0 else "puzzles"
    if found["recovery"] and found["latest"]:
        return "debrief"
    if found["finish"] and _opens_game(found["finish"]["moment"]):
        return "finish"
    if found["block"]:
        return "block"
    if found["pacing"]:
        return "clock"
    if waiting > 0:
        return "repetition"
    if found["proposal"]:
        return "proposal"
    return "debrief" if found["latest"] else "repetition"


def _opens_game(moment: dict[str, Any]) -> bool:
    detail = moment.get("detail") or {}
    return isinstance(detail.get("provider"), str) and isinstance(detail.get("id"), str)


def start_block(
    domain: Domain,
    store: CoachStore,
    learner: str,
    skill: str,
    *,
    now: float,
    zone: tzinfo = UTC,
) -> Block | None:
    performances = domain.performances(learner)
    proposal = propose(
        domain, performances, domain.reviews(performances), led_skill_of(domain, learner)
    )
    if proposal is None or proposal["skill"] != skill:
        return None
    today = day_of(now, zone)
    return store.start_block(
        learner,
        domain.id,
        skill,
        starts_on=today,
        ends_on=today + timedelta(days=BLOCK_DAYS - 1),
        baseline_refs=proposal["baseline_refs"],
        baseline_pools=proposal["baseline_pools"],
        baseline_rate=proposal["baseline_rate"],
        target_rate=proposal["target_rate"],
        floor=(proposal.get("led_by") or {}).get("floor"),
        now=now,
    )


def abandon_block(store: CoachStore, learner: str, domain_id: str) -> bool:
    block = store.open_block(learner, domain_id)
    if block is None:
        return False
    return store.move_block(block.block_id, from_state=block.state, to_state="abandoned")


def _progress_row(domain: Domain, perf: Performance, review: Review | None) -> dict[str, Any]:
    hits: dict[str, int] = {}
    for moment in review.moments if review is not None else []:
        if moment.skill is not None:
            hits[moment.skill] = hits.get(moment.skill, 0) + 1
    for skill, count in (review.misses if review is not None else {}).items():
        hits[skill] = hits.get(skill, 0) + count
    return {
        **_performance_dict(perf),
        "pool": perf.pool,
        "pool_label": domain.pool_label(perf.pool),
        "reviewed": review is not None,
        "turns": review.opportunities if review is not None else 0,
        "mistakes": len(review.moments) if review is not None else 0,
        "chances": dict(review.chances) if review is not None else {},
        "hits": hits,
    }


def _others(skill: str, refs: list[str], reviews: dict[str, Review]) -> dict[str, Any] | None:
    """Every other mistake per 100 turns over these performances: the control for a block.

    If the trained skill improves while the rest stay put, the training is the likely cause;
    if everything improves together, it may just have been a good fortnight."""
    found = [reviews[ref] for ref in refs if ref in reviews]
    turns = sum(review.opportunities for review in found)
    if not found or turns == 0:
        return None
    others = sum(
        1
        for review in found
        for moment in review.moments
        if moment.skill is not None and moment.skill != skill
    ) + sum(count for review in found for other, count in review.misses.items() if other != skill)
    return {"rate": round(PER * others / turns, 1), "performances": len(found)}


def _history_block(
    domain: Domain,
    block: Block,
    reviews: dict[str, Review],
    performances: list[Performance] | None = None,
) -> dict[str, Any]:
    skill = domain.skills().get(block.skill)
    judged = judged_baseline(block, reviews) if block.state in OPEN_STATES else None
    baseline_rate, target_rate = judged or (block.baseline_rate, block.target_rate)
    during = in_block(block, performances or [])
    return {
        "control": {
            "before": _others(block.skill, block.baseline_refs, reviews),
            "during": _others(block.skill, during, reviews),
        },
        "id": block.block_id,
        "skill": block.skill,
        "skill_label": skill.label if skill else block.skill,
        "chance": skill.chance if skill else "",
        "state": block.state,
        "starts_on": block.starts_on.isoformat(),
        "ends_on": block.ends_on.isoformat(),
        "baseline_rate": baseline_rate,
        "target_rate": target_rate,
        "result_rate": block.result_rate,
        "met": block.result_rate is not None and block.result_rate <= target_rate,
        "now": _so_far(block, during, reviews) if block.state in OPEN_STATES else None,
    }


def _so_far(block: Block, during: list[str], reviews: dict[str, Review]) -> dict[str, Any]:
    """Where a running block stands: its rate so far (none until a game is reviewed), and how
    many games it has and still needs before it can be judged."""
    played = measure(block.skill, during, reviews)
    return {
        "rate": played.rate if played.reviewed else None,
        "games": played.total,
        "reviewed": played.reviewed,
        "needed": max(0, MIN_BLOCK_PERFORMANCES - played.total),
    }


def active_goal(
    domain: Domain, store: CoachStore, learner: str, today: date
) -> dict[str, Any] | None:
    """The running block, light enough for every screen to carry: what it trains, which
    performances count toward it, and how to practise it. No review is read."""
    block = store.open_block(learner, domain.id)
    if block is None:
        return None
    skill = domain.skills().get(block.skill)
    return {
        "skill": block.skill,
        "skill_label": skill.label if skill else block.skill,
        "chance": skill.chance if skill else "",
        "hint": skill.hint if skill else "",
        "state": block.state,
        "days_left": max(0, (block.ends_on - today).days),
        # Empty: every kind of game counts toward the block.
        "pools": [],
        "counted": [],
        "activities": [
            {"kind": activity.kind, "label": activity.label, "detail": activity.detail}
            for activity in domain.activities(block.skill)
        ],
    }


def progress(domain: Domain, store: CoachStore, learner: str) -> dict[str, Any]:
    """The learner's record for looking back: one row per performance, every block.

    Rows carry raw counts -- turns, mistakes, and for each skill measured by chances the
    chances there were and the ones missed -- so a reader can filter and add them up
    however it likes, and every rate it shows can say how many performances it rests on.
    """
    performances = domain.performances(learner)
    reviews = domain.reviews(performances)
    skills = domain.skills()
    return {
        "domain": {"id": domain.id, "label": domain.label, "unit": domain.nouns.turns},
        "skills": {
            skill_id: {"label": skill.label, "chance": skill.chance}
            for skill_id, skill in skills.items()
        },
        "performances": [
            _progress_row(domain, perf, reviews.get(perf.ref)) for perf in performances
        ],
        "blocks": [
            _history_block(domain, block, reviews, performances)
            for block in store.blocks(learner, domain.id)
        ],
    }
