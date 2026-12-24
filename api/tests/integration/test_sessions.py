"""P4.7: dates, seats, the waiting list, check-in codes, attendance and feedback."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import pytest

from app.core.config import get_settings
from app.core.db import session_scope, worker_engine
from app.core.security import unseal, utcnow
from app.models import MailMessage, SessionBooking, TrainingSession
from app.services.learn import training
from tests.conftest import Client
from tests.school import School, enrolments_of, lesson
from tests.team import audit_of, code, ok

STEP = {"title": "Practice day", "body": {"kind": "session", "note": "Bring gloves."}}


def plan(school: School, course: dict[str, Any], index: int = 0, **more: Any) -> str:
    start = utcnow() + timedelta(days=2)
    choices = ok(school.lead("GET", "/api/session-choices"))["steps"]
    step = [x for x in choices if x["course_id"] == course["id"]][index]
    body = {
        "course_id": course["id"], "step_key": step["step_key"], "title": "Practice day",
        "place": "Hall 2", "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=2)).isoformat(), "capacity": 2, **more,
    }  # fmt: skip
    return str(ok(school.lead("POST", "/api/sessions", json=body), 201)["id"])


def move(school: School, session: str, **by: float) -> None:
    """Pretend that the session is nearer."""
    with session_scope(school.org) as db:
        row = db.get_one(TrainingSession, uuid.UUID(session))
        row.starts_at -= timedelta(**by)
        row.ends_at -= timedelta(**by)


def mails(org: str, template: str) -> list[str]:
    with session_scope(org) as db:
        rows = db.query(MailMessage).filter(MailMessage.template == template)
        return [unseal(m.sealed_message or "") for m in rows]


def roster(school: School, session: str) -> dict[str, dict[str, Any]]:
    people = ok(school.lead("GET", f"/api/sessions/{session}"))["people"]
    return {p["user_id"]: p for p in people}


def test_the_last_seat_goes_to_one_person(school) -> None:
    course = school.live(STEP)
    session = plan(school, course, capacity=1)
    people = [school.learner() for _ in range(6)]
    school.enrol(course, *people)
    paths = [f"{school.step(p, course)}/sessions/{session}" for p in people]
    with ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(lambda x: x[0]("POST", x[1]), zip(people, paths, strict=True)))
    states = [ok(r)["state"] for r in answers]
    assert sorted(states) == ["booked"] + ["waiting"] * 5
    row = ok(school.lead("GET", "/api/sessions"))[0]
    assert (row["booked"], row["waiting"]) == (1, 5)
    # Asking again changes nothing.
    assert [ok(p("POST", x))["state"] for p, x in zip(people, paths, strict=True)] == states


def test_a_free_seat_goes_to_whoever_waited_longest(school) -> None:
    course = school.live(STEP)
    session = plan(school, course, capacity=1)
    people = [school.learner(email=f"{n}@example.com") for n in "abc"]
    first, second, third = people
    school.enrol(course, *people)
    path = f"{school.step(first, course)}/sessions/{session}"
    assert [ok(p("POST", path))["state"] for p in people] == ["booked", "waiting", "waiting"]
    ok(first("DELETE", path), 204)
    card = ok(second("GET", school.step(second, course)))["sessions"][0]
    assert (card["mine"], card["seats_left"]) == ("booked", 0)
    assert ok(third("GET", school.step(third, course)))["sessions"][0]["mine"] == "waiting"
    assert ["b@example.com"] == [m.split("\n")[0] for m in mails(school.org, "seat")]
    # The person who left goes to the end of the queue.
    assert ok(first("POST", path))["state"] == "waiting"
    # A bigger room gives everybody a seat.
    found = ok(school.lead("GET", f"/api/sessions/{session}"))
    keep = ("title", "place", "meeting_url", "instructor_id", "starts_at", "ends_at", "row_version")
    body = {k: found[k] for k in keep} | {"capacity": 5}
    ok(school.lead("PUT", f"/api/sessions/{session}", json=body), 204)
    assert {p["state"] for p in roster(school, session).values()} == {"booked"}
    assert code(school.lead("PUT", f"/api/sessions/{session}", json=body)) == (409, "stale")
    small = body | {"capacity": 2, "row_version": found["row_version"] + 1}
    r = school.lead("PUT", f"/api/sessions/{session}", json=small)
    assert code(r) == (409, "capacity_below_booked")


def test_an_online_session_shows_its_link_only_to_people_with_a_seat(school) -> None:
    course = school.live(STEP)
    link = "https://meet.example.com/abc"
    session = plan(school, course, capacity=1, place="", meeting_url=link)
    one, two = school.learner(), school.learner()
    school.enrol(course, one, two)
    for who in (one, two):
        ok(who("POST", f"{school.step(who, course)}/sessions/{session}"))
    assert ok(one("GET", school.step(one, course)))["sessions"][0]["link"] == link
    seen = two("GET", school.step(two, course))
    assert ok(seen)["sessions"][0]["online"] and link not in seen.text
    bad = {"place": "", "meeting_url": "http://meet.example.com/abc"}
    with pytest.raises(AssertionError):
        plan(school, course, **bad)


def test_check_in_with_the_code_on_the_screen(school, monkeypatch) -> None:
    course = school.live(lesson(), STEP, ordered=False)
    trainer = school.reader(None, "instructor")
    session = plan(school, course, instructor_id=ok(trainer("GET", "/api/me"))["id"])
    one, two, outsider = school.learner(), school.learner(), school.learner()
    school.enrol(course, one, two, outsider)
    for who in (one, two):
        ok(who("POST", f"{school.step(who, course, 1)}/sessions/{session}"))
    assert code(trainer("GET", f"/api/sessions/{session}/code")) == (409, "too_early")
    move(school, session, days=2)

    shown = ok(trainer("GET", f"/api/sessions/{session}/code"))
    assert shown["url"].endswith(f"/check-in/{session}#{shown['code']}")
    assert shown["seconds_left"] <= 20
    send = {"session_id": session, "code": shown["code"]}
    # Passed on to somebody without a seat.
    assert code(outsider("POST", "/api/learn/check-in", json=send)) == (409, "no_seat")
    # The code of another session.
    other = plan(school, course)
    move(school, other, days=2)
    theirs = ok(school.lead("GET", f"/api/sessions/{other}/code"))["code"]
    r = one("POST", "/api/learn/check-in", json=send | {"code": theirs})
    assert code(r) == (422, "code_expired")
    ok(one("POST", "/api/learn/check-in", json=send), 204)
    ok(one("POST", "/api/learn/check-in", json=send), 204)

    # A photo of the code, sent to a friend a minute later.
    later = utcnow() + timedelta(seconds=60)
    monkeypatch.setattr(training, "utcnow", lambda: later)
    assert code(two("POST", "/api/learn/check-in", json=send)) == (422, "code_expired")
    monkeypatch.undo()
    people = roster(school, session)
    assert people[str(one.user.id)]["by_code"] is True
    assert people[str(two.user.id)]["attended"] is None
    move(school, session, days=1)
    assert code(one("POST", "/api/learn/check-in", json=send)) == (409, "check_in_closed")


@pytest.mark.usefixtures("one_window")
def test_guessing_codes_is_limited(school, monkeypatch) -> None:
    course = school.live(STEP)
    session = plan(school, course)
    who = school.learner()
    school.enrol(course, who)
    ok(who("POST", f"{school.step(who, course)}/sessions/{session}"))
    move(school, session, days=2)
    tries = [
        code(who("POST", "/api/learn/check-in", json={"session_id": session, "code": f"AAAA{n}"}))
        for n in range(11)
    ]
    assert set(tries[:10]) == {(422, "code_expired")}
    assert tries[10] == (429, "too_many_requests")


def test_blended_course_finishes_when_both_parts_are_done(school) -> None:
    course = school.live(lesson(), STEP, ordered=False)
    session = plan(school, course)
    who = school.learner()
    school.enrol(course, who)
    ok(who("POST", f"{school.step(who, course, 1)}/sessions/{session}"))
    ok(who("POST", f"{school.step(who, course, 0)}/done"), 204)
    assert school.seen(who, course)["status"] == "started"
    # Nobody can say that they attended.
    assert code(who("POST", f"{school.step(who, course, 1)}/done")) == (404, "not_found")
    path = f"/api/sessions/{session}/people/{who.user.id}/attendance"
    assert code(school.lead("PUT", path, json={"attended": True})) == (409, "too_early")
    move(school, session, days=2)
    ok(school.lead("PUT", path, json={"attended": True}), 204)
    assert school.seen(who, course)["status"] == "done"


def test_attendance_counts_for_somebody_who_starts_the_course_later(school) -> None:
    course = school.live(STEP)
    session = plan(school, course)
    who = school.learner()
    school.enrol(course, who, start=False)
    add = f"/api/sessions/{session}/people"
    ok(school.lead("POST", add, json={"user_ids": [str(who.user.id)]}))
    stranger = school.learner()
    r = school.lead("POST", add, json={"user_ids": [str(stranger.user.id)]})
    assert code(r) == (422, "not_enrolled")
    move(school, session, days=2)
    ok(school.lead("PUT", f"{add}/{who.user.id}/attendance", json={"attended": True}), 204)
    ok(who("POST", f"/api/learn/courses/{course['id']}/start"), 204)
    assert enrolments_of(school.org)[0].completed_at


def test_a_correction_by_hand_is_audited(school) -> None:
    course = school.live(STEP)
    session = plan(school, course)
    who = school.learner()
    school.enrol(course, who)
    ok(who("POST", f"{school.step(who, course)}/sessions/{session}"))
    move(school, session, days=2)
    path = f"/api/sessions/{session}/people/{who.user.id}/attendance"
    for came in (False, True, True):
        ok(school.lead("PUT", path, json={"attended": came}), 204)
    first = {"session_id": session, "attended": False, "how": "staff"}
    assert audit_of(school.org, "attendance.recorded") == [first]
    fixed = {"session_id": session, "before": False, "after": True}
    assert audit_of(school.org, "attendance.corrected") == [fixed]


def test_instructors_reach_only_their_own_sessions(school) -> None:
    course = school.live(STEP)
    mine, other = school.reader(None, "instructor"), school.reader(None, "instructor")
    me = ok(mine("GET", "/api/me"))["id"]
    session = plan(school, course, instructor_id=me)
    assert [x["id"] for x in ok(mine("GET", "/api/sessions"))] == [session]
    assert ok(other("GET", "/api/sessions")) == []
    who = school.learner()
    school.enrol(course, who)
    ok(who("POST", f"{school.step(who, course)}/sessions/{session}"))
    move(school, session, days=2)
    path = f"/api/sessions/{session}"
    for method, end in (
        ("GET", ""),
        ("GET", "/code"),
        ("PUT", f"/people/{who.user.id}/attendance"),
    ):
        body = {"json": {"attended": True}} if method == "PUT" else {}
        assert code(other(method, path + end, **body)) == (404, "not_found")
        assert mine(method, path + end, **body).status_code in (200, 204)
    # Nobody vouches for themselves.
    r = mine("PUT", f"{path}/people/{me}/attendance", json={"attended": True})
    assert code(r) == (403, "own_work")
    assert mine("POST", f"{path}/cancel").status_code == 403
    assert who("GET", path).status_code == 403


def test_feedback_is_shown_without_names_and_only_when_enough_people_answer(school) -> None:
    course = school.live(STEP)
    session = plan(school, course, capacity=10)
    people = [school.learner() for _ in range(get_settings().min_cell_size)]
    school.enrol(course, *people)
    rate = f"/api/learn/sessions/{session}/rating"
    assert code(people[0]("POST", rate, json={"rating": 5})) == (404, "not_found")
    ids = {"user_ids": [str(p.user.id) for p in people]}
    assert ok(school.lead("POST", f"/api/sessions/{session}/people", json=ids))["booked"] == 5
    move(school, session, days=2)
    for n, p in enumerate(people):
        path = f"/api/sessions/{session}/people/{p.user.id}/attendance"
        ok(school.lead("PUT", path, json={"attended": True}), 204)
        seen = ok(school.lead("GET", f"/api/sessions/{session}"))
        assert (seen["ratings"], seen["average"], seen["comments"]) == (n, None, [])
        ok(p("POST", rate, json={"rating": 4, "comment": f"Good {n}"}), 204)
    seen = ok(school.lead("GET", f"/api/sessions/{session}"))
    assert (seen["ratings"], seen["average"], len(seen["comments"])) == (5, 4.0, 5)


def test_a_cancelled_session_tells_people_and_frees_them(school) -> None:
    course = school.live(STEP)
    first, second = plan(school, course), plan(school, course)
    who = school.learner(email="w@example.com")
    school.enrol(course, who)
    step = school.step(who, course)
    ok(who("POST", f"{step}/sessions/{first}"))
    r = who("POST", f"{step}/sessions/{second}")
    assert code(r) == (409, "already_booked")
    ok(school.lead("POST", f"/api/sessions/{first}/cancel"), 204)
    assert len(mails(school.org, "session_cancelled")) == 1
    assert code(who("POST", f"{step}/sessions/{first}")) == (409, "session_cancelled")
    ok(who("POST", f"{step}/sessions/{second}"))
    assert [c["id"] for c in ok(who("GET", "/api/learn/sessions"))] == [first, second]


def test_leaving_the_course_gives_the_seat_back(school) -> None:
    course = school.live(STEP)
    session = plan(school, course, capacity=1)
    one, two = school.learner(), school.learner()
    school.enrol(course, one, two)
    for who in (one, two):
        ok(who("POST", f"{school.step(who, course)}/sessions/{session}"))
    enrolment = next(e for e in enrolments_of(school.org) if e.user_id == one.user.id)
    ok(school.lead("DELETE", f"/api/enrolments/{enrolment.id}"), 204)
    assert {k: p["state"] for k, p in roster(school, session).items()} == {
        str(two.user.id): "booked"
    }


def test_one_reminder_the_day_before(school) -> None:
    course = school.live(STEP)
    session = plan(school, course)
    who = school.learner(email="w@example.com")
    school.enrol(course, who)
    ok(who("POST", f"{school.step(who, course)}/sessions/{session}"))
    now = utcnow().replace(hour=6)  # 11:30 in India
    with session_scope(school.org) as db:
        row = db.get_one(TrainingSession, uuid.UUID(session))
        row.starts_at, row.ends_at = now + timedelta(hours=30), now + timedelta(hours=31)

    def sent(at: Any) -> int:
        with session_scope(school.org, worker_engine()) as db:
            return training.remind(db, at)

    assert sent(now) == 0
    assert sent(now + timedelta(hours=16)) == 0  # night
    assert [sent(now + timedelta(hours=h)) for h in (5, 6)] == [1, 0]


def test_sessions_of_another_client_do_not_exist(school) -> None:
    course = school.live(STEP)
    session = plan(school, course)
    theirs = School(school.client)
    assert ok(theirs.lead("GET", "/api/sessions")) == []
    assert code(theirs.lead("GET", f"/api/sessions/{session}")) == (404, "not_found")
    body = {"session_id": session, "code": "AAAAAAAA"}
    stranger: Client = theirs.learner()
    assert code(stranger("POST", "/api/learn/check-in", json=body)) == (404, "not_found")
    r = stranger("POST", f"/api/learn/sessions/{session}/rating", json={"rating": 1})
    assert code(r) == (404, "not_found")
    with session_scope(theirs.org) as db:
        assert db.query(SessionBooking).count() == 0
