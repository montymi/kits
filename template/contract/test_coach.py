"""coachkit, through an app that implements its Domain: a journal that coaches your spelling.

The routes are the ones coachkit's screens call (`/api/coach/...`); the coach itself, the plan, the
daily goal, the training block and its verdict are the kit's own code running on the app's notes.
"""

from __future__ import annotations

import time
import uuid

import httpx
import pytest
from conftest import sign_in

SLIPS = [
    "teh cat sat on teh mat",
    "i recieve mail definately",
    "a seperate wich thing",
    "all fine here",
    "teh end",
    "wich one occured",
    "seperate teh things",
]


@pytest.fixture
def writer(browser, idp):
    """A signed-in person nobody else shares a journal with."""
    idp.subject = f"writer-{uuid.uuid4().hex[:8]}"
    sign_in(browser, idp)
    return browser


def write(browser, *bodies):
    for body in bodies:
        assert browser.post("/api/notes", json={"body": body}).status_code == 201


def test_every_coach_route_needs_sign_in(app_url):
    calls = [
        ("GET", "/api/coach/today"),
        ("GET", "/api/coach/day"),
        ("GET", "/api/coach/progress"),
        ("GET", "/api/coach/game?since=0"),
        ("PUT", "/api/coach/day/goal"),
        ("POST", "/api/coach/block"),
        ("DELETE", "/api/coach/block"),
    ]
    for method, path in calls:
        got = httpx.request(
            method, f"{app_url}{path}", json={} if method != "GET" else None, timeout=10
        )
        assert got.status_code == 401, (method, path, got.status_code)


def test_a_finished_note_is_a_step_toward_the_daily_goal(writer):
    day = writer.get("/api/coach/day").json()
    assert (day["goal"], day["goals"], day["done"], day["met"]) == (
        5,
        [3, 5, 10],
        0,
        False,
    )

    write(writer, "one note")
    assert writer.get("/api/coach/day").json()["done"] == 1
    time.sleep(1.1)  # a step is a distinct second: coachkit counts two in one as one
    write(writer, "another note")
    assert writer.get("/api/coach/day").json()["done"] == 2


def test_the_daily_goal_is_one_of_three_and_can_be_changed(writer):
    assert writer.put("/api/coach/day/goal", json={"goal": 3}).json()["goal"] == 3
    assert writer.get("/api/coach/day").json()["goal"] == 3
    assert writer.put("/api/coach/day/goal", json={"goal": 4}).status_code == 422


def test_the_coach_proposes_the_skill_the_notes_show(writer):
    write(writer, *SLIPS)
    today = writer.get("/api/coach/today").json()
    assert today["domain"] == {"id": "notes", "label": "Notes", "unit": "words"}
    assert today["block"] is None
    assert today["proposal"]["skill"] == "spelling"
    assert today["proposal"]["baseline_rate"] > today["proposal"]["target_rate"]
    slips = {m["title"] for m in today["latest"]["moments"]}
    assert slips == {"seperate → separate", "teh → the"}  # the newest note's own slips


def test_too_few_notes_propose_nothing_and_a_block_wont_start(writer):
    write(writer, "teh one", "wich two")
    assert writer.get("/api/coach/today").json()["proposal"] is None
    assert (
        writer.post("/api/coach/block", json={"skill": "spelling"}).status_code == 422
    )


def test_a_training_block_starts_once_and_can_be_abandoned(writer):
    write(writer, *SLIPS)
    assert writer.post("/api/coach/block", json={"skill": "nothing"}).status_code == 422

    started = writer.post("/api/coach/block", json={"skill": "spelling"}).json()
    block = started["block"]
    assert (block["state"], block["skill"], block["performances"]) == (
        "active",
        "spelling",
        7,
    )
    assert started["proposal"] is None  # one block at a time

    assert (
        writer.post("/api/coach/block", json={"skill": "spelling"}).status_code == 409
    )
    ended = writer.delete("/api/coach/block")
    assert ended.status_code == 200 and ended.json()["block"] is None
    assert writer.delete("/api/coach/block").status_code == 404


def test_what_a_note_did_for_the_running_block_is_a_verdict(writer):
    write(writer, *SLIPS)
    writer.post("/api/coach/block", json={"skill": "spelling"})

    verdict = writer.get("/api/coach/game", params={"since": time.time() - 60}).json()
    assert (verdict["status"], verdict["skill"], verdict["block_state"]) == (
        "done",
        "spelling",
        "active",
    )
    assert verdict["block"]["games"] == 7 and verdict["game"]["hits"] == 2

    nothing = writer.get("/api/coach/game", params={"since": time.time() + 3600}).json()
    assert nothing == {"status": "none", "ref": None}


def test_the_progress_record_lists_each_note_and_names_the_skills(writer):
    write(writer, "teh first", "second")
    progress = writer.get("/api/coach/progress").json()
    assert progress["skills"]["spelling"]["label"] == "Spelling"
    assert len(progress["performances"]) == 2


def test_two_people_keep_their_own_coach(app_url, idp):
    with (
        httpx.Client(base_url=app_url, timeout=10) as ana,
        httpx.Client(base_url=app_url, timeout=10) as bo,
    ):
        idp.subject = f"ana-{uuid.uuid4().hex[:6]}"
        sign_in(ana, idp)
        idp.subject = f"bo-{uuid.uuid4().hex[:6]}"
        sign_in(bo, idp)
        write(ana, *SLIPS)
        ana.post("/api/coach/block", json={"skill": "spelling"})
        assert ana.get("/api/coach/today").json()["block"]["skill"] == "spelling"
        assert bo.get("/api/coach/today").json()["block"] is None
        assert bo.get("/api/coach/progress").json()["performances"] == []
