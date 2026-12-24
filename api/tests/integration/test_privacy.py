"""P6.4: copies, erasure, consent, people under 18, legal holds and retention."""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import psycopg
import pytest
from psycopg import sql as pg

from app import cli
from app.adapters.storage import audit_storage, private_storage
from app.core.db import session_scope, worker_engine
from app.core.security import utcnow
from app.jobs import tasks
from app.services import trust
from app.services.privacy import retention
from tests.conftest import DB, SUPER, Client, make_org, make_user
from tests.integration.test_impact import execute
from tests.integration.test_resolve import ask as ask_guide
from tests.integration.test_teaching import SINGLE, answers
from tests.school import School, scorm
from tests.studio import sql
from tests.team import audit_of, code, ok

NAME, LOGIN, MAIL = "Kaveri Planted", "kaveri.planted", "kaveri@planted.example"
WORDS = "planted-words"
NOTICE = {"language": "en", "text": "Your child will take part in safety training at work."}
RUBRIC = [{"title": "Names the valve", "points": 2}]


def new_admin(school: School) -> Client:
    return school.reader(None, "client_admin")


def quiet(org: str) -> list[str]:
    """Run the queue without sending mail, because there is no mail server here."""
    done: list[str] = []
    while True:
        rows = sql(
            "SELECT id, task_name, args FROM procrastinate_jobs WHERE args->>'tenant_id' = %s"
            " AND task_name <> 'mail.send' ORDER BY id LIMIT 1", org,
        )  # fmt: skip
        if not rows:
            return done
        [(job, name, args)] = rows
        execute("DELETE FROM procrastinate_jobs WHERE id = %s", job)
        tasks.app.tasks[name].func(**args)
        done.append(name)


def everything_kept(org: str) -> dict[str, str]:
    """Every row of every table, as text. A table added later is searched without a change here."""
    out = {}
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        tables = c.execute(
            "SELECT table_name FROM information_schema.columns"
            " WHERE table_schema = 'core' AND column_name = 'tenant_id'"
        ).fetchall()
        for (table,) in tables:
            q = pg.SQL("SELECT coalesce(string_agg(t::text, ' '), '') FROM core.{} t"
                       " WHERE tenant_id = %s").format(pg.Identifier(table))  # fmt: skip
            row = c.execute(q, (org,)).fetchone()
            assert row
            out[table] = str(row[0])
        row = c.execute(
            "SELECT coalesce(string_agg(args::text, ' '), '') FROM procrastinate_jobs"
            " WHERE args->>'tenant_id' = %s", (org,),
        ).fetchone()  # fmt: skip
        assert row
        out["jobs"] = str(row[0])
    return out


def traces(org: str) -> dict[str, list[str]]:
    needles = (NAME, "Kaveri", LOGIN, MAIL, WORDS, "Planted role", "EMP-77")
    found = {}
    for place, text in everything_kept(org).items():
        if hits := [n for n in needles if n.lower() in text.lower()]:
            found[place] = hits
    return found


def busy_person(school: School) -> tuple[Client, dict[str, Any]]:
    """Somebody who left something in as many places as the product has."""
    who = school.learner(
        login_id=LOGIN, display_name=NAME, email=MAIL, work_role="Planted role",
        department="Planted dept", location="Planted place",
    )  # fmt: skip
    manager = school.reader(None, "manager")
    school.group("Night team", [who], [manager])
    course = school.live(
        {"title": "Report", "body": {"kind": "assignment", "instructions": "Say what you did.",
                                     "rubric": RUBRIC, "pass_percent": 50}},
        {"title": "Check", "bank_id": school.bank(SINGLE), "body": {"kind": "quiz"}},
    )  # fmt: skip
    school.enrol(course, who)
    upload = school.upload(who, "work", f"{WORDS}.pdf", b"%PDF-1.4 planted-words\n%%EOF\n")
    ok(who("POST", f"{school.step(who, course)}/work",
           json={"text": f"{WORDS} by {NAME}", "upload_id": upload}), 204)  # fmt: skip
    step = school.step(who, course, 1)
    asked = ok(who("POST", f"{step}/quiz"))["asked"]
    ok(who("POST", f"{step}/quiz/answers", json=answers(asked)))
    packaged = school.packaged(scorm("One"))
    school.enrol(packaged, who)
    opened = school.launch(who, packaged)
    state = {"cmi.core.lesson_status": "completed", "cmi.suspend_data": WORDS}
    assert opened.commit(state).status_code < 300
    items = [{"text": "Wears gloves"}]
    checklist = ok(
        school.lead("POST", "/api/checklists",
                    json={"title": "Gloves", "language": "en", "items": items}), 201,
    )  # fmt: skip
    ids = {"course": course["id"], "upload": upload, "checklist": checklist["id"]}
    return who, ids


def refs(who: Client) -> tuple[str, str]:
    [(user_id, ref)] = sql(
        "SELECT id::text, actor_ref::text FROM core.users WHERE id = %s",
        who.user.id,  # type: ignore[attr-defined]
    )
    return user_id, ref


def approve_erasure(school: School, who: Client, admin: Client) -> str:
    made = ok(who("POST", "/api/me/privacy", json={"kind": "erasure", "note": WORDS}), 201)
    ok(admin("POST", f"/api/privacy/requests/{made['id']}/answer", json={"agree": True}), 204)
    return str(made["id"])


def files_of(org: str) -> set[str]:
    return set(private_storage().keys(f"{org}/"))


# ---------------------------------------------------------------------------- erasure


def test_an_erased_person_is_nowhere_and_the_chain_still_verifies(school) -> None:
    who, ids = busy_person(school)
    admin = new_admin(school)
    user_id, ref = refs(who)
    sql_note = f"note {WORDS}"
    execute(
        "INSERT INTO core.observations (id, tenant_id, checklist_id, user_id, subject_ref,"
        " observer_ref, day, results, note, created_at) VALUES (gen_random_uuid(), %s, %s, %s, %s,"
        " 'r', now(), '{}', %s, now())", school.org, ids["checklist"], user_id, ref, sql_note,
    )  # fmt: skip
    execute(
        "INSERT INTO core.external_identities (id, tenant_id, user_id, kind, issuer, subject,"
        " created_at) VALUES (gen_random_uuid(), %s, %s, 'sso', 'https://idp.example', 'EMP-77',"
        " now())", school.org, user_id,
    )  # fmt: skip
    copy = ok(who("POST", "/api/me/privacy", json={"kind": "access"}), 201)["id"]
    quiet(school.org)
    before = traces(school.org)
    for table in ("users", "uploads", "submissions", "package_states", "observations"):
        assert table in before, "the test must plant something to look for"
    [(work, digest)] = sql(
        "SELECT object_key, sha256 FROM core.uploads WHERE id = %s", ids["upload"]
    )
    copied = f"{school.org}/copies/{copy}.zip"
    assert {work, copied} <= files_of(school.org)

    approve_erasure(school, who, admin)
    assert "privacy.erase" in quiet(school.org)
    execute("DELETE FROM core.mail_messages WHERE tenant_id = %s", school.org)  # sent and cleared

    assert traces(school.org) == {}
    assert digest not in everything_kept(school.org)["uploads"]
    assert not {work, copied} & files_of(school.org)
    assert who("GET", "/api/me").status_code == 401
    for search in ("", "kaveri", "erased"):
        found = ok(admin("GET", "/api/users", params={"search": search}))
        assert user_id not in {u["id"] for u in found["items"]}
    # The result stays in the figures, and nobody can tell whose it was.
    [(rows,)] = sql("SELECT count(*) FROM core.enrolments WHERE user_id = %s", user_id)
    assert rows == 2
    with session_scope(school.org, worker_engine()) as db:
        assert trust.verify(db).ok
    [entry] = audit_of(school.org, "privacy.erased")
    assert entry == {"cause": "request"}
    exported = school.lead("POST", "/api/impact/table", json={"quarter": quarter(school)})
    assert NAME not in exported.text


def quarter(school: School) -> str:
    return str(ok(school.lead("GET", "/api/impact"))["quarters"][0])


def test_a_restored_backup_is_erased_again(school, capsys) -> None:
    who, _ = busy_person(school)
    admin = new_admin(school)
    user_id, _ = refs(who)
    other = school.learner(display_name="Stays Here")
    approve_erasure(school, who, admin)
    quiet(school.org)
    # What a restore brings back: the person as they were, and no trace of the request.
    execute(
        "UPDATE core.users SET status = 'active', display_name = %s, login_id = %s, email = %s,"
        " password_hash = 'x', roles = '{worker}' WHERE id = %s", NAME, LOGIN, MAIL, user_id,
    )  # fmt: skip
    execute("UPDATE core.submissions SET text = %s WHERE user_id = %s", WORDS, user_id)
    execute("DELETE FROM core.privacy_requests WHERE tenant_id = %s", school.org)
    execute("DELETE FROM core.mail_messages WHERE tenant_id = %s", school.org)
    assert {"users", "submissions"} <= traces(school.org).keys()

    assert cli.main(["erase-again", "--org", school.org]) == 0
    assert "Erased 1 people again." in capsys.readouterr().out
    assert traces(school.org) == {}
    assert ok(other("GET", "/api/me"))["display_name"] == "Stays Here"
    assert cli.main(["erase-again", "--org", school.org]) == 0
    assert "Erased 0 people again." in capsys.readouterr().out


def test_the_list_of_erased_people_is_no_audit_checkpoint(school) -> None:
    who, admin = school.learner(), new_admin(school)
    approve_erasure(school, who, admin)
    quiet(school.org)
    assert audit_storage().keys(f"_erased/{school.org}/") == [
        f"_erased/{school.org}/{refs(who)[0]}"
    ]
    with session_scope(school.org, worker_engine()) as db:
        assert trust.verify(db).ok


def test_equal_work_of_somebody_else_survives(school) -> None:
    one, two, admin = school.learner(), school.learner(), new_admin(school)
    data = b"%PDF-1.4 the same\n%%EOF\n"
    first, second = (school.upload(w, "work", "a.pdf", data) for w in (one, two))
    [(key,)] = sql("SELECT object_key FROM core.uploads WHERE id = %s", second)
    assert sql("SELECT object_key FROM core.uploads WHERE id = %s", first) == [(key,)]
    approve_erasure(school, one, admin)
    quiet(school.org)
    assert key in files_of(school.org)
    approve_erasure(school, two, admin)
    quiet(school.org)
    assert key not in files_of(school.org)


def test_an_erasure_needs_a_second_person(school) -> None:
    who, admin, other = school.learner(), new_admin(school), new_admin(school)
    user_id = refs(who)[0]
    path = f"/api/privacy/people/{user_id}/requests"
    made = ok(admin("POST", path, json={"kind": "erasure", "note": "By phone"}), 201)["id"]
    [mine] = ok(admin("GET", "/api/privacy/requests"))
    [theirs] = ok(other("GET", "/api/privacy/requests"))
    assert (mine["may_decide"], theirs["may_decide"]) == (False, True)
    answer = f"/api/privacy/requests/{made}/answer"
    assert code(admin("POST", answer, json={"agree": True})) == (403, "second_person")
    assert code(admin("POST", path, json={"kind": "erasure"})) == (409, "already_asked")
    ok(other("POST", answer, json={"agree": True}), 204)
    assert code(other("POST", answer, json={"agree": False, "reason": "No, wait"})) == (
        409, "already_answered",
    )  # fmt: skip
    # An admin's own request is decided by the other one, also in the database.
    own = ok(admin("POST", "/api/me/privacy", json={"kind": "erasure"}), 201)["id"]
    answer = f"/api/privacy/requests/{own}/answer"
    assert code(admin("POST", answer, json={"agree": True})) == (403, "second_person")
    with pytest.raises(psycopg.errors.CheckViolation, match="second_person"):
        execute("UPDATE core.privacy_requests SET decided_by_ref = subject_ref WHERE id = %s", own)


def test_the_last_admin_cannot_be_erased(school) -> None:
    admin, swift = new_admin(school), school.staff(("admin",))
    made = ok(admin("POST", "/api/me/privacy", json={"kind": "erasure"}), 201)["id"]
    r = swift("POST", f"/api/privacy/requests/{made}/answer", json={"agree": True})
    assert code(r) == (409, "last_admin")


def test_a_refusal_needs_a_reason_and_the_person_reads_it(school) -> None:
    who, admin = school.learner(email="someone@example.com"), new_admin(school)
    made = ok(who("POST", "/api/me/privacy", json={"kind": "erasure"}), 201)["id"]
    answer = f"/api/privacy/requests/{made}/answer"
    assert code(admin("POST", answer, json={"agree": False})) == (422, "reason_needed")
    why = "The law asks us to keep proof of safety training."
    ok(admin("POST", answer, json={"agree": False, "reason": why}), 204)
    [shown] = ok(who("GET", "/api/me/privacy"))
    assert (shown["state"], shown["reason"]) == ("refused", why)
    assert sql("SELECT template FROM core.mail_messages WHERE tenant_id = %s", school.org) == [
        ("privacy_answer",)
    ]
    assert why not in json.dumps(audit_of(school.org, "privacy.decided"), default=str)
    assert ok(who("GET", "/api/me"))["display_name"] == "Test Person"


def test_an_open_request_can_be_taken_back(school) -> None:
    who, other, admin = school.learner(), school.learner(), new_admin(school)
    made = ok(who("POST", "/api/me/privacy", json={"kind": "erasure"}), 201)["id"]
    assert other("DELETE", f"/api/me/privacy/{made}").status_code == 404
    ok(who("DELETE", f"/api/me/privacy/{made}"), 204)
    r = admin("POST", f"/api/privacy/requests/{made}/answer", json={"agree": True})
    assert code(r) == (409, "already_answered")


# ---------------------------------------------------------------------------- a copy


def test_the_copy_holds_what_is_about_the_person_and_nobody_else(school) -> None:
    who, ids = busy_person(school)
    other = school.learner(display_name="Other Learner", login_id="other.learner")
    school.enrol({"id": ids["course"]}, other)
    made = ok(who("POST", "/api/me/privacy", json={"kind": "access"}), 201)["id"]
    assert code(who("POST", f"/api/me/privacy/{made}/link")) == (404, "copy_expired")
    quiet(school.org)
    [row] = ok(who("GET", "/api/me/privacy"))
    assert (row["state"], row["ready"], row["may_download"]) == ("done", True, True)
    url = ok(who("POST", f"/api/me/privacy/{made}/link"))["url"]
    with zipfile.ZipFile(io.BytesIO(httpx.get(url).content)) as z:
        names = z.namelist()
        data = json.loads(z.read("your-data.json"))
        page = z.read("your-data.html").decode()
        assert b"planted-words" in z.read(next(n for n in names if n.startswith("files/")))
    assert data["Profile"][0]["email"] == MAIL
    assert data["Work handed in"][0]["text"] == f"{WORDS} by {NAME}"
    assert WORDS in json.dumps(data["Package results"])
    assert len(data["Courses"]) == 2 and len(data["Devices signed in"]) >= 1
    assert "Other Learner" not in page and "other.learner" not in json.dumps(data)
    for secret in ("password_hash", "refresh_hash", "sealed", "actor_ref", "observer_ref"):
        assert secret not in json.dumps(data) and secret not in page
    # Nobody else gets it, not even an admin who did not ask for it.
    admin = new_admin(school)
    for caller, path in ((other, "me/privacy"), (admin, "privacy/requests")):
        assert caller("POST", f"/api/{path}/{made}/link").status_code == 404


def test_text_in_the_page_cannot_run(school) -> None:
    who = school.learner(display_name="<script>alert(1)</script>")
    made = ok(who("POST", "/api/me/privacy", json={"kind": "access"}), 201)["id"]
    quiet(school.org)
    url = ok(who("POST", f"/api/me/privacy/{made}/link"))["url"]
    with zipfile.ZipFile(io.BytesIO(httpx.get(url).content)) as z:
        page = z.read("your-data.html").decode()
    assert "<script" not in page and "&lt;script&gt;" in page


def test_the_copy_is_gone_after_seven_days(school) -> None:
    who = school.learner()
    made = ok(who("POST", "/api/me/privacy", json={"kind": "access"}), 201)["id"]
    quiet(school.org)
    execute("UPDATE core.privacy_requests SET expires_at = %s WHERE id = %s",
            utcnow() - timedelta(minutes=1), made)  # fmt: skip
    assert code(who("POST", f"/api/me/privacy/{made}/link")) == (404, "copy_expired")
    assert f"{school.org}/copies/{made}.zip" in files_of(school.org)
    tasks.sweep(0)
    assert f"{school.org}/copies/{made}.zip" not in files_of(school.org)


# ---------------------------------------------------------------------------- holds


def test_a_legal_hold_stops_erasure_until_it_is_lifted(school) -> None:
    who, admin, swift = school.learner(), new_admin(school), school.staff(("admin",))
    user_id = refs(who)[0]
    body = {"user_id": user_id, "reason": "Court case 12"}
    assert code(admin("POST", "/api/privacy/holds", json=body)) == (403, "missing_capability")
    held = ok(swift("POST", "/api/privacy/holds", json=body), 201)["id"]
    made = ok(who("POST", "/api/me/privacy", json={"kind": "erasure"}), 201)["id"]
    answer = f"/api/privacy/requests/{made}/answer"
    assert code(admin("POST", answer, json={"agree": True})) == (409, "legal_hold")
    ok(swift("DELETE", f"/api/privacy/holds/{held}"), 204)
    ok(admin("POST", answer, json={"agree": True}), 204)
    # A hold for everybody arrives between the approval and the job.
    held = ok(swift("POST", "/api/privacy/holds", json={"reason": "Audit by the state"}), 201)["id"]
    quiet(school.org)
    assert ok(who("GET", "/api/me"))["display_name"] == "Test Person"
    execute("UPDATE core.privacy_requests SET decided_at = decided_at - interval '3 hours'"
            " WHERE id = %s", made)  # fmt: skip
    tasks.sweep(0)
    assert quiet(school.org) == []
    ok(swift("DELETE", f"/api/privacy/holds/{held}"), 204)
    tasks.sweep(0)
    assert "privacy.erase" in quiet(school.org)
    assert sql("SELECT status FROM core.users WHERE id = %s", user_id) == [("erased",)]


# ---------------------------------------------------------------------------- under 18


def child(school: School, admin: Client) -> dict[str, Any]:
    login = f"young-{uuid.uuid4().hex[:6]}"
    body = {"login_id": login, "display_name": "Young Person", "roles": ["worker"],
            "is_minor": True}  # fmt: skip
    return dict(ok(admin("POST", "/api/users", json=body), 201)["user"])


def consented(school: School, admin: Client) -> tuple[Client, str]:
    if not ok(admin("GET", "/api/privacy/notices")):
        ok(admin("POST", "/api/privacy/notices", json=NOTICE), 204)
    who = child(school, admin)
    agree = {"version": 1, "method": "signed_form", "evidence": "Form 12"}
    given = ok(admin("POST", f"/api/privacy/minors/{who['id']}/consent", json=agree))
    c = school.client()
    password = "a-long-new-password-1"
    body = {"org": school.org, "login": who["login_id"], "code": given["one_time_code"],
            "password": password}  # fmt: skip
    ok(c("POST", "/api/auth/activate", json=body), 204)
    login = {"org": school.org, "login": who["login_id"], "password": password}
    signed = ok(c("POST", "/api/auth/login", json=login))
    c.token = signed["token"]["access_token"]
    return c, str(who["id"])


def test_a_minor_waits_for_a_verified_parent(school) -> None:
    admin = new_admin(school)
    who = child(school, admin)
    path = f"/api/privacy/minors/{who['id']}/consent"
    agree = {"version": 1, "method": "in_person", "evidence": "Seen by the office"}
    assert code(admin("POST", path, json=agree)) == (422, "notice_missing")
    ok(admin("POST", "/api/privacy/notices", json=NOTICE), 204)
    ok(admin("POST", "/api/privacy/notices", json={**NOTICE, "text": NOTICE["text"] * 2}), 204)
    assert code(admin("POST", path, json=agree)) == (409, "stale")
    assert code(admin("POST", path, json={**agree, "version": 2, "method": "email"})) == (
        422, "invalid",
    )  # fmt: skip
    assert ok(admin("POST", path, json={**agree, "version": 2}))["one_time_code"]
    [row] = ok(admin("GET", "/api/privacy/minors"))
    assert (row["version"], row["method"], row["status"]) == (2, "in_person", "invited")
    assert audit_of(school.org, "consent.given") == [
        {"purpose": "parental", "version": 2, "method": "in_person"}
    ]


def test_withdrawn_consent_closes_the_account_at_once(school) -> None:
    admin = new_admin(school)
    who, user_id = consented(school, admin)
    ok(who("GET", "/api/me"))
    ok(admin("DELETE", f"/api/privacy/minors/{user_id}/consent"), 204)
    assert who("GET", "/api/me").status_code == 401
    [user] = [u for u in ok(admin("GET", "/api/users"))["items"] if u["id"] == user_id]
    assert user["status"] == "suspended"
    change = {"row_version": user["row_version"], "status": "active"}
    assert code(admin("PATCH", f"/api/users/{user_id}", json=change)) == (403, "consent_required")
    agree = {"version": 1, "method": "signed_form", "evidence": "Form 13"}
    again = ok(admin("POST", f"/api/privacy/minors/{user_id}/consent", json=agree))
    assert again["one_time_code"] is None  # they still know their password
    [(kept,)] = sql("SELECT count(*) FROM core.consents WHERE user_id = %s", user_id)
    assert kept == 2


def test_minors_leave_no_behavioural_data_and_keep_their_results(school) -> None:
    admin = new_admin(school)
    who, user_id = consented(school, admin)
    who.user = SimpleNamespace(id=user_id)  # type: ignore[attr-defined]
    adult = school.learner()
    settings = {"rewards": True, "leaderboard": True, "feed": True, "questions": True}
    ok(school.lead("PUT", "/api/engagement", json={**settings, "row_version": 0}), 204)
    course = school.live(
        {"title": "Check", "bank_id": school.bank(SINGLE), "body": {"kind": "quiz"}}
    )
    for person in (who, adult):
        ask_guide(person, school.org, query=f"where is {WORDS}")
        school.enrol(course, person)
        step = school.step(person, course)
        asked = ok(person("POST", f"{step}/quiz"))["asked"]
        ok(person("POST", f"{step}/quiz/answers", json=answers(asked)))
    ref = sql("SELECT actor_ref::text FROM core.users WHERE id = %s", user_id)[0][0]
    adult_ref = refs(adult)[1]
    events = {
        r[0]
        for r in sql("SELECT actor FROM core.knowledge_events WHERE tenant_id = %s", school.org)
    }
    assert (ref in events, adult_ref in events) == (False, True)
    assert sql("SELECT count(*) FROM core.knowledge_needs WHERE tenant_id = %s", school.org) == [
        (1,)
    ]
    points = {
        str(r[0])
        for r in sql("SELECT user_id FROM core.point_entries WHERE tenant_id = %s", school.org)
    }
    assert (user_id in points, str(adult.user.id) in points) == (False, True)
    assert code(who("PUT", "/api/learn/leaderboard", json={"on": True}))[0] in (404, 405)
    [(done,)] = sql(
        "SELECT completed_at IS NOT NULL FROM core.enrolments WHERE user_id = %s", user_id
    )
    assert done


def test_marking_an_adult_as_under_18_closes_the_account(school) -> None:
    who, admin = school.learner(), new_admin(school)
    user_id = refs(who)[0]
    ok(admin("PATCH", f"/api/users/{user_id}", json={"row_version": 1, "is_minor": True}))
    assert who("GET", "/api/me").status_code == 401
    [row] = ok(admin("GET", "/api/privacy/minors"))
    assert (row["status"], row["version"]) == ("suspended", None)
    user = ok(admin("GET", f"/api/users/{user_id}"))
    body = {"row_version": user["row_version"], "is_minor": False, "status": "active"}
    assert ok(admin("PATCH", f"/api/users/{user_id}", json=body))["status"] == "active"


# ---------------------------------------------------------------------------- retention


def old_events(school: School, who: Client) -> None:
    for years in (1, 3):
        execute(
            "INSERT INTO core.knowledge_events (id, tenant_id, schema_version, event_name, actor,"
            " at, channel, context, language, outcome) VALUES (gen_random_uuid(), %s, '1.0',"
            " 'knowledge.viewed', %s, now() - make_interval(years => %s), 'app', '{}', 'en',"
            " 'answer')", school.org, refs(who)[1], years,
        )  # fmt: skip


def count_events(org: str) -> int:
    return int(sql("SELECT count(*) FROM core.knowledge_events WHERE tenant_id = %s", org)[0][0])


def test_a_purge_counts_first_and_needs_a_second_person(school) -> None:
    who, held = school.learner(), school.learner()
    one, two = school.staff(("admin",)), school.staff(("admin",))
    old_events(school, who)
    old_events(school, held)
    hold = {"user_id": refs(held)[0], "reason": "Court case"}
    ok(one("POST", "/api/privacy/holds", json=hold), 201)
    made = ok(one("POST", "/api/privacy/purges", json={"category": "events"}), 201)["id"]
    [run] = ok(one("GET", "/api/privacy/retention"))["runs"]
    assert (run["counts"]["knowledge_events"], run["may_approve"]) == (1, False)
    tasks.purge(school.org, made)
    assert count_events(school.org) == 4, "a dry run deletes nothing"
    path = f"/api/privacy/purges/{made}/approve"
    assert code(one("POST", path)) == (403, "second_person")
    with pytest.raises(psycopg.errors.CheckViolation, match="second_person"):
        execute("UPDATE core.purges SET approved_by_ref = planned_by_ref WHERE id = %s", made)
    ok(two("POST", path), 204)
    quiet(school.org)
    assert count_events(school.org) == 3
    [done] = audit_of(school.org, "retention.purged")
    assert done == {"years": 2, "count": 1}


def test_later_runs_start_by_themselves_until_the_period_changes(school) -> None:
    who = school.learner()
    one, two = school.staff(("admin",)), school.staff(("admin",))
    made = ok(one("POST", "/api/privacy/purges", json={"category": "events"}), 201)["id"]
    ok(two("POST", f"/api/privacy/purges/{made}/approve"), 204)
    quiet(school.org)
    old_events(school, who)

    def hourly() -> int:
        with session_scope(school.org, worker_engine()) as db:
            retention.repeat(db)
        quiet(school.org)
        return count_events(school.org)

    assert hourly() == 2, "not before 30 days"
    execute("UPDATE core.purges SET created_at = created_at - interval '31 days'"
            " WHERE tenant_id = %s", school.org)  # fmt: skip
    ok(one("PUT", "/api/privacy/retention/events", json={"years": 1, "row_version": 0}), 204)
    assert hourly() == 2, "a new period needs a new approval"
    ok(one("PUT", "/api/privacy/retention/events", json={"years": 2, "row_version": 1}), 204)
    assert hourly() == 1
    assert ok(one("GET", "/api/privacy/retention"))["runs"][0]["automatic"] is True


def test_periods_have_limits(school) -> None:
    admin = school.staff(("admin",))

    def put(category: str, years: int) -> httpx.Response:
        body = {"years": years, "row_version": 0}
        return admin("PUT", f"/api/privacy/retention/{category}", json=body)

    assert code(put("events", 3)) == (422, "outside_limits")
    assert code(put("usage", 6)) == (422, "outside_limits")
    ok(put("people", 3), 204)
    assert code(put("people", 4)) == (409, "stale")


def test_people_who_left_are_erased_after_the_period(school) -> None:
    gone, recent, held = (school.learner() for _ in range(3))
    admin, one, two = new_admin(school), school.staff(("admin",)), school.staff(("admin",))
    for who in (gone, recent, held):
        body = {"row_version": 1, "status": "deactivated"}
        ok(admin("PATCH", f"/api/users/{refs(who)[0]}", json=body))
    for who in (gone, held):
        execute("UPDATE core.users SET closed_at = now() - interval '8 years' WHERE id = %s",
                refs(who)[0])  # fmt: skip
    ok(one("POST", "/api/privacy/holds",
           json={"user_id": refs(held)[0], "reason": "Court case"}), 201)  # fmt: skip
    made = ok(one("POST", "/api/privacy/purges", json={"category": "people"}), 201)["id"]
    ok(two("POST", f"/api/privacy/purges/{made}/approve"), 204)
    quiet(school.org)
    states = [
        sql("SELECT status FROM core.users WHERE id = %s", refs(who)[0])[0][0]
        for who in (gone, recent, held)
    ]
    assert states == ["erased", "deactivated", "deactivated"]


# ---------------------------------------------------------------------------- who may


def test_nothing_is_reachable_from_another_organisation(school) -> None:
    who, admin, swift = school.learner(), new_admin(school), school.staff(("admin",))
    made = ok(who("POST", "/api/me/privacy", json={"kind": "erasure"}), 201)["id"]
    ok(admin("POST", "/api/privacy/notices", json=NOTICE), 204)
    held = ok(swift("POST", "/api/privacy/holds", json={"reason": "Audit"}), 201)["id"]
    elsewhere = make_org()
    stranger = school.client()
    assert stranger.sign_in(make_user(elsewhere, "client_admin")).status_code == 200
    for path in ("requests", "notices", "minors"):
        assert ok(stranger("GET", f"/api/privacy/{path}")) == []
    r = stranger("POST", f"/api/privacy/requests/{made}/answer", json={"agree": True})
    assert r.status_code == 404
    r = stranger("POST", f"/api/privacy/people/{refs(who)[0]}/requests", json={"kind": "access"})
    assert r.status_code == 404
    assert stranger("DELETE", f"/api/privacy/minors/{refs(who)[0]}/consent").status_code == 404
    assert stranger("DELETE", f"/api/me/privacy/{made}").status_code == 404
    assert sql("SELECT lifted_at FROM core.legal_holds WHERE id = %s", held) == [(None,)]
    worker = school.learner()
    for path in ("requests", "minors", "holds", "retention"):
        assert worker("GET", f"/api/privacy/{path}").status_code == 403
