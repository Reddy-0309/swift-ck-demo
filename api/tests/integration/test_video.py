"""P4.5: conversion, signed segments, one stream for each person, captions and minutes."""

from __future__ import annotations

import time
import uuid
from datetime import timedelta

import httpx
import pytest

from app.core.db import session_scope
from app.models import PlaySession, UsageDay
from app.services.learn import videos
from tests.integration.test_teaching import SINGLE
from tests.school import School, movie
from tests.team import code, ok


@pytest.fixture
def watched(school):  # type: ignore[no-untyped-def]
    video = school.video(movie(), watermark=True)
    assert (video["status"], video["renditions"]) == ("ready", ["360p"])
    question = {**SINGLE, "at": 6}
    course = school.live(
        {
            "title": "Watch",
            "video_id": video["id"],
            "body": {"kind": "video", "questions": [question]},
        }
    )
    who = school.learner(display_name="Asha Rao")
    school.enrol(course, who)
    return school, video, course, who


def play(school: School, who, course):  # type: ignore[no-untyped-def]
    return ok(who("POST", f"{school.step(who, course)}/play"), 201)


def later(school: School, play_id: str, seconds: float) -> None:
    with session_scope(school.org) as db:
        db.get(PlaySession, uuid.UUID(play_id)).last_beat_at -= timedelta(seconds=seconds)


def segments(who, playlist: str) -> list[str]:  # type: ignore[no-untyped-def]
    index = who("GET", playlist).text
    assert "RESOLUTION=640x360" in index
    text = who("GET", playlist.replace("index", "360p")).text
    assert text.endswith("#EXT-X-ENDLIST\n")
    return [x for x in text.splitlines() if x.startswith("http")]


def test_a_segments_address_expires(watched, monkeypatch) -> None:
    school, _, course, who = watched
    session = play(school, who, course)
    assert session["watermark"] == "Asha Rao"
    urls = segments(who, session["playlist"])
    assert len(urls) == 3
    first = httpx.get(urls[0])
    assert (first.status_code, first.headers["content-type"]) == (200, "video/mp2t")
    assert httpx.get(urls[0].split("?")[0]).status_code == 403
    assert httpx.get(session["thumbnail"]).content.startswith(b"\xff\xd8\xff")
    monkeypatch.setattr(videos, "SEGMENT_SECONDS", 1)
    [url, *_] = segments(who, session["playlist"])
    time.sleep(2.1)
    assert httpx.get(url).status_code == 403


def test_a_second_stream_ends_the_first(watched) -> None:
    school, _, course, who = watched
    one = play(school, who, course)
    two = play(school, who, course)
    for method, path, body in (
        ("GET", one["playlist"], None), ("GET", one["playlist"].replace("index", "360p"), None),
        ("POST", f"/api/play/{one['id']}/beat", {}),
    ):  # fmt: skip
        assert code(who(method, path, json=body)) == (409, "playing_elsewhere")
    ok(who("POST", f"/api/play/{two['id']}/beat", json={}))
    stranger = school.learner()
    assert code(stranger("GET", two["playlist"])) == (404, "not_found")
    ok(who("POST", "/api/auth/logout"), 204)
    with session_scope(school.org) as db:
        assert db.query(PlaySession).filter(PlaySession.ended_at.is_(None)).count() == 0


def test_watching_enough_and_answering_finishes_the_step(watched) -> None:
    school, _, course, who = watched
    session = play(school, who, course)
    [q] = session["questions"]
    assert (q["at"], sorted(q)) == (6, ["at", "choices", "id", "kind", "prompt"])
    beat = f"/api/play/{session['id']}/beat"
    later(school, session["id"], 10)
    r = ok(who("POST", beat, json={"watched": [[0, 6], [3, 9]], "position": 9}))
    assert r == {"done": False, "watched_percent": 69}
    session = play(school, who, course)
    assert session["position"] == 9
    beat = f"/api/play/{session['id']}/beat"
    later(school, session["id"], 5)
    r = ok(who("POST", beat, json={"watched": [[9, 500]]}))
    assert r == {"done": False, "watched_percent": 100}
    wrong = next(c["id"] for c in q["choices"] if c["text"] != "V-12")
    path = f"/api/play/{session['id']}/answer"
    r = ok(who("POST", path, json={"question_id": q["id"], "choices": [wrong]}))
    assert r == {"right": False, "explanation": "It feeds the pump."}
    seen = school.seen(who, course)
    # The first answer counts, so trying again does not change the score.
    right = next(c["id"] for c in q["choices"] if c["text"] == "V-12")
    assert ok(who("POST", path, json={"question_id": q["id"], "choices": [right]}))["right"]
    assert (seen["status"], seen["content"][0]["best_score"]) == ("done", 0.0)
    r = who("POST", path, json={"question_id": "zz"})
    assert code(r) == (422, "unknown_question")
    assert school.flags() == []


def test_minutes_are_metered_by_our_own_clock(watched) -> None:
    school, _, course, who = watched
    session = play(school, who, course)
    beat = f"/api/play/{session['id']}/beat"
    ok(who("POST", beat, json={"watched": [[0, 13]]}))  # all of it, in no time
    assert school.flags() == []
    for _ in range(2):
        later(school, session["id"], 30)
        ok(who("POST", beat, json={"watched": [[0, 12]]}))
    with session_scope(school.org) as db:
        [row] = db.query(UsageDay)
        assert row.meter == "video_minutes"
        assert row.amount == pytest.approx(0.4, abs=0.02)
    boss = school.staff(("admin",))
    [day] = ok(boss("GET", "/api/usage"))
    assert day["amount"] == pytest.approx(0.4, abs=0.02)


def test_a_staff_preview_leaves_no_progress(watched) -> None:
    school, video, course, _ = watched
    session = ok(school.lead("POST", f"/api/videos/{video['id']}/play"), 201)
    r = ok(school.lead("POST", f"/api/play/{session['id']}/beat", json={"watched": [[0, 13]]}))
    assert r == {"done": False, "watched_percent": 0}
    rows = ok(school.lead("GET", f"/api/courses/{course['id']}/people"))
    assert [x["steps_done"] for x in rows] == [0]


def test_caption_mistakes_are_reported_and_nothing_is_saved(watched) -> None:
    school, video, course, who = watched
    path = f"/api/videos/{video['id']}/captions"
    bad = {"language": "en", "text": "WEBVTT\n\n00:01.000 -> 00:02.000\nHello\n"}
    r = ok(school.lead("PUT", path, json=bad))
    assert r == {"saved": False, "problems": [{"line": 3, "code": "no_time"}]}
    assert play(school, who, course)["captions"] == []
    for language, words in (("en", "Close V-12"), ("hi", "V-12 बंद करें"), ("en", "Close it")):
        text = f"WEBVTT\n\n00:01.000 --> 00:02.000\n{words}\n"
        assert ok(school.lead("PUT", path, json={"language": language, "text": text}))["saved"]
    tracks = play(school, who, course)["captions"]
    assert [(t["language"], t["cues"][0]["text"]) for t in tracks] == [
        ("en", "Close it"), ("hi", "V-12 बंद करें"),
    ]  # fmt: skip
    other = School(school.client)
    r = other.lead("PUT", path, json={"language": "en", "text": "WEBVTT"})
    assert code(r) == (404, "not_found")
    assert code(other.lead("POST", f"/api/videos/{video['id']}/play")) == (404, "not_found")
