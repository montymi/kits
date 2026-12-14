"""The coach's routes, in the shapes coachkit's screens call (`/api/coach/...`). coachkit decides
what to practise and whether it worked; this module is the HTTP around it, as Zettel's is."""

from __future__ import annotations

import time
from typing import Any, Literal

from coachkit.spacing import zone_named
from coachkit.store import BlockConflict
from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from coachkit import day as day_rules
from coachkit import evidence, plan
from reference_app.auth import Reader
from reference_app.domain import NotesDomain

router = APIRouter(prefix="/api/coach")
# A verdict looks for the note finished at about `since`, give or take what a clock disagrees by.
SINCE_SLACK_S = 5.0
Tz = Query(default=None, max_length=64)


class GoalRequest(BaseModel):
    goal: Literal[3, 5, 10]
    tz: str | None = Field(default=None, max_length=64)


class BlockRequest(BaseModel):
    skill: str = Field(max_length=40)
    tz: str | None = Field(default=None, max_length=64)


def _domain(reader: str) -> NotesDomain:
    from reference_app.app import get_store

    return NotesDomain(get_store(), reader)


def _coach():
    from reference_app.app import get_store

    return get_store().coach


@router.get("/today")
def read_today(reader: Reader, tz: str | None = Tz) -> dict[str, Any]:
    return plan.today_plan(
        _domain(reader), _coach(), reader, now=time.time(), zone=zone_named(tz)
    )


@router.get("/day")
def read_day(reader: Reader, tz: str | None = Tz) -> dict[str, Any]:
    return day_rules.day_summary(
        _domain(reader), _coach(), reader, now=time.time(), zone=zone_named(tz)
    )


@router.get("/progress")
def read_progress(reader: Reader) -> dict[str, Any]:
    return plan.progress(_domain(reader), _coach(), reader)


@router.put("/day/goal")
def update_goal(request: GoalRequest, reader: Reader) -> dict[str, Any]:
    _coach().set_daily_goal(reader, request.goal)
    return day_rules.day_summary(
        _domain(reader), _coach(), reader, now=time.time(), zone=zone_named(request.tz)
    )


@router.post("/block")
def start_block(request: BlockRequest, reader: Reader) -> dict[str, Any]:
    domain, zone = _domain(reader), zone_named(request.tz)
    try:
        block = plan.start_block(
            domain, _coach(), reader, request.skill, now=time.time(), zone=zone
        )
    except BlockConflict:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A preseason is already under way."
        ) from None
    if block is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Not enough notes yet to measure that.",
        )
    return plan.today_plan(domain, _coach(), reader, now=time.time(), zone=zone)


@router.delete("/block")
def abandon_block(reader: Reader, tz: str | None = Tz) -> dict[str, Any]:
    domain = _domain(reader)
    if not plan.abandon_block(_coach(), reader, domain.id):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "There is no preseason under way."
        )
    return plan.today_plan(
        domain, _coach(), reader, now=time.time(), zone=zone_named(tz)
    )


@router.get("/game")
def read_verdict(
    reader: Reader, since: float = Query(..., ge=0), tz: str | None = Tz
) -> dict[str, Any]:
    """What the note finished at `since` did for the running block. The route keeps coachkit's
    name; here a "game" is a note."""
    domain = _domain(reader)
    found = [
        p for p in domain.performances(reader) if p.occurred_at >= since - SINCE_SLACK_S
    ]
    if not found:
        return {"status": "none", "ref": None}
    return evidence.game_verdict(
        domain, _coach(), reader, found[0], zone=zone_named(tz)
    )
