"""P4.9: optional extras. Off by default, never for under-18s, and small teams stay hidden."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.db import session_scope
from app.core.security import utcnow
from app.models import LeaderboardMember, PointEntry
from app.services.learn import engagement
from app.services.learn.engagement import in_a_row, longest
from tests.conftest import Client, make_user
from tests.school import School
from tests.team import audit_of, code, ok

ALL = {"rewards": True, "leaderboard": True, "feed": True, "questions": True}


def turn_on(school: School, **switches: bool) -> None:
    now = ok(school.lead("GET", "/api/engagement"))["row_version"]
    body = {**(switches or ALL), "row_version": now}
    ok(school.lead("PUT", "/api/engagement", json=body), 204)


def extras(who: Client) -> dict[str, Any]:
    out: dict[str, Any] = ok(who("GET", "/api/learn/extras"))
    return out


def finish(school: School, who: Client, course: dict[str, Any]) -> None:
    ok(who("POST", f"/api/learn/courses/{course['id']}/start"), 204)
    ok(who("POST", f"{school.step(who, course)}/done"), 204)


def test_everything_is_off_until_somebody_turns_it_on(school) -> None:
    course = school.live()
    who = school.learner()
    school.enrol(course, who, start=False)
    finish(school, who, course)
    seen = extras(who)
    assert not any(seen[k] for k in (*ALL, "points", "badges", "teams", "on_leaderboard"))
    assert code(who("GET", "/api/learn/feed")) == (404, "not_turned_on")
    path = f"/api/learn/courses/{course['id']}/questions"
    assert code(who("GET", path)) == (404, "not_turned_on")
    assert code(who("POST", path, json={"text": "What now?"})) == (404, "not_turned_on")
    r = who("PUT", "/api/learn/leaderboard", json={"on": True})
    assert code(r) == (404, "not_turned_on")
    with session_scope(school.org) as db:
        assert db.query(PointEntry).count() == 0
    # What was finished before is not counted afterwards.
    turn_on(school)
    assert extras(who)["points"] == 0
    assert audit_of(school.org, "engagement.changed")[0]["on"] == list(ALL)
    assert who("PUT", "/api/engagement", json=ALL).status_code == 403


def test_points_badges_and_days_in_a_row(school) -> None:
    turn_on(school)
    course = school.live()
    who = school.learner()
    school.enrol(course, who, start=False)
    finish(school, who, course)
    ok(who("POST", f"{school.step(who, course)}/done"), 204)
    seen = extras(who)
    assert (seen["points"], seen["days_in_a_row"], seen["badges"]) == (60, 1, ["course_1"])
    with session_scope(school.org) as db:
        today = engagement._today(db)
        for n in range(1, 8):
            engagement.store.add_points(
                db, who.user.id, "step", uuid.uuid4(), 10, today - timedelta(days=n)
            )
    seen = extras(who)
    assert (seen["days_in_a_row"], seen["badges"]) == (8, ["course_1", "days_7"])


def test_a_small_team_is_not_shown_and_nobody_is_listed_without_asking(school) -> None:
    turn_on(school)
    people = [school.learner(display_name=f"Person {n}") for n in range(6)]
    school.group("Night shift", people)
    course = school.live()
    school.enrol(course, *people, start=False)
    for p in people:
        finish(school, p, course)
    # Not on the list, so not allowed to look at it either.
    assert extras(people[0])["teams"] == []
    for n, p in enumerate(people[:5]):
        ok(p("PUT", "/api/learn/leaderboard", json={"on": True}), 204)
        team = extras(p)["teams"][0]
        assert (team["enough"], len(team["ranks"])) == ((True, 5) if n == 4 else (False, 0))
    names = [r["name"] for r in extras(people[0])["teams"][0]["ranks"]]
    assert "Person 5" not in names
    assert [r["place"] for r in extras(people[0])["teams"][0]["ranks"]] == [1] * 5
    ok(people[1]("PUT", "/api/learn/leaderboard", json={"on": False}), 204)
    assert extras(people[0])["teams"][0] == {"name": "Night shift", "ranks": [], "enough": False}


def test_somebody_under_18_never_appears(school) -> None:
    turn_on(school)
    people = [school.learner() for _ in range(5)]
    young = make_user(school.org, "worker", status="invited", is_minor=True, display_name="Young")
    ids = [str(p.user.id) for p in people] + [str(young.id)]
    ok(school.lead("POST", "/api/groups", json={"name": "Class", "member_ids": ids}), 201)
    with session_scope(school.org) as db:
        # Written straight into the tables, as a fault or an import could.
        db.add(LeaderboardMember(tenant_id=school.org, user_id=young.id, joined_at=utcnow()))
        engagement.store.add_points(db, young.id, "step", uuid.uuid4(), 999, utcnow().date())
        db.flush()
        for kind in ("step", "course", "card"):
            engagement.reward(db, young.id, kind, uuid.uuid4())
        assert db.query(PointEntry).filter_by(user_id=young.id).count() == 1
        assert not any(engagement._may(db, young.id, s) for s in ALL)
    for p in people:
        ok(p("PUT", "/api/learn/leaderboard", json={"on": True}), 204)
    ranks = extras(people[0])["teams"][0]["ranks"]
    assert len(ranks) == 5 and "Young" not in [r["name"] for r in ranks]


def test_short_cards(school) -> None:
    turn_on(school)
    ask = {
        "kind": "single", "prompt": "Which glove?", "explanation": "Leather burns.",
        "choices": [{"text": "Heat glove", "right": True}, {"text": "Leather glove"}],
    }  # fmt: skip
    body = {"title": "Hot parts", "text": "Use the heat glove.", "language": "en", "question": ask}
    card = ok(school.lead("POST", "/api/feed-cards", json=body), 201)["id"]
    who = school.learner()
    assert ok(who("GET", "/api/learn/feed")) == []
    state = f"/api/feed-cards/{card}/state"
    ok(school.lead("POST", state, json={"state": "published", "row_version": 1}), 204)
    r = school.lead("PUT", f"/api/feed-cards/{card}", json=body | {"row_version": 2})
    assert code(r) == (409, "card_published")
    with pytest.raises(IntegrityError, match="cannot be changed"), session_scope(school.org) as db:
        db.execute(text("UPDATE core.feed_cards SET text = 'x'"))

    assert ok(who("GET", "/api/learn/feed?language=hi")) == []
    sent = who("GET", "/api/learn/feed")
    [shown] = ok(sent)
    assert "right" not in sent.text and "burns" not in sent.text
    wrong = next(c["id"] for c in shown["question"]["choices"] if "Leather" in c["text"])
    answer = {"answer": {"question_id": shown["question"]["id"], "choices": [wrong]}}
    path = f"/api/learn/feed/{card}"
    told = ok(who("POST", path, json=answer))
    assert told == {"right": False, "answer": "Heat glove", "explanation": "Leather burns."}
    ok(who("POST", path, json=answer))
    assert ok(who("GET", "/api/learn/feed")) == []
    assert extras(who)["points"] == 5
    [listed] = ok(school.lead("GET", "/api/feed-cards"))
    assert (listed["seen"], listed["right"], listed["question"]["prompt"]) == (1, 0, "Which glove?")
    ok(school.lead("POST", state, json={"state": "archived", "row_version": 2}), 204)
    assert code(who("POST", path, json=answer)) == (404, "not_found")


def test_a_question_is_seen_by_others_only_after_somebody_answers(school) -> None:
    turn_on(school)
    course = school.live()
    asker, other, outsider = school.learner(), school.learner(), school.learner()
    school.enrol(course, asker, other)
    path = f"/api/learn/courses/{course['id']}/questions"
    ok(asker("POST", path, json={"text": "Which valve is first?"}), 204)
    assert [q["state"] for q in ok(asker("GET", path))] == ["waiting"]
    assert ok(other("GET", path)) == []
    assert code(outsider("GET", path)) == (404, "not_found")

    [waiting] = ok(school.lead("GET", "/api/course-questions"))
    answer = f"/api/course-questions/{waiting['id']}"
    r = school.lead("POST", answer, json={"state": "shown"})
    assert code(r) == (422, "answer_missing")
    # An instructor answers only the people they teach.
    trainer = school.reader(None, "instructor")
    good = {"state": "shown", "answer": "V-12."}
    assert ok(trainer("GET", "/api/course-questions")) == []
    assert code(trainer("POST", answer, json=good)) == (404, "not_found")
    ok(school.lead("POST", answer, json=good), 204)
    seen = other("GET", path)
    assert [(q["answer"], q["mine"]) for q in ok(seen)] == [("V-12.", False)]
    assert waiting["learner"] not in seen.text
    ok(school.lead("POST", answer, json={"state": "hidden"}), 204)
    assert ok(other("GET", path)) == []
    assert audit_of(school.org, "question.moderated") == [{"state": "shown"}, {"state": "hidden"}]


def test_nobody_answers_their_own_question(school) -> None:
    turn_on(school)
    course = school.live()
    me = ok(school.lead("GET", "/api/me"))["id"]
    body = {"user_ids": [me]}
    ok(school.lead("POST", f"/api/courses/{course['id']}/people", json=body))
    path = f"/api/learn/courses/{course['id']}/questions"
    ok(school.lead("POST", path, json={"text": "Is this right?"}), 204)
    [mine] = ok(school.lead("GET", "/api/course-questions"))
    good = {"state": "shown", "answer": "Yes."}
    r = school.lead("POST", f"/api/course-questions/{mine['id']}", json=good)
    assert code(r) == (403, "own_work")


def test_cards_and_questions_of_another_client_do_not_exist(school) -> None:
    turn_on(school)
    theirs = School(school.client)
    turn_on(theirs)
    body = {"title": "x", "text": "x", "language": "en"}
    card = ok(school.lead("POST", "/api/feed-cards", json=body), 201)["id"]
    go = {"state": "published", "row_version": 1}
    r = theirs.lead("POST", f"/api/feed-cards/{card}/state", json=go)
    assert code(r) == (404, "not_found")
    ok(school.lead("POST", f"/api/feed-cards/{card}/state", json=go), 204)
    stranger = theirs.learner()
    assert ok(stranger("GET", "/api/learn/feed")) == []
    assert code(stranger("POST", f"/api/learn/feed/{card}", json={})) == (404, "not_found")


def test_counting_days() -> None:
    today = date(2027, 3, 1)
    back = [today - timedelta(days=n) for n in range(10)]
    assert in_a_row(set(), today) == 0
    assert in_a_row(set(back[:3]), today) == 3
    assert in_a_row(set(back[1:3]), today) == 2  # today is not over yet
    assert in_a_row(set(back[2:5]), today) == 0
    assert longest([*back[:2], *back[4:8]]) == 4
