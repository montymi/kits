"""Tests for the coaching core (coachkit), using a made-up domain so no chess is involved."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest

from coachkit import plan
from coachkit.domain import Activity, Moment, Nouns, Performance, Review, Skill
from coachkit.spacing import RETIRE_AFTER, Attempt, item_state, zone_named
from coachkit.store import Block, BlockConflict, CoachStore, sqlite_connect

DAY = 24 * 60 * 60
EPOCH = date(1970, 1, 1)
NOW = 100 * DAY + 12 * 60 * 60


def _on(day: int, correct: bool = True, hinted: bool = False) -> Attempt:
    return Attempt("drill:item", day * DAY + 60, correct, hinted)


class TestSpacing:
    def test_each_clean_solve_pushes_the_item_further_out(self):
        assert item_state([_on(0)]).due_on == EPOCH + timedelta(days=1)
        assert item_state([_on(0), _on(1)]).due_on == EPOCH + timedelta(days=4)
        assert item_state([_on(0), _on(1), _on(4)]).due_on == EPOCH + timedelta(days=11)
        assert item_state([_on(0), _on(1), _on(4), _on(11)]).due_on == EPOCH + timedelta(days=32)

    def test_solving_again_before_it_is_due_neither_helps_nor_hurts(self):
        assert item_state([_on(0), _on(0), _on(1)]).streak == 2
        assert item_state([_on(0), _on(1), _on(2)]).streak == 2

    def test_a_miss_or_a_hint_starts_the_ladder_again_from_tomorrow(self):
        missed = item_state([_on(0), _on(1), _on(4, correct=False)])
        hinted = item_state([_on(0), _on(1), _on(4, hinted=True)])

        assert (missed.streak, missed.due_on) == (0, EPOCH + timedelta(days=5))
        assert hinted.streak == 0
        assert missed.solved is True

    def test_a_retry_that_succeeds_the_same_day_still_counts_as_a_miss(self):
        state = item_state([_on(3, correct=False), _on(3)])

        assert state.streak == 0
        assert state.attempts == 2

    def test_days_follow_the_learners_own_time_zone(self):
        evening_in_new_york = 5 * DAY + 2 * 60 * 60
        new_york = zone_named("America/New_York")

        assert item_state([Attempt("x", evening_in_new_york, True)]).due_on == EPOCH + timedelta(
            days=6
        )
        assert item_state([Attempt("x", evening_in_new_york, True)], new_york).due_on == (
            EPOCH + timedelta(days=5)
        )

    def test_an_unknown_time_zone_falls_back_to_utc(self):
        assert zone_named("Not/AZone") == zone_named(None)
        assert zone_named("../etc/passwd") == zone_named(None)

    def test_an_item_retires_after_enough_spaced_clean_solves(self):
        days = [0, 1, 4, 11, 32]
        state = item_state([_on(day) for day in days])

        assert len(days) == RETIRE_AFTER
        assert state.retired is True
        assert state.is_due(EPOCH + timedelta(days=1000)) is False


def _perf(
    n: int, outcome: str = "win", *, at: float | None = None, pool: str = "club"
) -> Performance:
    return Performance(
        ref=f"drill:p{n}",
        occurred_at=at if at is not None else NOW - n * 60 * 60,
        outcome=outcome,  # type: ignore[arg-type]
        title=f"Round {n}",
        pool=pool,
    )


def _review(opportunities: int, *skills: str) -> Review:
    return Review(
        opportunities=opportunities,
        moments=[
            Moment(f"drill:p:{index}:{skill}", skill, severity=index, title=skill)
            for index, skill in enumerate(skills)
        ],
    )


class FakeDomain:
    id = "drill"
    label = "Drill"
    nouns = Nouns(turn="try", turns="tries", performance="round", item="drill")

    def __init__(self, performances=None, reviews=None):
        self.performances_list = performances or []
        self.reviews_map = reviews or {}

    def performances(self, learner, *, since=None, refs=()):
        return list(self.performances_list)

    def reviews(self, performances):
        return {
            perf.ref: self.reviews_map[perf.ref]
            for perf in performances
            if perf.ref in self.reviews_map
        }

    def skills(self):
        return {
            "rushing": Skill("rushing", "Rushing", "Slow down."),
            "slips": Skill("slips", "Slips", "Check twice."),
            "general": Skill("general", "General", "", focusable=False),
        }

    def standing_items(self, refs):
        return []

    def pool_label(self, pool):
        return pool

    def routines(self, performances, today, zone):
        return []

    def pacing(self, performances):
        return None

    def activities(self, skill):
        return [Activity("items", f"Practise {skill}", {"skill": skill})]


@pytest.fixture
def coach(tmp_path):
    return CoachStore(sqlite_connect(tmp_path / "coach.db"))


class TestGoals:
    def test_the_rate_is_per_opportunity_so_other_mistakes_cannot_fake_progress(self):
        before = {"drill:a": _review(100, "rushing", "slips", "slips", "slips")}
        after = {"drill:a": _review(100, "rushing", *["slips"] * 7)}

        assert plan.measure("rushing", ["drill:a"], before).rate == 1.0
        assert plan.measure("rushing", ["drill:a"], after).rate == 1.0

    def test_coverage_counts_how_much_of_the_window_has_been_reviewed(self):
        measured = plan.measure("rushing", ["drill:a", "drill:b"], {"drill:a": _review(50)})

        assert (measured.reviewed, measured.total, measured.coverage) == (1, 2, 0.5)

    def test_the_coach_proposes_the_most_frequent_skill_it_can_focus_on(self):
        performances = [_perf(n) for n in range(6)]
        reviews = {
            perf.ref: _review(50, "rushing", "general", "general", "slips", "slips")
            for perf in performances
        }

        proposal = plan.propose(FakeDomain(), performances, reviews)

        assert proposal is not None
        assert proposal["skill"] == "slips"
        assert proposal["baseline_rate"] == 4.0
        assert proposal["target_rate"] == 2.4
        # The latest games, which played no part in the choice, set the baseline.
        assert proposal["baseline_refs"] == ["drill:p0", "drill:p1", "drill:p2"]

    def test_a_skill_gone_from_the_latest_games_is_not_proposed(self):
        # A bad run of slips in the older games that choose the skill, and none lately: picking
        # slips would credit the coach for a run that had already ended.
        performances = [_perf(n) for n in range(6)]
        reviews = {
            perf.ref: _review(50, "rushing", *(["slips"] * 4 if n >= 3 else []))
            for n, perf in enumerate(performances)
        }

        proposal = plan.propose(FakeDomain(), performances, reviews)

        assert proposal is not None
        assert proposal["skill"] == "rushing"
        assert proposal["baseline_rate"] == 2.0

    def test_the_choice_looks_back_far_and_the_baseline_is_the_latest_twenty(self):
        performances = [_perf(n) for n in range(60)]
        reviews = {perf.ref: _review(50, "slips") for perf in performances}

        proposal = plan.propose(FakeDomain(), performances, reviews)

        assert proposal is not None
        assert proposal["baseline_refs"] == [f"drill:p{n}" for n in range(plan.RECENT_WINDOW)]

    def test_a_habit_seen_many_times_outranks_one_costly_spike(self):
        # Rushing cost more in total, but once in sixty games says little; slips came every game.
        performances = [_perf(n) for n in range(60)]
        reviews = {
            perf.ref: Review(
                opportunities=50,
                moments=[
                    Moment("a", "slips", 40, "steady"),
                    *([Moment("b", "rushing", 3000, "spike")] if n in (25, 59) else []),
                ],
            )
            for n, perf in enumerate(performances)
        }
        reviews["drill:p0"] = Review(
            opportunities=50,
            moments=[Moment("a", "slips", 40, "steady"), Moment("b", "rushing", 10, "x")],
        )

        proposal = plan.propose(FakeDomain(), performances, reviews)

        assert proposal is not None and proposal["skill"] == "slips"

    def test_the_cost_floor_is_honest_about_small_counts(self):
        three = plan.Measure(rate=1.0, cost=300.0, reviewed=3, total=3, hits=3)
        many = plan.Measure(rate=1.0, cost=300.0, reviewed=90, total=90, hits=90)

        assert 0 < plan.cost_floor(three) < plan.cost_floor(many) < 300.0
        assert plan.cost_floor(plan.Measure(0.0, 0.0, 1, 1, 0)) == 0.0

    def test_a_skill_counted_by_chances_is_measured_against_them(self):
        # Two missed out of the five there were, in a game of 50 turns.
        review = Review(
            opportunities=50,
            moments=[Moment("a", "forks", 300, "x"), Moment("b", "forks", 300, "y")],
            chances={"forks": 5},
        )
        none_there = Review(opportunities=50, moments=[], chances={"forks": 0})

        measured = plan.measure(
            "forks", ["drill:a", "drill:b"], {"drill:a": review, "drill:b": none_there}
        )

        assert measured.rate == 40.0
        assert measured.cost == 600.0

    def test_a_rare_costly_mistake_outranks_a_frequent_cheap_one(self):
        performances = [_perf(n) for n in range(6)]
        reviews = {
            perf.ref: Review(
                opportunities=50,
                moments=[
                    Moment("a", "slips", 30, "cheap"),
                    Moment("b", "slips", 30, "cheap"),
                    Moment("c", "slips", 30, "cheap"),
                    Moment("d", "rushing", 900, "costly"),
                ],
            )
            for perf in performances
        }

        proposal = plan.propose(FakeDomain(), performances, reviews)

        assert proposal["skill"] == "rushing"
        assert proposal["baseline_rate"] == 2.0
        assert proposal["baseline_pools"] == ["club"]

    def test_misses_that_are_not_moments_count_against_a_skill(self):
        # A won game let slip is not a position to solve, but it is a miss all the same.
        slipped = Review(
            opportunities=40,
            moments=[],
            chances={"converting": 1},
            misses={"converting": 1},
            miss_cost={"converting": 800},
        )
        converted = Review(opportunities=40, moments=[], chances={"converting": 1})
        never_winning = Review(opportunities=40, moments=[], chances={"converting": 0})

        measured = plan.measure(
            "converting",
            ["drill:a", "drill:b", "drill:c"],
            {"drill:a": slipped, "drill:b": converted, "drill:c": never_winning},
        )

        assert (measured.rate, measured.hits) == (50.0, 1)
        assert measured.cost == pytest.approx(100 * 800 / 120)

    def test_no_proposal_until_enough_performances_are_reviewed(self):
        performances = [_perf(n) for n in range(6)]
        reviews = {perf.ref: _review(50, "slips") for perf in performances[:4]}

        assert plan.propose(FakeDomain(), performances, reviews) is None


class TestBlocks:
    def _start(self, coach, starts_on: date, baseline=("drill:old",)):
        return coach.start_block(
            "u1",
            "drill",
            "slips",
            starts_on=starts_on,
            ends_on=starts_on + timedelta(days=plan.BLOCK_DAYS - 1),
            baseline_refs=list(baseline),
            baseline_pools=["club"],
            baseline_rate=4.0,
            target_rate=2.4,
        )

    def test_only_one_block_can_be_open_at_a_time(self, coach):
        self._start(coach, EPOCH)

        with pytest.raises(BlockConflict):
            self._start(coach, EPOCH)

    def test_a_block_waits_in_checking_until_there_is_enough_to_judge(self, coach):
        block = self._start(coach, EPOCH + timedelta(days=80))
        after_end = block.ends_on + timedelta(days=1)
        few = [_perf(n, at=(80 + n) * DAY) for n in range(3)]
        reviews = {"drill:old": _review(100, "slips")}

        moved = plan.advance(coach, block, after_end, few, reviews)

        assert moved.state == "checking"
        assert coach.open_block("u1", "drill").state == "checking"

    def test_a_block_closes_with_the_rate_measured_by_todays_reviews(self, coach):
        block = self._start(coach, EPOCH + timedelta(days=80))
        played = [_perf(n, at=(80 + n) * DAY) for n in range(10)]
        reviews = {perf.ref: _review(100, "slips") for perf in played}
        reviews["drill:old"] = _review(100, "slips", "slips")

        closed = plan.advance(coach, block, block.ends_on + timedelta(days=1), played, reviews)

        reviews[played[0].ref] = _review(100)
        shown = plan._block_dict(FakeDomain(), block, block.ends_on, played, reviews)
        reviews[played[0].ref] = _review(100, "slips")

        assert (shown["reviewed"], shown["clean"]) == (10, 1)
        assert shown["practice"] == {"done": 0, "total": 2}
        solved = item_state([Attempt("drill:p:0:slips", NOW, True)])
        practised = plan._block_dict(
            FakeDomain(), block, block.ends_on, played, reviews, states={"drill:p:0:slips": solved}
        )
        assert practised["practice"] == {"done": 1, "total": 2}
        assert closed.state == "closed"
        assert closed.result_rate == 1.0
        assert coach.open_block("u1", "drill") is None
        assert coach.last_closed_block("u1", "drill").result_rate == 1.0

    def test_a_block_is_judged_by_one_set_of_rules_even_when_they_changed_mid_block(self, coach):
        # Started when the rules gave 4.0 a game (goal 2.4); the same baseline game now
        # measures 20.0. The result, 10.0, is half the baseline: a met goal, which the
        # stored 2.4 would have called a failure.
        block = self._start(coach, EPOCH + timedelta(days=80))
        played = [_perf(n, at=(80 + n) * DAY) for n in range(10)]
        reviews = {perf.ref: _review(10, "slips") for perf in played}
        reviews["drill:old"] = _review(10, "slips", "slips")

        running = plan._block_dict(FakeDomain(), block, block.starts_on, played, reviews)
        closed = plan.advance(coach, block, block.ends_on + timedelta(days=1), played, reviews)
        stored = coach.last_closed_block("u1", "drill")
        finished = plan._block_dict(FakeDomain(), stored, block.ends_on, played, reviews)

        assert (running["baseline_rate"], running["target_rate"]) == (20.0, 12.0)
        assert (closed.baseline_rate, closed.target_rate, closed.result_rate) == (20.0, 12.0, 10.0)
        assert (stored.baseline_rate, stored.target_rate) == (20.0, 12.0)
        assert finished["met"] is True

    def test_a_block_whose_skill_no_longer_exists_ends_without_a_verdict(self, coach):
        block = self._start(coach, EPOCH + timedelta(days=80))

        moved = plan.advance(coach, block, block.starts_on, [], {}, skills=["rushing"])

        assert moved.state == "abandoned"
        assert coach.open_block("u1", "drill") is None
        assert coach.last_closed_block("u1", "drill") is None

    def test_games_against_any_kind_of_opponent_count(self, coach):
        block = self._start(coach, EPOCH + timedelta(days=80))
        easy = [_perf(n, at=(80 + n) * DAY, pool="easy-bot") for n in range(10)]
        reviews = {perf.ref: _review(100) for perf in easy}
        reviews["drill:old"] = _review(100, "slips")

        shown = plan._block_dict(FakeDomain(), block, block.ends_on, easy, reviews)

        # Measured on games against the club, judged on games against anyone.
        assert (shown["performances"], shown["others"], shown["counted"]) == (10, 0, [])
        assert coach.open_block("u1", "drill").baseline_pools == ["club"]

    def test_progress_lists_every_performance_with_its_counts_and_every_block(self, coach):
        self._start(coach, EPOCH + timedelta(days=80))
        played = [_perf(n, at=(80 + n) * DAY) for n in range(2)]
        reviews = {
            played[0].ref: Review(
                opportunities=40,
                moments=[Moment("a", "slips", 200, "x"), Moment("b", "slips", 200, "y")],
                chances={"slips": 5},
            ),
            "drill:old": _review(10, "slips"),
        }

        baseline_game = replace(_perf(9, at=70 * DAY), ref="drill:old")
        found = plan.progress(FakeDomain([*played, baseline_game], reviews), coach, "u1")

        first, second, _ = found["performances"]
        assert (first["reviewed"], first["turns"], first["mistakes"]) == (True, 40, 2)
        assert (first["chances"], first["hits"]) == ({"slips": 5}, {"slips": 2})
        assert (first["pool"], first["pool_label"]) == ("club", "club")
        assert (second["reviewed"], second["turns"], second["hits"]) == (False, 0, {})
        [block] = found["blocks"]
        assert (block["skill_label"], block["state"]) == ("Slips", "active")
        # An open block shows the baseline its own games give today, as Today does.
        assert (block["baseline_rate"], block["target_rate"]) == (10.0, 6.0)
        # And where it stands now: two games so far, one reviewed, eight more to judge it.
        assert block["now"] == {"rate": 40.0, "games": 2, "reviewed": 1, "needed": 8}
        assert found["skills"]["slips"] == {"label": "Slips", "chance": ""}

    def test_the_running_goal_is_light_to_read_and_says_what_counts(self, coach):
        block = self._start(coach, EPOCH + timedelta(days=80))

        goal = plan.active_goal(FakeDomain(), coach, "u1", block.starts_on + timedelta(days=4))

        assert goal is not None
        assert (goal["skill_label"], goal["days_left"]) == ("Slips", 9)
        # Every kind of game counts: nothing to say a game is left out.
        assert (goal["pools"], goal["counted"]) == ([], [])
        assert goal["activities"][0]["label"] == "Practise slips"
        coach.move_block(block.block_id, from_state="active", to_state="abandoned")
        assert plan.active_goal(FakeDomain(), coach, "u1", block.starts_on) is None

    def test_the_last_game_says_what_it_did_for_the_goal(self):
        block = Block(
            block_id="b",
            user_id="u1",
            domain="drill",
            skill="slips",
            state="active",
            starts_on=EPOCH,
            ends_on=EPOCH + timedelta(days=13),
            baseline_refs=[],
            baseline_pools=["club"],
            baseline_rate=4.0,
            target_rate=2.4,
            result_rate=None,
        )
        counted, elsewhere = _perf(0), _perf(1, pool="easy-bot")
        reviews = {
            counted.ref: Review(
                opportunities=40,
                moments=[Moment("a", "slips", 200, "x")],
                chances={"slips": 3},
            )
        }

        here = plan._debrief(FakeDomain(), counted, reviews, block)["goal"]
        there = plan._debrief(FakeDomain(), elsewhere, reviews, block)["goal"]

        assert (here["counted"], here["hits"], here["chances"]) == (True, 1, 3)
        # A game against another kind of opponent counts as well.
        assert (there["counted"], there["counted_pools"]) == (True, [])
        assert plan._debrief(FakeDomain(), counted, reviews)["goal"] is None

    def test_each_block_carries_the_other_mistakes_as_its_control(self, coach):
        block = self._start(coach, EPOCH + timedelta(days=80))
        played = [_perf(n, at=(80 + n) * DAY) for n in range(2)]
        reviews = {
            "drill:old": _review(50, "slips", "rushing", "rushing"),
            played[0].ref: _review(50, "rushing"),
            played[1].ref: _review(50),
        }
        baseline_game = replace(_perf(9, at=70 * DAY), ref="drill:old")

        found = plan.progress(FakeDomain([*played, baseline_game], reviews), coach, "u1")

        control = found["blocks"][0]["control"]
        assert control["before"] == {"rate": 4.0, "performances": 1}
        assert control["during"] == {"rate": 1.0, "performances": 2}
        assert block.skill == "slips"

    def test_dropping_a_block_frees_the_learner_to_start_another(self, coach):
        self._start(coach, EPOCH)

        assert plan.abandon_block(coach, "u1", "drill") is True
        assert plan.abandon_block(coach, "u1", "drill") is False
        assert self._start(coach, EPOCH).state == "active"


class TestFinishIt:
    def _slipped(self, n: int, outcome: str = "loss", at: float | None = None):
        perf = _perf(n, outcome, at=at)
        slip = Moment(f"drill:slip:{n}", None, 0, "You were ahead")
        return perf, Review(opportunities=10, moments=[], slip=slip)

    def test_the_latest_lost_or_drawn_game_with_a_slipped_win_is_offered(self):
        first, first_review = self._slipped(1)
        second, second_review = self._slipped(2, "draw")
        reviews = {first.ref: first_review, second.ref: second_review}

        found = plan.slipped([first, second], reviews, NOW)

        assert found == (first, first_review.slip)

    def test_won_games_and_old_games_are_not_offered(self):
        won, won_review = self._slipped(1, "win")
        old, old_review = self._slipped(2, at=NOW - 8 * DAY)
        reviews = {won.ref: won_review, old.ref: old_review}

        assert plan.slipped([won, old], reviews, NOW) is None

    def test_a_finished_win_gives_way_to_the_next_one_that_got_away(self):
        first, first_review = self._slipped(1)
        second, second_review = self._slipped(2, "draw")
        reviews = {first.ref: first_review, second.ref: second_review}

        found = plan.slipped([first, second], reviews, NOW, {"drill:slip:1"})

        assert found == (second, second_review.slip)
        assert plan.slipped([first, second], reviews, NOW, {"drill:slip:1", "drill:slip:2"}) is None


class TestRecovery:
    def test_two_losses_in_a_row_today_lead_with_recovery(self):
        assert plan.recovery([_perf(1, "loss"), _perf(2, "loss")], NOW) == "losses-in-a-row"

    def test_a_loss_a_few_minutes_ago_leads_with_recovery(self):
        just = _perf(0, "loss", at=NOW - 5 * 60)

        assert plan.recovery([just, _perf(2, "win")], NOW) == "just-lost"

    def test_old_losses_and_wins_do_not(self):
        old = [_perf(30, "loss"), _perf(31, "loss")]

        assert plan.recovery(old, NOW) is None
        assert plan.recovery([_perf(1, "win"), _perf(2, "loss")], NOW) is None
        assert plan.recovery([], NOW) is None


class TestToday:
    def _domain(self):
        performances = [_perf(n) for n in range(6)]
        reviews = {
            perf.ref: Review(
                opportunities=50,
                moments=[
                    Moment(f"drill:{perf.ref}:1", "slips", 30, "small"),
                    Moment(f"drill:{perf.ref}:2", "slips", 300, "big"),
                    Moment(f"drill:{perf.ref}:3", "rushing", 120, "middle"),
                ],
            )
            for perf in performances
        }
        return FakeDomain(performances, reviews)

    def test_the_plan_debriefs_the_latest_and_counts_what_is_due_and_new(self, coach):
        domain = self._domain()
        coach.record_attempt("u1", "drill:drill:p0:2", correct=False, now=NOW - 2 * DAY)
        coach.record_attempt("u1", "drill:drill:p1:2", correct=True, now=NOW - 60)

        today = plan.today_plan(domain, coach, "u1", now=NOW)

        assert [moment["title"] for moment in today["latest"]["moments"]] == ["big", "middle"]
        assert today["latest"]["moments"][0]["skill_label"] == "Slips"
        assert today["repetition"] == {"due": 1, "new": 16, "retired": 0, "total": 18}
        assert today["recovery"] is None
        assert today["block"] is None
        assert today["proposal"]["skill"] == "slips"

    def test_accepting_the_proposal_starts_a_block_and_stops_proposing(self, coach):
        domain = self._domain()

        assert plan.start_block(domain, coach, "u1", "rushing", now=NOW) is None
        block = plan.start_block(domain, coach, "u1", "slips", now=NOW)
        today = plan.today_plan(domain, coach, "u1", now=NOW)

        assert block is not None
        assert today["proposal"] is None
        assert today["block"]["skill_label"] == "Slips"
        assert today["block"]["days_left"] == plan.BLOCK_DAYS - 1
        assert today["block"]["activities"][0]["detail"] == {"skill": "slips"}

    def test_turning_recovery_off_is_remembered_and_silences_it(self, coach):
        lost = FakeDomain([_perf(1, "loss"), _perf(2, "loss")])

        assert plan.today_plan(lost, coach, "u1", now=NOW)["recovery"] == "losses-in-a-row"
        coach.set_recovery("u1", False)
        today = plan.today_plan(lost, coach, "u1", now=NOW)

        assert today["recovery"] is None
        assert today["settings"] == {"recovery": False}
        assert plan.today_plan(lost, coach, "u2", now=NOW)["settings"] == {"recovery": True}

    def test_a_new_learner_gets_an_empty_plan_not_an_error(self, coach):
        today = plan.today_plan(FakeDomain(), coach, "u1", now=NOW)

        assert today["latest"] is None
        assert today["proposal"] is None
        assert today["repetition"]["total"] == 0


class TestLessons:
    def test_keeps_the_best_result_for_each_level(self, coach):
        from coachkit.lessons import lesson_progress, record_lesson

        record_lesson(coach, "u1", "drill", "rook", 1, 3)
        record_lesson(coach, "u1", "drill", "rook", 1, 1)
        record_lesson(coach, "u1", "drill", "rook", 2, 2)
        record_lesson(coach, "u1", "drill", "castling", 4, 2)

        assert lesson_progress(coach, "u1", "drill") == {"rook": {1: 1, 2: 2}, "castling": {4: 2}}
        assert lesson_progress(coach, "someone-else", "drill") == {}
        assert lesson_progress(coach, "u1", "other") == {}

    def test_refuses_anything_that_is_not_a_lesson_level(self, coach):
        import pytest

        from coachkit.lessons import record_lesson

        for stage, level, rank in (("rook:1", 1, 1), ("rook", 0, 1), ("rook", 1, 4)):
            with pytest.raises(ValueError):
                record_lesson(coach, "u1", "drill", stage, level, rank)

    def test_lessons_stay_out_of_the_domains_practice_records(self, coach):
        from coachkit.lessons import record_lesson

        record_lesson(coach, "u1", "drill", "rook", 1, 1)

        assert coach.attempts("u1", "drill:") == []


class TestDay:
    """The daily loop: steps toward a goal, and a streak that forgives one missed day a week."""

    def _met(self, *days_back: int, today: date = date(2026, 10, 22)) -> dict:
        from collections import Counter

        return Counter({today - timedelta(days=back): 5 for back in days_back})

    def test_a_streak_counts_back_from_yesterday_until_today_is_done(self):
        from coachkit.day import streak

        today = date(2026, 10, 22)  # a Thursday
        assert streak(self._met(1, 2, 3), 5, today) == (3, 1)
        assert streak(self._met(0, 1, 2, 3), 5, today) == (4, 1)

    def test_one_missed_day_a_week_is_forgiven_and_a_second_ends_the_streak(self):
        from coachkit.day import streak

        today = date(2026, 10, 22)  # Thursday; Monday is 3 days back
        # Tuesday missed, the rest of the week met: the rest day bridges it.
        assert streak(self._met(1, 3, 4, 5), 5, today) == (4, 0)
        # Wednesday and Monday met, Tuesday rested between them.
        assert streak(self._met(1, 3), 5, today) == (2, 0)
        # Wednesday met, then Tuesday and Monday both missed: a second miss in a week ends
        # it, and the rest day that bridged nothing is kept.
        assert streak(self._met(1), 5, today) == (1, 1)

    def test_a_rest_day_bridging_nothing_is_not_used_up(self):
        from coachkit.day import streak

        today = date(2026, 10, 22)
        assert streak(self._met(), 5, today) == (0, 1)
        # Yesterday missed and nothing met before it: no streak, and the rest day is kept.
        assert streak(self._met(5), 5, today) == (0, 1)

    def test_steps_are_attempts_lessons_and_games_not_in_game_habit_prompts(self, coach):
        from coachkit.day import DEFAULT_GOAL, day_summary

        zone = zone_named("UTC")
        coach.record_attempt("u1", "drill:item:1", correct=True, now=NOW - 60)
        # Kept for itself and for the position it stands for, in the same second: one step.
        coach.record_attempt("u1", "drill:bank:7", correct=False, now=NOW - 30)
        coach.record_attempt("u1", "drill:item:7", correct=False, now=NOW - 30)
        coach.record_attempt("u1", "learn:drill:pawn:1:1", correct=True, now=NOW - 20)
        coach.record_attempt("u1", "drill:habit:threat", correct=True, now=NOW - 10)
        domain = FakeDomain([_perf(1, at=NOW - 3600), _perf(2, at=NOW - 3 * DAY)])

        found = day_summary(domain, coach, "u1", now=NOW, zone=zone)

        assert (found["done"], found["goal"]) == (4, DEFAULT_GOAL)
        assert found["met"] is False
        assert [day["done"] for day in found["week"]][-4:] == [1, 0, 0, 4]

    def test_the_goal_is_the_learners_own(self, coach):
        from coachkit.day import day_summary

        coach.set_daily_goal("u1", 3)
        for n in range(3):
            coach.record_attempt("u1", f"drill:item:{n}", correct=True, now=NOW - 60 * (n + 1))

        found = day_summary(FakeDomain(), coach, "u1", now=NOW, zone=zone_named("UTC"))

        assert (found["goal"], found["met"], found["streak"]) == (3, True, 1)
        assert found["met_days"] == [found["date"]]


def _plan_for_next(**changes: object) -> dict[str, object]:
    found: dict[str, object] = {
        "recovery": None,
        "latest": None,
        "finish": None,
        "block": None,
        "pacing": None,
        "repetition": {"due": 0, "new": 0, "retired": 0, "total": 0},
        "proposal": None,
    }
    found.update(changes)
    return found


SOME = {"present": True}
GAME_MOMENT = {"moment": {"detail": {"provider": "chesscom", "id": "1"}}}
BLOCK = {"activities": [{"kind": "items", "label": "Positions", "detail": {}}]}


def test_next_step_home_follows_todays_order() -> None:
    assert plan.next_step(_plan_for_next(), "home") == "repetition"
    assert plan.next_step(_plan_for_next(latest=SOME), "home") == "debrief"
    assert plan.next_step(_plan_for_next(proposal=SOME, latest=SOME), "home") == "proposal"
    due = {"due": 3, "new": 0, "retired": 0, "total": 3}
    assert plan.next_step(_plan_for_next(repetition=due, proposal=SOME), "home") == "repetition"
    assert plan.next_step(_plan_for_next(pacing=SOME, repetition=due), "home") == "clock"
    assert plan.next_step(_plan_for_next(block=BLOCK, pacing=SOME), "home") == "block"
    assert plan.next_step(_plan_for_next(finish=GAME_MOMENT, block=BLOCK), "home") == "finish"
    recovering = _plan_for_next(recovery="loss", latest=SOME, finish=GAME_MOMENT)
    assert plan.next_step(recovering, "home") == "debrief"


def test_next_step_home_skips_a_finish_with_no_game_to_open() -> None:
    finish = {"moment": {"detail": {}}}
    assert plan.next_step(_plan_for_next(finish=finish, block=BLOCK), "home") == "block"


def test_next_step_practice_holds_only_practice() -> None:
    assert plan.next_step(_plan_for_next(latest=SOME, proposal=SOME), "practice") == "puzzles"
    new = {"due": 0, "new": 2, "retired": 0, "total": 2}
    assert plan.next_step(_plan_for_next(repetition=new, finish=GAME_MOMENT), "practice") == (
        "repetition"
    )
    assert plan.next_step(_plan_for_next(pacing=SOME, repetition=new), "practice") == "clock"
    assert plan.next_step(_plan_for_next(block=BLOCK, pacing=SOME), "practice") == "block"
    idle = {"activities": []}
    assert plan.next_step(_plan_for_next(block=idle), "practice") == "puzzles"
