"""P6.2: reaction, learning, behaviour and results."""

from __future__ import annotations

import csv
import io
import uuid
from collections import Counter
from datetime import date, timedelta
from typing import Any

import psycopg
import pytest

from app.core.db import session_scope
from app.core.security import utcnow
from app.repositories import impact as store
from tests.conftest import DB, SUPER, Client, make_user
from tests.integration.test_resolve import ask
from tests.school import School, lesson
from tests.studio import sql
from tests.team import audit_of, code, ok

QUESTION = {
    "kind": "single", "prompt": "What comes first?", "explanation": "",
    "choices": [{"text": "Valve", "right": True}, {"text": "Pump", "right": False}],
}  # fmt: skip


def execute(statement: str, *values: Any) -> None:
    """Without triggers, because a test moves time. Check constraints still hold."""
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        c.execute("SET session_replication_role = replica")
        c.execute(statement, values)  # type: ignore[arg-type]


def quiz(school: School, title: str, measures: str, **more: Any) -> dict[str, Any]:
    bank = school.bank(QUESTION, {**QUESTION, "prompt": "What comes last?"})
    body = {"kind": "quiz", "shuffle": False, "pass_percent": 100, "measures": measures, **more}
    return {"title": title, "body": body, "bank_id": bank}


def take(school: School, who: Client, course: dict[str, Any], index: int, right: int) -> Any:
    """Answer the quiz with the first ``right`` questions correct."""
    path = school.step(who, course, index)
    asked = ok(who("POST", f"{path}/quiz"))["asked"]
    answers = [
        {"question_id": q["id"], "choices": [q["choices"][0 if i < right else 1]["id"]]}
        for i, q in enumerate(asked)
    ]
    return ok(who("POST", f"{path}/quiz/answers", json={"answers": answers}))


def report(school: School, course: dict[str, Any], **params: Any) -> dict[str, Any]:
    out: dict[str, Any] = ok(
        school.lead("GET", f"/api/impact/courses/{course['id']}", params=params)
    )
    return out


def yesterday(org: str, days: int = 1) -> None:
    """Move what happened into the figures, which end with yesterday."""
    for table, columns in {
        "enrolments": ("started_at", "completed_at"),
        "step_attempts": ("finished_at",),
        "knowledge_events": ("at",),
        "knowledge_needs": ("at",),
    }.items():
        moved = ", ".join(f"{c} = {c} - interval '{days} days'" for c in columns)
        execute(f"UPDATE core.{table} SET {moved} WHERE tenant_id = %s", org)
    execute(
        "UPDATE core.survey_answers SET released_on = released_on - %s WHERE tenant_id = %s",
        days, org,
    )  # fmt: skip


@pytest.fixture(autouse=True)
def mid_quarter(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tests must also pass on the first day of a quarter."""
    from app.services.impact import periods, reports

    now = utcnow()
    start = date(now.year, (now.month - 1) // 3 * 3 + 1, 1)
    if (now.date() - start).days < 50:
        # Let one quarter reach back far enough. The report itself is unchanged.
        real = periods.period

        def longer(db: Any, name: str | None = None) -> periods.Period:
            p = real(db, name)
            return periods.Period(p.name, p.first - timedelta(days=60), p.last, p.zone)

        if name := periods.name_of(now.date()):
            monkeypatch.setattr(
                reports.periods, "period",
                lambda db, q=None: longer(db, q) if q in (None, name) else real(db, q),
            )  # fmt: skip


# ---------------------------------------------------------------------------- learning


def test_before_and_after_and_every_total_match_the_source(school: School) -> None:
    course = school.live(quiz(school, "Start", "before"), lesson(), quiz(school, "End", "after"))
    people = [
        school.learner(department="Yard" if i < 5 else "Office" if i < 7 else None)
        for i in range(8)
    ]
    school.enrol(course, *people)
    for i, who in enumerate(people):
        # A quiz before the training is never failed, so it cannot keep somebody out.
        assert take(school, who, course, 0, right=0 if i else 1)["passed"]
        ok(who("POST", school.step(who, course, 1) + "/done"), 204)
        if i == 7:
            assert not take(school, who, course, 2, right=1)["passed"]
        assert take(school, who, course, 2, right=2)["passed"]
    assert report(school, course)["completed"] == 0  # today is not counted yet
    yesterday(school.org)
    r = report(school, course)
    assert (r["started"], r["completed"]) == (8, 8)
    [(started, done)] = sql(
        "SELECT count(started_at), count(completed_at) FROM core.enrolments WHERE tenant_id = %s",
        school.org,
    )
    assert (started, done) == (r["started"], r["completed"])
    # Two in the office, one without a department: with them goes the yard, or 8 - 5 would tell.
    assert {d["name"]: d["people"] for d in r["departments"]} == {
        "Yard": None, "Office": None, None: None
    }  # fmt: skip
    # Before: one of eight had half. After: seven of eight had all at the first try, one had half.
    assert r["gain"] == {"people": 8, "before": 6, "after": 94}
    items = {(i["step"], i["prompt"]): i for i in r["items"]}
    assert items["End", "What comes first?"]["right"] == 100
    assert items["End", "What comes last?"]["right"] == 88
    assert items["Start", "What comes first?"]["answers"] == 8
    stored = sql(
        "SELECT value::text FROM core.step_attempts, jsonb_each(state->'right')"
        " WHERE tenant_id = %s AND number = 1",
        school.org,
    )
    assert Counter(v for (v,) in stored)["true"] == round(
        sum(i["right"] * i["answers"] / 100 for i in r["items"])
    )
    row = next(c for c in ok(school.lead("GET", "/api/impact"))["courses"] if c["id"] == r["id"])
    assert (row["started"], row["completed"], row["gain"]) == (8, 8, 88)
    for part in ("gain", "items", "completed", "hidden"):
        assert len(r["definitions"][part]) > 40


def test_a_small_group_shows_nothing_about_anybody(school: School) -> None:
    course = school.live(quiz(school, "Start", "before"), quiz(school, "End", "after"))
    people = [school.learner() for _ in range(4)]
    school.enrol(course, *people)
    for who in people:
        take(school, who, course, 0, right=0)
        take(school, who, course, 1, right=2)
    yesterday(school.org)
    r = report(school, course)
    assert (r["started"], r["completed"]) == (None, None)
    assert [d["people"] for d in r["departments"]] == [None]
    assert r["gain"] == {"people": None, "before": None, "after": None}
    assert all((i["answers"], i["right"]) == (None, None) for i in r["items"])


def test_people_under_18_are_never_counted(school: School) -> None:
    course = school.live()
    people = [school.learner() for _ in range(5)]
    school.enrol(course, *people)
    yesterday(school.org)
    assert report(school, course)["started"] == 5
    young = people[0].user.id  # type: ignore[attr-defined]
    execute("UPDATE core.users SET status = 'suspended', is_minor = true WHERE id = %s", young)
    assert report(school, course)["started"] is None


# ---------------------------------------------------------------------------- reaction


def survey(school: School, course: dict[str, Any]) -> dict[str, Any]:
    body = {
        "questions": [
            {"kind": "rating", "text": "How useful was it?"},
            {"kind": "text", "text": "What was missing?"},
        ]
    }
    out: dict[str, Any] = ok(school.lead("PUT", f"/api/courses/{course['id']}/survey", json=body))
    return out


def test_survey_answers_arrive_together_and_without_a_name(school: School) -> None:
    course = school.live()
    made = survey(school, course)
    rating, text = (q["key"] for q in made["questions"])
    people = [school.learner() for _ in range(6)]
    path = f"/api/learn/courses/{course['id']}/survey"
    assert people[0]("GET", path).status_code == 404
    school.enrol(course, *people)
    assert ok(people[0]("GET", path))["state"] == "later"
    reply = {"ratings": {rating: 4}, "texts": {text: "=More photos"}}
    assert code(people[0]("POST", path, json=reply)) == (409, "survey_later")

    def results() -> dict[str, Any]:
        found: dict[str, Any] = report(school, course)["survey"][0]
        return found

    for n, who in enumerate(people, 1):
        ok(who("POST", school.step(who, course) + "/done"), 204)
        assert ok(who("GET", path))["state"] == "open"
        assert code(who("POST", path, json={"ratings": {text: 4}})) == (422, "survey_changed")
        assert code(who("POST", path, json={})) == (422, "nothing_answered")
        ok(who("POST", path, json=reply), 204)
        assert ok(who("GET", path))["state"] == "answered"
        assert code(who("POST", path, json=reply)) == (409, "survey_answered")
        execute(
            "UPDATE core.survey_answers SET released_on = released_on - 1"
            " WHERE tenant_id = %s AND released_on = current_date", school.org,
        )  # fmt: skip
        # Four are waiting. The fifth lets all in. The sixth waits again, so 5 never becomes 6.
        assert results()["answers"] == (0 if n < 5 else 5)
    assert results()["mean"] == 4.0
    assert report(school, course)["survey"][1]["comments"] == ["=More photos"] * 5
    columns = sql(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'survey_answers'"
    )
    assert {c for (c,) in columns} == {"id", "tenant_id", "survey_id", "answers", "released_on"}
    logged = sql("SELECT action FROM core.audit_entries WHERE tenant_id = %s", school.org)
    assert not [a for (a,) in logged if "answer" in a]


def test_new_words_make_a_new_question(school: School) -> None:
    course = school.live()
    made = survey(school, course)
    body = {"questions": made["questions"], "row_version": made["row_version"]}
    body["questions"][1] = {**body["questions"][1], "text": "What was too long?"}
    path = f"/api/courses/{course['id']}/survey"
    changed = ok(school.lead("PUT", path, json=body))
    assert changed["questions"][0]["key"] == made["questions"][0]["key"]
    assert changed["questions"][1]["key"] != made["questions"][1]["key"]
    assert code(school.lead("PUT", path, json=body)) == (409, "stale")


# ---------------------------------------------------------------------------- behaviour


def checklist(school: School, course: dict[str, Any] | None = None) -> dict[str, Any]:
    body = {
        "title": "At the pump", "language": "en", "course_id": course["id"] if course else None,
        "items": [{"text": "Closes the valve first"}, {"text": "Waits"}],
    }  # fmt: skip
    made = ok(school.lead("POST", "/api/checklists", json=body), 201)["id"]
    out: dict[str, Any] = next(
        c for c in ok(school.lead("GET", "/api/checklists")) if c["id"] == made
    )
    return out


def seen(what: dict[str, Any], who: Client, *results: str, ago: int = 0) -> dict[str, Any]:
    keys = [i["key"] for i in what["items"]]
    return {
        "checklist_id": what["id"], "user_id": str(who.user.id),  # type: ignore[attr-defined]
        "day": str(utcnow().date() - timedelta(days=ago)),
        "results": dict(zip(keys, results, strict=False)),
    }  # fmt: skip


def test_managers_observe_only_their_own_team(school: School) -> None:
    mine, other = school.learner(), school.learner()
    boss = school.reader(None, "manager")
    school.group("Yard", [mine], [boss])
    what = checklist(school)
    note = {**seen(what, mine, "yes", "no"), "note": "Calm"}
    ok(boss("POST", "/api/team/observations", json=note), 201)
    refused = boss("POST", "/api/team/observations", json=seen(what, other, "yes", "no"))
    assert code(refused) == (403, "not_your_team")
    path = f"/api/team/{other.user.id}/observations"  # type: ignore[attr-defined]
    assert code(boss("GET", path)) == (403, "not_your_team")
    early = seen(what, mine, "yes", "no", ago=40)
    assert code(boss("POST", "/api/team/observations", json=early)) == (422, "bad_day")
    part = seen(what, mine, "yes")
    assert code(boss("POST", "/api/team/observations", json=part)) == (409, "checklist_changed")
    assert mine("GET", "/api/team").status_code == 403
    rows = ok(boss("GET", f"/api/team/{mine.user.id}/observations"))  # type: ignore[attr-defined]
    assert [(r["yes"], r["no"], r["note"], r["mine"]) for r in rows] == [(1, 1, "Calm", True)]
    assert [t["observations"] for t in ok(boss("GET", "/api/team"))] == [1]
    assert "Calm" not in str(audit_of(school.org, "observation.recorded"))


def test_observations_before_and_after_the_course(school: School) -> None:
    course = school.live()
    what = checklist(school, course)
    people = [school.learner() for _ in range(5)]
    boss = school.reader(None, "manager")
    school.group("Yard", people, [boss])
    school.enrol(course, *people)
    for who in people:
        for results, ago in ((("no", "na"), 20), (("yes", "na"), 18), (("no", "na"), 15)):
            sent = seen(what, who, *results, ago=ago)
            ok(boss("POST", "/api/team/observations", json=sent), 201)
        ok(who("POST", school.step(who, course) + "/done"), 204)
    yesterday(school.org, days=10)
    for i, who in enumerate(people):
        sent = seen(what, who, "yes" if i else "no", "yes", ago=2)
        ok(boss("POST", "/api/team/observations", json=sent), 201)
    [found] = report(school, course)["observed"]
    first, second = found["items"]
    # The last observation on each side counts, and each person counts once.
    assert (first["people_before"], first["before"]) == (5, 0)
    assert (first["people_after"], first["after"]) == (5, 80)
    # "Not seen" says nothing, so nobody counts.
    assert (second["people_before"], second["before"], second["after"]) == (0, None, 100)


def test_guides_used_at_work_after_the_course(school: School) -> None:
    guide = school.publish()
    key = ok(school.author("GET", f"/api/guides/{guide['guide_id']}"))["key"]
    course = school.live(lesson(guide_ids=[guide["guide_id"]]))
    people = [school.learner(work_role="operator") for _ in range(12)]
    school.enrol(course, *people)
    for who in people:
        ok(who("POST", school.step(who, course) + "/done"), 204)
    yesterday(school.org, days=31)

    def read(who: Client) -> None:
        ok(who("GET", f"/api/knowledge/guides/{key}", params={"language": "en"}))

    for who in people[:6]:
        read(who)
    execute(
        "UPDATE core.knowledge_events SET at = at - interval '10 days' WHERE tenant_id = %s",
        school.org,
    )
    assert sql(
        "SELECT count(DISTINCT actor) FROM core.knowledge_events WHERE tenant_id = %s"
        " AND object_id = %s", school.org, guide["guide_id"],
    ) == [(6,)]  # fmt: skip
    got = report(school, course)["transfer"]
    assert got == {"guides": 1, "people": 12, "used_before": 0, "used_after": 6}
    for who in people[6:9]:
        read(who)
    execute(
        "UPDATE core.knowledge_events SET at = at - interval '10 days'"
        " WHERE tenant_id = %s AND at > now() - interval '1 day'", school.org,
    )  # fmt: skip
    # Nine did, so three did not. Three is a small group.
    assert report(school, course)["transfer"]["used_after"] is None


# ---------------------------------------------------------------------------- who is stuck


def test_who_is_stuck_and_one_nudge_a_week(school: School) -> None:
    course = school.live(quiz(school, "Q", "", attempts=3))
    failing, late, fine, quiet = (school.learner(email=f"{n}@x.test") for n in "abcd")
    boss = school.reader(None, "manager")
    school.group("Yard", [failing, late, fine, quiet], [boss])
    school.enrol(course, failing, fine, quiet)
    due = str(utcnow().date() - timedelta(days=2))
    school.enrol(course, late, start=False, due_on=due)
    for _ in range(3):
        take(school, failing, course, 0, right=0)
    execute(
        "UPDATE core.enrolments SET started_at = started_at - interval '20 days'"
        " WHERE user_id = %s", quiet.user.id,  # type: ignore[attr-defined]
    )  # fmt: skip
    team = ok(boss("GET", "/api/team"))
    signs = {t["user_id"]: [x for c in t["stuck"] for x in c["signs"]] for t in team}
    assert signs == {
        str(failing.user.id): ["no_attempts"], str(late.user.id): ["overdue"],  # type: ignore[attr-defined]
        str(quiet.user.id): ["quiet"], str(fine.user.id): [],  # type: ignore[attr-defined]
    }  # fmt: skip
    stuck = next(t for t in team if t["user_id"] == str(quiet.user.id))["stuck"][0]  # type: ignore[attr-defined]
    path = f"/api/team/nudges/{stuck['enrolment_id']}"
    ok(boss("POST", path), 204)
    assert code(boss("POST", path)) == (409, "nudged_already")
    sent = "SELECT template FROM core.mail_messages WHERE tenant_id = %s"
    assert sql(sent, school.org) == [("nudge",)]
    assert school.seen(quiet, course)["nudged_at"]
    assert school.reader(None, "manager")("POST", path).status_code == 404

    # Somebody under 18 is not watched at all.
    execute(
        "UPDATE core.users SET status = 'suspended', is_minor = true WHERE id = %s",
        quiet.user.id,  # type: ignore[attr-defined]
    )
    assert str(quiet.user.id) not in {t["user_id"] for t in ok(boss("GET", "/api/team"))}  # type: ignore[attr-defined]
    assert boss("POST", path).status_code == 404


# ---------------------------------------------------------------------------- results


def test_business_figures_come_in_by_file(school: School) -> None:
    course = school.live()
    kpi = {"code": "DAMAGE", "name": "Damaged parcels", "unit": "%", "better": "down",
           "course_id": course["id"]}  # fmt: skip
    ok(school.lead("POST", "/api/kpis", json=kpi), 201)
    assert code(school.lead("POST", "/api/kpis", json=kpi)) == (409, "code_taken")
    last = utcnow().date().replace(day=1) - timedelta(days=1)

    def send(*rows: tuple[str, str, str], dry_run: bool = False) -> Any:
        out = io.StringIO()
        csv.writer(out).writerows([("code", "month", "value"), *rows])
        body = {"text": out.getvalue(), "dry_run": dry_run}
        return ok(school.lead("POST", "/api/kpis/import", json=body))

    month = f"{last:%Y-%m}"
    assert send(("damage", month, "4.5"), dry_run=True)["changed"] == 1
    assert ok(school.lead("GET", "/api/kpis"))[0]["values"] == []
    wrong = send(
        ("DAMAGE", month, "4.5"), ("DAMAGE", month, "5"), ("NOPE", month, "1"),
        ("DAMAGE", "2199-01", "1"), ("DAMAGE", month[:4], "1"), ("DAMAGE", "2025-01", "1,234"),
        ("DAMAGE", "2025-02", "nan"),
    )  # fmt: skip
    assert not wrong["applied"]
    assert [p["code"] for p in wrong["problems"]] == [
        "duplicate", "unknown_code", "in_the_future", "bad_month", "bad_number", "bad_number",
    ]  # fmt: skip
    assert ok(school.lead("GET", "/api/kpis"))[0]["values"] == []
    assert send(("DAMAGE", month, "4.5"))["changed"] == 1
    again = send(("DAMAGE", month, "4.5"))
    assert (again["applied"], again["changed"]) == (True, 0)
    send(("DAMAGE", month, "-3"))
    [shown] = report(school, course)["kpis"]
    assert shown["values"] == [{"month": f"{month}-01", "value": -3}]
    assert "prove" in report(school, course)["definitions"]["kpis"]


def test_unanswered_needs_are_grouped_without_their_words(school: School) -> None:
    who = school.learner()
    for asked in ({"query": "Where is my locker 9876543210"}, {"task_id": "no.such.task"}):
        for _ in range(2):
            ask(who, school.org, **asked)
    yesterday(school.org)
    out = ok(school.lead("GET", "/api/impact"))
    [(needs,)] = sql("SELECT count(*) FROM core.knowledge_needs WHERE tenant_id = %s", school.org)
    assert out["unanswered"] == needs == sum(n["times"] for n in out["needs"]) == 4
    assert {n["about"] for n in out["needs"]} == {"", "no.such.task"}
    assert "locker" not in str(out)


# ---------------------------------------------------------------------------- borders


def test_only_whole_quarters_are_offered(school: School) -> None:
    course = school.live()
    out = ok(school.lead("GET", "/api/impact"))
    assert len(out["quarters"]) == 8 and out["quarters"][0] == out["quarter"]
    old = report(school, course, quarter=out["quarters"][-1])
    assert old["quarter"] == out["quarters"][-1]
    path = f"/api/impact/courses/{course['id']}"
    refused = school.lead("GET", path, params={"quarter": "2019-Q1"})
    assert code(refused) == (422, "unknown_quarter") or refused.status_code == 422
    refused = school.lead("GET", path, params={"quarter": "2020-Q1"})
    assert code(refused) == (422, "unknown_quarter")


def test_another_client_sees_none_of_it(school: School, client: Any) -> None:
    course = school.live()
    survey(school, course)
    what = checklist(school, course)
    who = school.learner()
    boss = school.reader(None, "manager")
    school.group("Yard", [who], [boss])
    school.enrol(course, who)
    kpi = {"code": "A", "name": "A", "unit": "%", "better": "up", "course_id": None}
    figure = ok(school.lead("POST", "/api/kpis", json=kpi), 201)["id"]

    other = School(client)
    rival = other.reader(None, "manager")
    for path in (f"/api/impact/courses/{course['id']}", f"/api/courses/{course['id']}/survey"):
        assert other.lead("GET", path).status_code == 404
    list_ = {"title": "x", "language": "en", "items": [{"text": "x"}], "row_version": 1}
    assert other.lead("PUT", f"/api/checklists/{what['id']}", json=list_).status_code == 404
    assert other.lead("DELETE", f"/api/checklists/{what['id']}").status_code == 404
    linked = {k: v for k, v in list_.items() if k != "row_version"} | {"course_id": course["id"]}
    assert other.lead("POST", "/api/checklists", json=linked).status_code == 404
    change = {"name": "x", "unit": "x", "better": "up", "row_version": 1}
    assert other.lead("PUT", f"/api/kpis/{figure}", json=change).status_code == 404
    assert ok(other.lead("GET", "/api/kpis")) == ok(other.lead("GET", "/api/checklists")) == []
    assert ok(other.lead("GET", "/api/impact"))["courses"] == []
    sent = seen(what, who, "yes", "yes")
    assert rival("POST", "/api/team/observations", json=sent).status_code == 403
    [(enrolment,)] = sql("SELECT id FROM core.enrolments WHERE tenant_id = %s", school.org)
    assert rival("POST", f"/api/team/nudges/{enrolment}").status_code == 404
    path = f"/api/learn/courses/{course['id']}/survey"
    assert other.learner()("GET", path).status_code == 404


def test_the_database_keeps_managers_from_observing_themselves(school: School) -> None:
    what = checklist(school)
    boss = make_user(school.org, "manager")
    with pytest.raises(Exception, match="not_oneself"):
        execute(
            "INSERT INTO core.observations (id, tenant_id, checklist_id, user_id, subject_ref,"
            " observer_ref, day, results, note, created_at) VALUES (%s, %s, %s, %s, 'a', 'a',"
            " current_date, '{}', '', now())",
            uuid.uuid4(), school.org, what["id"], boss.id,
        )  # fmt: skip


def test_a_waiting_answer_is_not_released_alone(school: School) -> None:
    course = school.live()
    survey(school, course)
    [(survey_id,)] = sql("SELECT id FROM core.surveys WHERE tenant_id = %s", school.org)
    for _ in range(4):
        execute(
            "INSERT INTO core.survey_answers (id, tenant_id, survey_id, answers)"
            " VALUES (gen_random_uuid(), %s, %s, '{}')", school.org, survey_id,
        )  # fmt: skip
    with session_scope(school.org) as db:
        store.release(db, survey_id, 5, utcnow().date())
    left = "SELECT count(*) FROM core.survey_answers WHERE released_on IS NULL AND tenant_id = %s"
    assert sql(left, school.org) == [(4,)]
