"""coachkit with a second domain: a Spanish learner's conversations, nothing of chess.

The shape a language app gives the coach: a conversation is a performance, each sentence the
learner said is a turn, a mistake is a moment on a phrase to practise, and a grammar point is a
skill. If this file needs chess to pass, coachkit is not yet a library.
"""

from __future__ import annotations

from datetime import UTC

import pytest

from coachkit import day, evidence, plan
from coachkit.domain import Activity, Moment, Nouns, Performance, Review, Skill
from coachkit.store import CoachStore, sqlite_connect

DAY = 24 * 60 * 60
NOW = 100 * DAY + 12 * 60 * 60
SENTENCES = 30


class Spanish:
    id = "spanish"
    label = "Spanish"
    nouns = Nouns(turn="sentence", turns="sentences", performance="conversation", item="phrase")

    def __init__(self) -> None:
        self.conversations: list[Performance] = []
        self.marked: dict[str, Review] = {}

    def talk(self, n: int, at: float, ser_estar: int, gender: int = 1) -> Performance:
        """A conversation and its review: `ser_estar` and `gender` mistakes in it."""
        perf = Performance(f"spanish:c{n}", at, "none", f"Café talk {n}", pool="tutor")
        self.conversations.insert(0, perf)
        self.marked[perf.ref] = Review(
            opportunities=SENTENCES,
            moments=[
                *(
                    Moment(f"spanish:phrase:ser{n}-{i}", "ser-estar", 100, "Soy cansado")
                    for i in range(ser_estar)
                ),
                *(
                    Moment(f"spanish:phrase:la{n}-{i}", "gender", 50, "La problema")
                    for i in range(gender)
                ),
            ],
        )
        return perf

    def performances(self, learner, *, since=None, refs=()):
        return list(self.conversations)

    def reviews(self, performances):
        return {p.ref: self.marked[p.ref] for p in performances if p.ref in self.marked}

    def skills(self):
        return {
            "ser-estar": Skill("ser-estar", "Ser or estar", "What it is, or how it is?"),
            "gender": Skill("gender", "Noun gender", "El or la: look at the noun first."),
        }

    def activities(self, skill):
        return [Activity("phrases", f"Ten {self.skills()[skill].label.lower()} phrases")]

    def standing_items(self, refs):
        return []

    def pool_label(self, pool):
        return {"tutor": "With your tutor"}.get(pool, pool)

    def routines(self, performances, today, zone):
        return []

    def led_skill(self, learner):
        return None

    def pacing(self, performances):
        return None


@pytest.fixture
def setting(tmp_path):
    spanish = Spanish()
    for n in range(8):
        spanish.talk(n, NOW - (8 - n) * 60 * 60, ser_estar=3)
    return spanish, CoachStore(sqlite_connect(tmp_path / "coach.db"))


def test_the_habit_seen_most_is_proposed_in_the_domains_words(setting):
    spanish, store = setting

    found = plan.today_plan(spanish, store, "ana", now=NOW)

    assert found["proposal"]["skill"] == "ser-estar"
    assert found["proposal"]["skill_label"] == "Ser or estar"
    assert found["domain"] == {"id": "spanish", "label": "Spanish", "unit": "sentences"}
    # Every phrase got wrong is waiting to be practised.
    assert found["repetition"]["new"] == 8 * 4


def test_a_phrase_practised_comes_back_on_the_ladder(setting):
    spanish, store = setting
    phrase = "spanish:phrase:ser0-0"
    store.record_attempt("ana", phrase, correct=True, now=NOW)

    tomorrow = plan.today_plan(spanish, store, "ana", now=NOW + DAY)

    assert tomorrow["repetition"]["due"] >= 1


def test_a_block_judges_a_conversation_in_sentences(setting):
    spanish, store = setting
    block = plan.start_block(spanish, store, "ana", "ser-estar", now=NOW)
    assert block is not None and block.domain == "spanish"

    later = spanish.talk(99, NOW + DAY, ser_estar=1)
    verdict = evidence.game_verdict(spanish, store, "ana", later, zone=UTC)

    assert verdict["status"] == "done"
    assert verdict["say"][0] == "Ser or estar: once this conversation."
    assert verdict["block"]["baseline_words"].endswith("sentences")
    assert "move" not in " ".join(verdict["say"]) + verdict["block"]["baseline_words"]


def test_conversations_are_steps_toward_the_daily_goal(setting):
    spanish, store = setting

    today = day.day_summary(spanish, store, "ana", now=NOW, zone=UTC)

    assert today["done"] == 8
    assert today["met"] is True
