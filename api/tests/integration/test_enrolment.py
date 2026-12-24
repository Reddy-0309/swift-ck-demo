"""P4.6: groups, paths, prerequisites, rules, imports and reminders."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.core.db import session_scope, worker_engine
from app.core.security import utcnow
from app.models import Enrolment, MailMessage, Reminder
from app.services.learn import enrolment
from app.services.learn.enrolment import reminder_kind
from tests.school import School, enrolments_of, lesson
from tests.team import audit_of, code, ok, run_jobs


def finish(school: School, who, course) -> None:  # type: ignore[no-untyped-def]
    ok(who("POST", f"/api/learn/courses/{course['id']}/start"), 204)
    ok(who("POST", f"{school.step(who, course)}/done"), 204)


def path_of(school: School, code_: str, *courses: dict):  # type: ignore[no-untyped-def,type-arg]
    body = {"code": code_, "title": code_, "course_ids": [c["id"] for c in courses]}
    return school.lead("POST", "/api/paths", json=body)


def test_groups_and_people_are_added_once(school) -> None:
    course = school.live()
    one, two = school.learner(), school.learner()
    group = school.group("Batch A", [one, two])
    body = {"group_ids": [group], "user_ids": [str(one.user.id)], "due_on": "2027-01-10"}
    path = f"/api/courses/{course['id']}/people"
    assert ok(school.lead("POST", path, json=body)) == {"added": 2, "unchanged": 0}
    assert ok(school.lead("POST", path, json=body)) == {"added": 0, "unchanged": 2}
    rows = ok(school.lead("GET", path))
    assert sorted(r["source"] for r in rows) == ["group", "staff"]
    assert {r["due_on"] for r in rows} == {"2027-01-10"}
    r = school.lead("POST", path, json={"user_ids": [str(uuid.uuid4())]})
    assert code(r) == (404, "not_found")
    ok(school.lead("DELETE", f"/api/enrolments/{rows[0]['enrolment_id']}"), 204)
    assert len(ok(school.lead("GET", path))) == 1
    assert ok(school.lead("POST", path, json=body)) == {"added": 1, "unchanged": 1}


def test_prerequisites_hold_a_course_back(school) -> None:
    first, second = school.live(), school.live()
    ok(school.settings(second, requires=[first["id"]]))
    who = school.learner()
    school.enrol(first, who, start=False)
    school.enrol(second, who, start=False)
    start = f"/api/learn/courses/{second['id']}/start"
    assert code(who("POST", start)) == (409, "prerequisites")
    assert [w["id"] for w in school.seen(who, second)["waits_for"]] == [first["id"]]
    finish(school, who, first)
    assert school.seen(who, second)["waits_for"] == []
    ok(who("POST", start), 204)


def test_cycles_are_rejected_in_every_combination(school) -> None:
    a, b, c = school.live(), school.live(), school.live()
    assert code(school.settings(a, requires=[a["id"]])) == (422, "cycle")
    ok(school.settings(b, requires=[a["id"]]))
    ok(school.settings(c, requires=[b["id"]]))
    assert code(school.settings(a, requires=[c["id"]])) == (422, "cycle")
    # The order of a path counts too.
    assert code(path_of(school, "P1", c, a)) == (422, "cycle")
    ok(path_of(school, "P2", a, b, c), 201)
    d = school.live()
    ok(path_of(school, "P3", c, d), 201)
    assert code(school.settings(a, requires=[d["id"]])) == (422, "cycle")
    assert code(path_of(school, "P4", d, d)) == (422, "duplicate_course")
    # Nothing of the refused changes was kept.
    assert ok(school.lead("GET", f"/api/courses/{a['id']}"))["requires"] == []
    assert [p["code"] for p in ok(school.lead("GET", "/api/paths"))][::-1] == ["P2", "P3"]


def test_a_path_sets_the_order_and_grows(school) -> None:
    a, b, c = school.live(), school.live(), school.live()
    path = ok(path_of(school, "ONBOARD", a, b), 201)["id"]
    who, alone = school.learner(), school.learner()
    body = {"user_ids": [str(who.user.id)]}
    assert ok(school.lead("POST", f"/api/paths/{path}/people", json=body))["added"] == 1
    school.enrol(b, alone)  # not on the path, so nothing to wait for
    assert code(who("POST", f"/api/learn/courses/{b['id']}/start")) == (409, "prerequisites")
    finish(school, who, a)
    ok(who("POST", f"/api/learn/courses/{b['id']}/start"), 204)
    change = {
        "code": "ONBOARD", "title": "x", "row_version": 1,
        "course_ids": [a["id"], b["id"], c["id"]],
    }  # fmt: skip
    ok(school.lead("PUT", f"/api/paths/{path}", json=change))
    assert len(ok(who("GET", "/api/learn"))["mine"]) == 3


# ---------------------------------------------------------------------------- rules


def rules(school: School) -> int:
    with session_scope(school.org, worker_engine()) as db:
        return enrolment.run_rules(db)


def test_rules_find_people_and_add_them_once(school) -> None:
    course = school.live()
    match = {"work_role": "operator", "department": "Filling", "location": "Pune"}
    hit = school.learner(**match, hired_on=date(2026, 6, 1))
    for other in (
        {**match, "work_role": "welder"}, {**match, "department": "Stores"},
        {**match, "location": "Goa"}, match, {**match, "hired_on": date(2025, 1, 1)},
        {**match, "hired_on": date(2026, 6, 1), "status": "suspended"},
    ):  # fmt: skip
        if other.get("status"):
            from tests.conftest import make_user

            make_user(school.org, "worker", **other)
        else:
            school.learner(**other)
    body = {
        "name": "New operators", "course_id": course["id"], "work_roles": ["Operator"],
        "departments": ["filling"], "locations": ["Pune"], "hired_from": "2026-01-01",
        "due_days": 14,
    }  # fmt: skip
    r = ok(school.lead("POST", "/api/enrolment-rules/match", json=body))
    assert r == {"people": 1, "names": ["Test Person"]}
    assert enrolments_of(school.org) == []
    rule = ok(school.lead("POST", "/api/enrolment-rules", json=body), 201)["id"]
    assert run_jobs(school.org) == ["learn.rules"]
    [row] = enrolments_of(school.org)
    assert (row.user_id, row.source) == (hit.user.id, "rule")
    assert (row.due_on - utcnow().date()).days in (13, 14, 15)
    assert (rules(school), rules(school)) == (0, 0)
    assert len(audit_of(school.org, "enrolment.added")) == 1

    # A person whom staff removed stays removed.
    ok(school.lead("DELETE", f"/api/enrolments/{row.id}"), 204)
    assert rules(school) == 0
    # A new colleague is found by the next hourly run. A stopped rule finds nobody.
    school.learner(**match, hired_on=date(2026, 9, 1))
    assert rules(school) == 1
    ok(
        school.lead(
            "PUT", f"/api/enrolment-rules/{rule}", json={**body, "active": False, "row_version": 1}
        )
    )
    school.learner(**match, hired_on=date(2026, 9, 2))
    assert rules(school) == 0
    ok(school.lead("DELETE", f"/api/enrolment-rules/{rule}"), 204)


def test_a_rule_for_a_path_and_two_runs_at_the_same_moment(school) -> None:
    from concurrent.futures import ThreadPoolExecutor

    a, b = school.live(), school.live()
    path = ok(path_of(school, "P", a, b), 201)["id"]
    for _ in range(5):
        school.learner(department="Lab")
    body = {"name": "Lab", "path_id": path, "departments": ["Lab"]}
    ok(school.lead("POST", "/api/enrolment-rules", json=body), 201)
    with ThreadPoolExecutor(2) as pool:
        added = sum(pool.map(lambda _: rules(school), range(2)))
    assert added == 5
    assert len(enrolments_of(school.org)) == 10
    assert len(audit_of(school.org, "path.joined")) == 5
    r = school.lead("POST", "/api/enrolment-rules", json={"name": "Both", "path_id": path,
                                                          "course_id": a["id"]})  # fmt: skip
    assert code(r) == (422, "invalid")


# ---------------------------------------------------------------------------- import


def send(school: School, text: str, *, dry_run: bool = False):  # type: ignore[no-untyped-def]
    return school.lead("POST", "/api/enrolments/import", json={"csv": text, "dry_run": dry_run})


def test_import_tries_first_and_then_does_exactly_that(school) -> None:
    course, other = school.live(), school.live()
    path = ok(path_of(school, "ALL", course, other), 201)
    assert path["id"]
    one, two = school.learner(), school.learner()
    course_code = course["code"]
    text = (
        "\ufeffLogin;Course;Due_on\r\n"
        f"{one.user.login.upper()};{course_code.lower()};2027-02-01\r\n\r\n{two.user.login};ALL;\r\n"
    )
    tried = ok(send(school, text, dry_run=True))
    assert tried == {"rows": 2, "added": 2, "unchanged": 0, "applied": False, "problems": []}
    assert enrolments_of(school.org) == []
    assert audit_of(school.org, "enrolment.added") == []
    done = ok(send(school, text))
    assert done == {**tried, "applied": True}
    assert len(enrolments_of(school.org)) == 3
    assert ok(send(school, text))["unchanged"] == 2
    assert audit_of(school.org, "enrolment.imported")[0] == {"rows": 2, "added": 2}


def test_import_errors_name_their_rows_and_change_nothing(school) -> None:
    course, draft = school.live(), school.course()
    one = school.learner()
    login, good = one.user.login, course["code"]
    text = (
        f"login,course,due_on\n{login},{good},\n{login},{good},\nnobody,{good},\n{login},NOPE,\n"
        f'{login},{draft["code"]},\n{login},{good},01/02/2027\n,{good},\n"=cmd()",{good},\n'
    )
    expected = [
        (3, "duplicate"), (4, "unknown_login"), (5, "unknown_course"),
        (6, "course_not_published"), (7, "bad_date"), (8, "missing"), (9, "unknown_login"),
    ]  # fmt: skip
    for dry_run in (True, False):
        r = ok(send(school, text, dry_run=dry_run))
        assert [(p["row"], p["code"]) for p in r["problems"]] == expected
        assert (r["rows"], r["applied"]) == (8, False)
        assert enrolments_of(school.org) == []
    assert code(send(school, "")) == (422, "empty_file")
    assert code(send(school, "name,course\n")) == (422, "bad_header")


def test_import_does_not_know_people_of_another_organisation(school, client) -> None:
    other = School(client)
    course, stranger = school.live(), other.learner()
    r = ok(send(school, f"login,course\n{stranger.user.login},{course['code']}\n"))
    assert [p["code"] for p in r["problems"]] == ["unknown_login"]


# ---------------------------------------------------------------------------- reminders


@pytest.mark.parametrize(
    ("moment", "zone", "due", "kind"),
    [
        # 08:00 in New York is 12:00 UTC in summer and 13:00 in winter.
        ("2026-10-31T12:30", "America/New_York", "2026-11-01", "day"),
        ("2026-11-02T12:30", "America/New_York", "2026-11-03", None),
        ("2026-11-02T13:30", "America/New_York", "2026-11-03", "day"),
        # The clocks change on the due date itself: still counted in days, not in hours.
        ("2027-03-13T14:00", "America/New_York", "2027-03-14", "day"),
        ("2027-03-28T06:30", "Europe/Berlin", "2027-03-28", "day"),
        ("2027-03-27T06:30", "Europe/Berlin", "2027-03-28", None),
        # India is already on the next day.
        ("2026-12-01T20:00", "Asia/Kolkata", "2026-12-02", None),
        ("2026-12-02T02:29", "Asia/Kolkata", "2026-12-04", None),
        ("2026-12-02T02:31", "Asia/Kolkata", "2026-12-04", "week"),
        ("2026-12-02T10:00", "Asia/Kolkata", "2026-12-09", "week"),
        ("2026-12-02T10:00", "Asia/Kolkata", "2026-12-10", None),
        ("2026-12-02T10:00", "Asia/Kolkata", "2026-12-01", "overdue"),
        ("2026-12-02T10:00", "Asia/Kolkata", "2026-11-10", None),
        ("2026-12-02T15:00", "Asia/Kolkata", "2026-12-02", None),
    ],
)
def test_when_a_reminder_is_due(moment: str, zone: str, due: str, kind: str | None) -> None:
    now = datetime.fromisoformat(moment).replace(tzinfo=UTC)
    assert reminder_kind(date.fromisoformat(due), now, zone) == kind


def test_each_reminder_goes_out_once(school) -> None:
    course = school.live(lesson())
    mailed, silent, done = (
        school.learner(email="a@example.invalid"), school.learner(),
        school.learner(email="b@example.invalid"),
    )  # fmt: skip
    noon = datetime(2027, 1, 4, 6, 30, tzinfo=UTC)  # midday in India
    school.enrol(course, mailed, silent, done, due_on="2027-01-10")
    ok(done("POST", f"{school.step(done, course)}/done"), 204)

    def remind(days: float) -> int:
        with session_scope(school.org, worker_engine()) as db:
            return enrolment.remind(db, noon + timedelta(days=days))

    assert [remind(d) for d in (0, 0.1, 1, 5, 5.1, 6, 7, 8, 40)] == [1, 0, 0, 1, 0, 0, 1, 0, 0]
    with session_scope(school.org) as db:
        assert sorted(k for (k,) in db.query(Reminder.kind)) == ["day", "overdue", "week"]
        messages = list(db.query(MailMessage))
        assert len(messages) == 3
        row = db.query(Enrolment).filter(Enrolment.user_id == mailed.user.id).one()
        row.due_on = date(2027, 2, 1)
    # A new date starts again.
    assert remind(23) == 1
