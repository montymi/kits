"""What a learner sees of their training working, game by game (coachkit.evidence), and a
block that closes early once its goal is met beyond doubt (coachkit.plan.clearly_met)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from test_coachkit import DAY, EPOCH, FakeDomain, _perf, coach  # noqa: F401

from coachkit import evidence, plan
from coachkit.domain import Moment, Nouns, Review, Skill
from coachkit.spacing import Attempt, item_states


def _chances(chances: int, missed: int, skill: str = "forks", ref: str = "x") -> Review:
    return Review(
        opportunities=40,
        moments=[
            Moment(f"drill:{ref}:{n}", skill, severity=100 + n, title=f"miss {n}")
            for n in range(missed)
        ],
        chances={skill: chances},
    )


class ChanceDomain(FakeDomain):
    """A domain whose skill counts chances, and that can say where one was taken."""

    def skills(self):
        return {
            **super().skills(),
            "forks": Skill("forks", "Missed forks", "Look for forks.", chance="forks you had"),
        }

    def chances_taken(self, perf, skill):
        review = self.reviews_map.get(perf.ref)
        if review is None or review.chances.get(skill, 0) <= len(review.moments):
            return []
        return [{"title": f"Took one in {perf.ref}", "detail": {"ref": perf.ref}}]


def _start(coach, day, skill="forks", baseline=("drill:old",), rate=50.0):  # noqa: F811
    return coach.start_block(
        "u1",
        "drill",
        skill,
        starts_on=EPOCH + timedelta(days=day),
        ends_on=EPOCH + timedelta(days=day + 13),
        baseline_refs=list(baseline),
        baseline_pools=["club"],
        baseline_rate=rate,
        target_rate=round(rate * plan.TARGET_SHARE, 1),
    )


CHESS = Nouns(turn="move", turns="moves", performance="game", item="position")


class TestWords:
    @pytest.mark.parametrize(
        ("rate", "chance", "said"),
        [
            (33.3, "forks you had", "about 1 in 3 of the forks you had"),
            (100.0, "forks you had", "every one of the forks you had"),
            (0.0, "forks you had", "none of the forks you had"),
            (4.0, "", "about once every 25 moves"),
            (0.0, "", "not once"),
            (None, "", None),
        ],
    )
    def test_a_rate_is_said_as_a_reader_would(self, rate, chance, said):
        assert evidence.in_words(rate, chance, CHESS) == said


class TestOneGame:
    def test_a_game_outside_any_block_has_no_verdict(self, coach):  # noqa: F811
        perf = _perf(0, at=50 * DAY)
        assert evidence.game_verdict(ChanceDomain([perf]), coach, "u1", perf)["status"] == "none"

    def test_a_game_waiting_for_its_review_says_so(self, coach):  # noqa: F811
        _start(coach, 80)
        perf = _perf(0, at=81 * DAY)
        found = evidence.game_verdict(ChanceDomain([perf]), coach, "u1", perf)
        assert (found["status"], found["skill_label"]) == ("reviewing", "Missed forks")

    def test_a_reviewed_game_says_what_it_did_for_the_block(self, coach):  # noqa: F811
        _start(coach, 80)
        games = [_perf(n, at=(81 + n) * DAY) for n in range(3)]
        reviews = {
            "drill:old": _chances(4, 2, ref="old"),
            games[0].ref: _chances(2, 0, ref="0"),
            games[1].ref: _chances(3, 1, ref="1"),
            games[2].ref: _chances(3, 0, ref="2"),
        }
        domain = ChanceDomain(games, reviews)

        found = evidence.game_verdict(domain, coach, "u1", games[2])

        assert found["status"] == "done"
        assert found["game"] == {
            **found["game"],
            "hits": 0,
            "chances": 3,
            "taken": 3,
            "clean": True,
        }
        assert found["game"]["taken_at"] == [
            {"title": "Took one in drill:p2", "detail": {"ref": "drill:p2"}}
        ]
        assert (found["block"]["clean"], found["block"]["games"], found["block"]["needed"]) == (
            2,
            3,
            7,
        )
        assert found["block"]["baseline_words"] == "about 1 in 2 of the forks you had"
        assert found["say"][:2] == [
            "You took 3 of 3 forks you had.",
            "Clean round 2 of 3 in this block.",  # the domain's own noun
        ]
        assert found["practice"] is None

    def test_practice_before_a_game_where_the_chance_was_taken_is_named(self, coach):  # noqa: F811
        _start(coach, 80)
        game = _perf(0, at=90 * DAY)
        reviews = {"drill:old": _chances(4, 2, ref="old"), game.ref: _chances(2, 0, ref="0")}
        coach.record_attempt("u1", "drill:old:0", correct=True, now=89 * DAY)
        coach.record_attempt("u1", "drill:old:1", correct=True, now=20 * DAY)  # too long before

        old = replace(_perf(99, at=70 * DAY), ref="drill:old")
        found = evidence.game_verdict(ChanceDomain([game, old], reviews), coach, "u1", game)

        assert found["practice"] == {"attempts": 1, "days": evidence.TRANSFER_DAYS}
        assert found["say"][-1].startswith("You practised this kind of drill before the round")


class TestTheBlock:
    def test_the_trend_is_each_game_with_the_rate_over_the_last_few(self):
        games = [_perf(n, at=(81 + n) * DAY) for n in range(7)]
        missed = [1, 1, 1, 0, 0, 0, 0]
        reviews = {
            perf.ref: _chances(2, m, ref=str(i))
            for i, (perf, m) in enumerate(zip(games, missed, strict=True))
        }

        points = evidence.trend("forks", [perf.ref for perf in games], reviews, games)

        assert [point["ref"] for point in points] == [perf.ref for perf in games]  # oldest first
        assert points[0]["rate"] == 50.0  # 1 missed of 2
        assert points[-1]["rate"] == 10.0  # the last five: 1 missed of 10

    def test_mastered_counts_only_retired_positions(self):
        retired = [Attempt("a", day * DAY, True) for day in (0, 1, 4, 11, 32)]
        states = item_states([*retired, Attempt("b", 0, True)])
        assert evidence.mastered(["a", "b", "c"], states) == 1

    def test_the_card_carries_words_trend_and_mastered(self, coach):  # noqa: F811
        block = _start(coach, 80)
        games = [_perf(n, at=(81 + n) * DAY) for n in range(2)]
        reviews = {
            "drill:old": _chances(4, 2, ref="old"),
            **{p.ref: _chances(2, 0, ref=str(i)) for i, p in enumerate(games)},
        }

        shown = plan._block_dict(
            ChanceDomain(games, reviews), block, block.starts_on, games, reviews
        )

        assert shown["words"]["target"] == "about 1 in 3 of the forks you had"
        assert shown["words"]["current"] == "none of the forks you had"
        assert len(shown["trend"]) == 2 and shown["mastered"] == 0
        assert shown["before_after"] is None

    def test_a_finished_block_shows_a_miss_before_and_a_chance_taken_during(self, coach):  # noqa: F811
        block = _start(coach, 80)
        games = [_perf(n, at=(81 + n) * DAY) for n in range(10)]
        reviews = {
            "drill:old": _chances(4, 2, ref="old"),
            **{p.ref: _chances(2, 0, ref=str(i)) for i, p in enumerate(games)},
        }
        closed = plan.advance(coach, block, block.ends_on + timedelta(days=1), games, reviews)

        shown = plan._block_dict(
            ChanceDomain(games, reviews), closed, closed.ends_on, games, reviews
        )

        assert shown["before_after"]["before"]["title"] == "miss 1"  # the costliest miss
        assert shown["before_after"]["after"]["detail"] == {"ref": "drill:p0"}  # the latest taken


class TestEarlyClose:
    def test_a_block_whose_goal_is_met_beyond_doubt_closes_before_its_days_are_up(self, coach):  # noqa: F811
        block = _start(coach, 80)
        games = [_perf(n, at=(81 + n) * DAY) for n in range(10)]
        reviews = {
            "drill:old": _chances(4, 2, ref="old"),
            **{p.ref: _chances(4, 0, ref=str(i)) for i, p in enumerate(games)},
        }

        moved = plan.advance(coach, block, block.starts_on + timedelta(days=11), games, reviews)

        assert moved.state == "closed" and moved.result_rate == 0.0

    def test_a_good_but_uncertain_run_keeps_its_days(self, coach):  # noqa: F811
        block = _start(coach, 80)
        games = [_perf(n, at=(81 + n) * DAY) for n in range(10)]
        # 2 missed of 20: 10 a hundred, under the target of 30, but 2 misses in 20 could be 36.
        reviews = {
            "drill:old": _chances(4, 2, ref="old"),
            **{p.ref: _chances(2, int(i < 2), ref=str(i)) for i, p in enumerate(games)},
        }

        moved = plan.advance(coach, block, block.starts_on + timedelta(days=11), games, reviews)

        assert moved.state == "active"

    def test_a_block_going_badly_is_never_closed_early(self, coach):  # noqa: F811
        block = _start(coach, 80)
        games = [_perf(n, at=(81 + n) * DAY) for n in range(10)]
        reviews = {
            "drill:old": _chances(4, 2, ref="old"),
            **{p.ref: _chances(2, 2, ref=str(i)) for i, p in enumerate(games)},
        }

        assert (
            plan.advance(coach, block, block.starts_on + timedelta(days=11), games, reviews).state
            == "active"
        )
