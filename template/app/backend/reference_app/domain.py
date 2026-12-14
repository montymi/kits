"""The reference app as a coachkit domain: a journal that coaches your spelling.

Each note is a performance, its words are the turns, and a slip from a short list of common
misspellings is a moment on the skill "spelling". It is deliberately small, deterministic and
the same shape as a real domain (Zettel's languages, Chess), so coachkit is exercised through the
interface an app implements and not through a test double.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date, tzinfo
from typing import Any

from coachkit.domain import (
    Activity,
    LedSkill,
    Moment,
    Nouns,
    Performance,
    Review,
    Skill,
)

from reference_app.store import Note, Store

TYPOS = {
    "teh": "the",
    "recieve": "receive",
    "definately": "definitely",
    "seperate": "separate",
    "wich": "which",
    "occured": "occurred",
}
RECENT = 100


def note_ref(note_id: str) -> str:
    return f"notes:note:{note_id}"


class NotesDomain:
    id = "notes"
    label = "Notes"
    nouns = Nouns(turn="word", turns="words", performance="note", item="note")

    def __init__(self, store: Store, owner: str) -> None:
        self._store, self._owner = store, owner
        self._seen: dict[str, Note] = {}

    def performances(
        self, learner: str, *, since: float | None = None, refs: Collection[str] = ()
    ) -> list[Performance]:
        wanted = set(refs)
        found = []
        for note in self._store.notes(learner)[:RECENT]:
            ref = note_ref(note.note_id)
            if (since is not None and note.created_at < since) and ref not in wanted:
                continue
            self._seen[ref] = note
            found.append(
                Performance(
                    ref=ref,
                    occurred_at=note.created_at,
                    outcome="none",
                    title=note.body[:40],
                    detail={"id": note.note_id},
                    pool="notes",
                )
            )
        return found

    def reviews(self, performances: list[Performance]) -> dict[str, Review]:
        """A note is reviewed the moment it is written: its misspellings are its review."""
        found = {}
        for perf in performances:
            note = self._seen.get(perf.ref)
            if note is None:
                continue
            words = note.body.lower().split()
            if not words:
                continue
            moments = [
                Moment(
                    item_ref=f"{perf.ref}:{position}",
                    skill="spelling",
                    severity=1,
                    title=f"{word} → {TYPOS[word]}",
                    detail={"said": word, "correct": TYPOS[word]},
                )
                for position, word in enumerate(words)
                if word in TYPOS
            ]
            found[perf.ref] = Review(opportunities=len(words), moments=moments)
        return found

    def skills(self) -> dict[str, Skill]:
        return {
            "spelling": Skill(
                "spelling", "Spelling", "Check the words you often get wrong."
            ),
            "general": Skill("general", "General", "", focusable=False),
        }

    def activities(self, skill: str) -> list[Activity]:
        return [Activity("reread", f"Reread your notes for {skill}", {"skill": skill})]

    def standing_items(self, refs: list[str]) -> list[str]:
        return []

    def pool_label(self, pool: str) -> str:
        return "Notes"

    def routines(
        self, performances: list[Performance], today: date, zone: tzinfo
    ) -> list[dict[str, Any]]:
        return []

    def led_skill(self, learner: str) -> LedSkill | None:
        return None

    def pacing(self, performances: list[Performance]) -> dict[str, Any] | None:
        return None
