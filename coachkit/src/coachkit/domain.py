"""What a domain supplies to the coach. The coach itself knows nothing about any one domain."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date, tzinfo
from typing import Any, Literal, Protocol

Outcome = Literal["win", "loss", "draw", "none"]


@dataclass(frozen=True)
class Performance:
    ref: str
    occurred_at: float
    outcome: Outcome
    title: str
    detail: dict[str, Any] = field(default_factory=dict)
    pool: str = ""


@dataclass(frozen=True)
class Moment:
    item_ref: str
    skill: str | None
    severity: int
    title: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Review:
    """``opportunities`` counts the learner's turns that could go wrong at all; ``chances`` counts,
    for a skill that is about seizing something, only the turns where it was there to seize."""

    opportunities: int
    moments: list[Moment]
    slip: Moment | None = None
    chances: dict[str, int] = field(default_factory=dict)
    # Times a skill went wrong that are not moments to practise (a won game let slip is not a
    # position to solve), and what they cost, so a skill can be measured on them all the same.
    misses: dict[str, int] = field(default_factory=dict)
    miss_cost: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Skill:
    """``chance`` names what a skill measured by chances counts, e.g. "forks you had"."""

    id: str
    label: str
    hint: str
    focusable: bool = True
    chance: str = ""


@dataclass(frozen=True)
class LedSkill:
    """A skill a domain asks the coach to prepare the learner for, and why (`reason` is the habit in
    a few words, `name` and `floor` what the domain calls the place the learner stands at)."""

    skill: str
    floor: int
    reason: str
    name: str = ""


@dataclass(frozen=True)
class Nouns:
    """What the domain calls its things, for the sentences the coach says: the turn a rate is
    counted per ("move", "moves"), one performance ("game") and one practice item
    ("position"). A language domain might say "sentence", "conversation" and "phrase"."""

    turn: str
    turns: str
    performance: str
    item: str


@dataclass(frozen=True)
class Activity:
    kind: str
    label: str
    detail: dict[str, Any] = field(default_factory=dict)


class Domain(Protocol):
    id: str
    label: str
    nouns: Nouns

    def performances(
        self, learner: str, *, since: float | None = None, refs: Collection[str] = ()
    ) -> list[Performance]:
        """The learner's recent performances, newest first, and besides them every one since
        `since` and each named in `refs`: what a running block is measured on."""
        ...

    def reviews(self, performances: list[Performance]) -> dict[str, Review]: ...

    def skills(self) -> dict[str, Skill]: ...

    def activities(self, skill: str) -> list[Activity]: ...

    def standing_items(self, refs: list[str]) -> list[str]: ...

    def pool_label(self, pool: str) -> str: ...

    def routines(
        self, performances: list[Performance], today: date, zone: tzinfo
    ) -> list[dict[str, Any]]: ...

    def led_skill(self, learner: str) -> LedSkill | None:
        """The skill the learner is working toward elsewhere, if any. Optional."""
        ...

    def pacing(self, performances: list[Performance]) -> dict[str, Any] | None:
        """The one timing habit worth practising, with its activities, or None."""
