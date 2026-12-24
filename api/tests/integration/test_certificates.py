"""P4.8: certificate numbers, validity, renewal, withdrawal, the public check and skills."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.db import session_scope, worker_engine
from app.core.security import utcnow
from app.models import Certificate, CourseVersion, Enrolment
from app.services.learn import certificates, enrolment, progress
from app.services.learn.certificates import add_months, short_name
from tests.conftest import Client, make_user
from tests.school import School, enrolments_of
from tests.team import audit_of, code, ok


def earns(school: School, course: dict[str, Any], *skills: tuple[str, int], **rule: Any) -> None:
    body = {
        "certificate": {"months": 12, **rule},
        "skills": [{"skill_id": s, "level": n} for s, n in skills],
    }
    ok(school.lead("PUT", f"/api/courses/{course['id']}/outcomes", json=body), 204)


def finish(school: School, who: Client, course: dict[str, Any]) -> None:
    ok(who("POST", f"/api/learn/courses/{course['id']}/start"), 204)
    ok(who("POST", f"{school.step(who, course)}/done"), 204)


def papers(who: Client) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = ok(who("GET", "/api/learn/certificates"))
    return out


def end_on(org: str, day: date) -> None:
    """Certificates cannot be changed, so a test needs the owner to make one old."""
    import psycopg

    from tests.conftest import DB, SUPER

    with psycopg.connect(f"{SUPER}/{DB}") as c:
        c.execute("ALTER TABLE core.certificates DISABLE TRIGGER guard_certificates")
        c.execute("UPDATE core.certificates SET expires_on = %s WHERE tenant_id = %s", (day, org))
        c.execute("ALTER TABLE core.certificates ENABLE TRIGGER guard_certificates")


def test_one_hundred_at_once_get_numbers_without_gaps(school) -> None:
    course = school.live()
    earns(school, course)
    org, course_id = school.org, uuid.UUID(course["id"])
    with session_scope(org) as db:
        version = db.query(CourseVersion).filter_by(course_id=course_id, state="published").one()
        find = text("SELECT key FROM core.course_steps WHERE version_id = :v")
        key = db.scalars(find, {"v": version.id}).one()
        ids = [uuid.uuid4() for _ in range(110)]
        people = [make_user(org).id for _ in ids]
        now = utcnow()
        db.add_all(
            Enrolment(
                id=i, tenant_id=org, user_id=u, course_id=course_id, version_id=version.id,
                source="staff", started_at=now,
            )
            for i, u in zip(ids, people, strict=True)
        )  # fmt: skip
        db.flush()
        db.execute(
            text(
                "INSERT INTO core.step_progress (tenant_id, enrolment_id, step_key, seconds,"
                " completed_at) SELECT :t, unnest(CAST(:ids AS uuid[])), :k, 0, now()"
            ),
            {"t": org, "ids": ids, "k": key},
        )

    def complete(n: int) -> None:
        # Every eleventh one fails after it has taken its number.
        with session_scope(org) as db:
            row = db.get_one(Enrolment, ids[n], with_for_update=True)
            progress.complete(db, row)
            if n % 11 == 10:
                raise RuntimeError("the connection broke")

    with ThreadPoolExecutor(20) as pool:
        failed = [f.exception() for f in [pool.submit(complete, n) for n in range(110)]]
    assert sum(e is not None for e in failed) == 10
    with session_scope(org) as db:
        assert sorted(n for (n,) in db.query(Certificate.number)) == list(range(1, 101))


def test_a_certificate_says_what_was_earned(school, client) -> None:
    course = school.live()
    earns(school, course)
    who = school.learner(display_name="Asha Rani Kumar")
    school.enrol(course, who, start=False)
    finish(school, who, course)
    [paper] = papers(who)
    assert paper["label"] == f"{school.org.upper()}-000001"
    assert (paper["holder"], paper["state"]) == ("Asha Rani Kumar", "valid")
    issued = date.fromisoformat(paper["issued_on"])
    assert date.fromisoformat(paper["expires_on"]) == add_months(issued, 12)
    # Doing the last step once more does not issue another.
    ok(who("POST", f"{school.step(who, course)}/done"), 204)
    assert len(papers(who)) == 1

    stranger = client()
    seen = stranger("GET", "/api" + paper["verify_url"].split("app.test")[-1].split("8080")[-1])
    assert ok(seen) == {
        "label": paper["label"], "state": "valid", "holder": "Asha R. K.",
        "title": paper["title"], "language": "en", "organisation": paper["organisation"],
        "issued_on": paper["issued_on"], "expires_on": paper["expires_on"],
    }  # fmt: skip
    login = ok(who("GET", "/api/me"))["login_id"]
    assert login not in seen.text and str(who.user.id) not in seen.text


def test_the_public_page_shows_lapsed_and_withdrawn(school, client) -> None:
    course = school.live()
    earns(school, course)
    who = school.learner()
    school.enrol(course, who, start=False)
    finish(school, who, course)
    path = "/api/verify/" + papers(who)[0]["verify_url"].rsplit("/", 1)[1]
    stranger = client()
    end_on(school.org, date(2020, 1, 1))
    assert ok(stranger("GET", path))["state"] == "lapsed"
    paper = papers(who)[0]["id"]
    ok(school.lead("POST", f"/api/certificates/{paper}/revoke", json={"reason": "error"}), 204)
    r = school.lead("POST", f"/api/certificates/{paper}/revoke", json={"reason": "error"})
    assert code(r) == (409, "already_revoked")
    seen = stranger("GET", path)
    assert ok(seen)["state"] == "revoked" and "error" not in seen.text
    assert audit_of(school.org, "certificate.revoked") == [{"number": 1, "reason": "error"}]
    wrong = path[:-1] + ("2" if path[-1] != "2" else "3")
    for bad in (wrong, "/api/verify/nobody.AAAA", "/api/verify/x", f"/api/verify/{school.org}."):
        assert code(stranger("GET", bad)) == (404, "certificate_not_found")


@pytest.mark.usefixtures("one_window")
def test_the_public_page_is_limited(client) -> None:
    c = client()
    got = [c("GET", "/api/verify/nobody.AAAA").status_code for _ in range(21)]
    assert got[:20] == [404] * 20 and got[20] == 429


def test_nobody_can_change_a_certificate(school) -> None:
    course = school.live()
    earns(school, course)
    who = school.learner()
    school.enrol(course, who, start=False)
    finish(school, who, course)
    for change in ("number = 99", "title = 'x'", "expires_on = NULL", "holder = 'x'"):
        tenant = session_scope(school.org)
        with pytest.raises(IntegrityError, match="cannot be changed"), tenant as db:
            db.execute(text(f"UPDATE core.certificates SET {change}"))
    # Somebody who is forgotten keeps a number and nothing else.
    with session_scope(school.org) as db:
        db.execute(text("UPDATE core.certificates SET holder = ''"))


def test_renewal_opens_the_course_again_and_keeps_the_past(school) -> None:
    course, after = school.live(), school.live()
    earns(school, course, renew_days=30)
    ok(school.settings(after, requires=[course["id"]]))
    who = school.learner()
    school.enrol(course, who, start=False)
    school.enrol(after, who, start=False)
    finish(school, who, course)

    def run() -> int:
        with session_scope(school.org, worker_engine()) as db:
            return enrolment.renew_due(db)

    assert run() == 0
    soon = utcnow().date() + timedelta(days=20)
    end_on(school.org, soon)
    assert (run(), run()) == (1, 0)
    seen = school.seen(who, course)
    assert (seen["status"], seen["due_on"], seen["steps_done"]) == ("enrolled", str(soon), 0)
    # Courses that need this one stay open.
    assert school.seen(who, after)["waits_for"] == []
    finish(school, who, course)
    first, second = papers(who)[1], papers(who)[0]
    assert (first["label"][-1], second["label"][-1]) == ("1", "2")
    assert date.fromisoformat(second["expires_on"]) > soon
    rounds = [e for e in enrolments_of(school.org) if str(e.course_id) == course["id"]]
    assert len(rounds) == 2 and all(e.completed_at for e in rounds)
    assert len(ok(school.lead("GET", f"/api/courses/{course['id']}/people"))) == 1


def test_staff_can_ask_somebody_to_take_a_course_again(school) -> None:
    course = school.live()
    who = school.learner()
    school.enrol(course, who, start=False)
    row = ok(school.lead("GET", f"/api/courses/{course['id']}/people"))[0]["enrolment_id"]
    assert code(school.lead("POST", f"/api/enrolments/{row}/renew")) == (409, "not_finished")
    finish(school, who, course)
    ok(school.lead("POST", f"/api/enrolments/{row}/renew"), 204)
    assert school.seen(who, course)["status"] == "enrolled"
    assert papers(who) == []


def test_the_skills_matrix_follows_courses_and_certificates(school) -> None:
    need = {"needs": [{"work_role": "driver", "level": 2}]}
    lift = ok(school.lead("POST", "/api/skills", json={"name": "Forklift", **need}), 201)["id"]
    aid = ok(school.lead("POST", "/api/skills", json={"name": "First aid"}), 201)["id"]
    r = school.lead("POST", "/api/skills", json={"name": "FIRST AID"})
    assert code(r) == (409, "name_taken")
    basic, full = school.live(), school.live()
    both = [{"skill_id": x, "level": 1} for x in (lift, aid)]
    body = {"certificate": None, "skills": both}
    ok(school.lead("PUT", f"/api/courses/{basic['id']}/outcomes", json=body), 204)
    earns(school, full, (lift, 2))
    who = school.learner(work_role="driver")
    school.learner(work_role="clerk")
    school.enrol(basic, who, start=False)
    school.enrol(full, who, start=False)

    def cell() -> tuple[int, int, bool]:
        found = ok(school.lead("GET", "/api/skill-matrix?work_role=driver"))
        assert [s["name"] for s in found["skills"]] == ["First aid", "Forklift"]
        [row] = found["rows"]
        c = next(c for c in row["cells"] if c["skill_id"] == lift)
        return c["needed"], c["held"], c["lapsed"]

    assert cell() == (2, 0, False)
    finish(school, who, basic)
    assert cell() == (2, 1, False)
    finish(school, who, full)
    assert cell() == (2, 2, False)
    own = {x["name"]: x for x in ok(who("GET", "/api/learn/skills"))}
    assert own["Forklift"]["lapses_on"] and own["First aid"]["needed"] == 0
    end_on(school.org, date(2020, 1, 1))
    assert cell() == (2, 1, False)  # the basic course has no certificate, so it still counts
    ok(school.lead("DELETE", f"/api/skills/{aid}"), 204)
    assert who("GET", "/api/skill-matrix").status_code == 403


def test_certificates_of_another_client_do_not_exist(school) -> None:
    course = school.live()
    earns(school, course)
    who = school.learner(display_name="Private Person")
    school.enrol(course, who, start=False)
    finish(school, who, course)
    theirs = School(school.client)
    assert ok(theirs.lead("GET", "/api/certificates?search=Private"))["total"] == 0
    assert ok(school.lead("GET", "/api/certificates?search=private"))["total"] == 1
    assert ok(school.lead("GET", "/api/certificates?search=1"))["total"] == 1
    paper = papers(who)[0]
    r = theirs.lead("POST", f"/api/certificates/{paper['id']}/revoke", json={"reason": "error"})
    assert code(r) == (404, "not_found")
    # The right code with another organisation's name in front finds nothing.
    secret = paper["verify_url"].rsplit(".", 1)[1]
    assert code(who("GET", f"/api/verify/{theirs.org}.{secret}")) == (404, "certificate_not_found")
    skill = ok(theirs.lead("POST", "/api/skills", json={"name": "x"}), 201)["id"]
    body = {"certificate": None, "skills": [{"skill_id": skill, "level": 1}]}
    r = school.lead("PUT", f"/api/courses/{course['id']}/outcomes", json=body)
    assert code(r) == (404, "not_found")


def test_dates_and_names() -> None:
    assert add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert add_months(date(2026, 12, 15), 12) == date(2027, 12, 15)
    assert add_months(date(2028, 2, 29), 12) == date(2029, 2, 28)
    assert short_name("Lakshmi") == "Lakshmi"
    assert short_name("") == ""
    assert short_name("Selvi Worker (demo)") == "Selvi W."
    assert certificates.label("acme", 7) == "ACME-000007"
