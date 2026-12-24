"""P6.5: complaints, the two clocks, warnings, escalation and the record of a late answer."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest

from app.core.db import session_scope, worker_engine
from app.core.security import unseal
from app.jobs import tasks
from app.models import Grievance, User
from app.schemas.grievance import GrievanceAnswer, GrievanceEnd
from app.seed.knowledge import as_principal
from app.services import grievance, trust
from tests.conftest import Client, make_org, make_user
from tests.integration.test_impact import execute
from tests.integration.test_privacy import new_admin, quiet, traces
from tests.school import School
from tests.studio import sql
from tests.team import audit_of, code, ok

START = datetime(2026, 2, 27, 23, 30, tzinfo=UTC)
BODY = {"topic": "wrong_guidance", "text": "The guide names the wrong valve."}


def file(school: School, **more: Any) -> dict[str, Any]:
    body = {**BODY, "org": school.org, **more}
    return dict(ok(school.client()("POST", "/api/complaints", json=body), 201))


def one(org: str) -> str:
    [(row,)] = sql("SELECT id::text FROM core.grievances WHERE tenant_id = %s", org)
    return str(row)


def at_start(org: str) -> None:
    """Move the only complaint to a known moment, with the deadlines that belong to it."""
    execute(
        "UPDATE core.grievances SET received_at = %s, acknowledge_by = %s, resolve_by = %s"
        " WHERE tenant_id = %s",
        START, START + timedelta(hours=72), START + timedelta(days=30), org,
    )  # fmt: skip


def tick(org: str, after: timedelta) -> Grievance:
    with session_scope(org, worker_engine()) as db:
        grievance.tick(db, START + after)
    with session_scope(org) as db:
        row = db.get(Grievance, uuid.UUID(one(org)))
        assert row
        return row


def mails(org: str, template: str) -> list[str]:
    rows = sql(
        "SELECT sealed_message FROM core.mail_messages WHERE tenant_id = %s AND template = %s",
        org, template,
    )  # fmt: skip
    return [unseal(r[0]) for r in rows]


def principal(school: School, who: Client) -> Any:
    with session_scope(school.org) as db:
        user = db.get(User, who.user.id)  # type: ignore[attr-defined]
        assert user
        return as_principal(user, school.org, school.org)


# ---------------------------------------------------------------------------- intake


def test_anybody_can_complain_and_follow_it_with_the_code(school) -> None:
    admin = school.reader(None, "client_admin")
    filed = file(school, name="Ravi", email="ravi@outside.example", language="hi")
    key = {"org": school.org, "code": filed["code"]}
    c = school.client()
    shown = ok(c("POST", "/api/complaints/status", json=key))
    assert (shown["state"], shown["text"], shown["entries"]) == ("received", BODY["text"], [])
    row = one(school.org)
    ok(admin("POST", f"/api/grievances/{row}/note", json={"text": "Ask the author"}), 204)
    ok(admin("POST", f"/api/grievances/{row}/answer",
             json={"text": "Which page?", "waiting": True}), 204)  # fmt: skip
    shown = ok(c("POST", "/api/complaints/status", json={**key, "code": filed["code"].lower()}))
    assert shown["state"] == "waiting"
    assert [(e["kind"], e["by_name"]) for e in shown["entries"]] == [("answer", "Test Person")]
    assert "Ask the author" not in str(shown), "notes are for staff"
    after = ok(c("POST", "/api/complaints/reply", json={**key, "text": "Page 4"}))
    assert (after["state"], after["entries"][-1]["text"]) == ("acknowledged", "Page 4")
    end = {"outcome": "upheld", "text": "The guide is corrected."}
    ok(admin("POST", f"/api/grievances/{row}/resolve", json=end), 204)
    shown = ok(c("POST", "/api/complaints/status", json=key))
    assert (shown["state"], shown["outcome"], shown["late"]) == ("resolved", "upheld", False)
    r = c("POST", "/api/complaints/reply", json={**key, "text": "Thanks"})
    assert code(r) == (409, "complaint_closed")
    r = admin("POST", f"/api/grievances/{row}/answer", json={"text": "Again"})
    assert code(r) == (409, "complaint_closed")


def test_a_wrong_code_says_nothing(school) -> None:
    filed = file(school)
    c, elsewhere = school.client(), make_org()
    for body in (
        {"org": school.org, "code": "AAAA-BBBB-CCCC-DDDD"},
        {"org": elsewhere, "code": filed["code"]},
        {"org": "no-such-org", "code": filed["code"]},
    ):
        r = c("POST", "/api/complaints/status", json=body)
        assert code(r) == (404, "unknown_code")


def test_the_form_does_not_tell_whether_a_person_is_known(school) -> None:
    known = school.learner(email="known@example.com", display_name="Known Person")
    answers = [
        file(school, email=address, name=name)
        for address, name in (("known@example.com", "Known Person"), ("x@example.com", "X"))
    ]
    assert answers[0].keys() == answers[1].keys() == {"code", "acknowledge_by", "resolve_by"}
    assert ok(known("GET", "/api/me/complaints")) == [], "an address proves nothing"
    assert sql(
        "SELECT count(*) FROM core.grievances WHERE tenant_id = %s AND user_id IS NOT NULL",
        school.org,
    ) == [(0,)]


def test_what_names_no_organisation_goes_to_swift(school) -> None:
    text = f"Lost {uuid.uuid4().hex}"
    c = school.client()
    ok(c("POST", "/api/complaints", json={**BODY, "text": text, "org": "typo-org"}), 201)
    [(tenant, entry)] = sql(
        "SELECT g.tenant_id, e.text FROM core.grievances g JOIN core.grievance_entries e"
        " ON e.grievance_id = g.id WHERE g.text = %s", text,
    )  # fmt: skip
    assert (tenant, entry) == ("swift", "Organisation typed: typo-org")


@pytest.mark.usefixtures("one_window")
def test_the_form_is_limited_per_address(school) -> None:
    c = school.client()
    seen = {c("POST", "/api/complaints/status", json={"code": "A" * 16}).status_code
            for _ in range(22)}  # fmt: skip
    assert seen == {404, 429}


def test_one_address_cannot_be_flooded_with_receipts(school) -> None:
    address = f"{uuid.uuid4().hex}@example.com"
    for _ in range(8):
        file(school, email=address)
    assert len(mails(school.org, "grievance_receipt")) == 6


def test_somebody_signed_in_sees_only_their_own(school) -> None:
    who, other = school.learner(), school.learner()
    ok(who("POST", "/api/me/complaints", json=BODY), 201)
    [mine] = ok(who("GET", "/api/me/complaints"))
    assert ok(other("GET", "/api/me/complaints")) == []
    r = other("POST", f"/api/me/complaints/{mine['id']}/reply", json={"text": "Me too"})
    assert r.status_code == 404
    ok(who("POST", f"/api/me/complaints/{mine['id']}/reply", json={"text": "More"}), 204)
    assert who("GET", "/api/grievances").status_code == 403


# ---------------------------------------------------------------------------- the clocks


def test_the_first_clock_at_its_boundaries(school) -> None:
    desk = new_admin(school)
    execute("UPDATE core.users SET email = 'desk@example.com' WHERE id = %s", desk.user.id)
    file(school)
    at_start(school.org)
    second = timedelta(seconds=1)
    for after, warned, missed, sent in (
        (timedelta(hours=48) - second, None, False, 0),
        (timedelta(hours=48), 24, False, 1),
        (timedelta(hours=49), 24, False, 1),
        (timedelta(hours=66) - second, 24, False, 1),
        (timedelta(hours=66), 6, False, 2),
        (timedelta(hours=72), 6, False, 2),
        (timedelta(hours=72) + second, 6, True, 2),
        (timedelta(hours=90), 6, True, 2),
    ):
        row = tick(school.org, after)
        assert (row.acknowledge_warned, row.acknowledge_missed_at is not None) == (warned, missed)
        assert len(mails(school.org, "grievance_due")) == sent, after
    assert audit_of(school.org, "grievance.missed") == [{"clock": "acknowledge"}]
    assert len(mails(school.org, "grievance_missed")) == 1


def test_the_second_clock_runs_thirty_days_across_a_month(school) -> None:
    file(school)
    at_start(school.org)
    execute(
        "UPDATE core.grievances SET state = 'acknowledged', acknowledged_at = received_at,"
        " acknowledged_by_ref = 'r' WHERE tenant_id = %s", school.org,
    )  # fmt: skip
    second = timedelta(seconds=1)
    for after, warned, missed in (
        (timedelta(days=23) - second, None, False),
        (timedelta(days=23), 168, False),
        (timedelta(days=28), 48, False),
        (timedelta(days=30), 48, False),
        (timedelta(days=30) + second, 48, True),
    ):
        row = tick(school.org, after)
        assert (row.resolve_warned, row.resolve_missed_at is not None) == (warned, missed), after
    assert START + timedelta(days=30) == datetime(2026, 3, 29, 23, 30, tzinfo=UTC)


def test_the_automatic_receipt_stops_no_clock(school) -> None:
    file(school, email="someone@example.com")
    assert len(mails(school.org, "grievance_receipt")) == 1
    at_start(school.org)
    row = tick(school.org, timedelta(hours=73))
    assert row.state == "received" and row.acknowledged_at is None
    assert row.acknowledge_missed_at is not None


def test_waiting_for_the_person_pauses_nothing(school) -> None:
    admin = school.reader(None, "client_admin")
    file(school)
    at_start(school.org)
    who, row_id = principal(school, admin), uuid.UUID(one(school.org))
    with session_scope(school.org) as db:
        body = GrievanceAnswer(text="Please send a photo", waiting=True)
        grievance.answer(db, who, row_id, body, START + timedelta(hours=1))
    row = tick(school.org, timedelta(days=30, seconds=1))
    assert row.state == "waiting" and row.resolve_missed_at is not None


def test_a_late_answer_keeps_its_record_even_between_two_runs(school) -> None:
    admin = school.reader(None, "client_admin")
    file(school)
    at_start(school.org)
    who, row_id = principal(school, admin), uuid.UUID(one(school.org))
    with session_scope(school.org) as db:  # nobody ran the clocks since the deadline
        end = GrievanceEnd(outcome="not_upheld", text="We checked it")
        grievance.resolve(db, who, row_id, end, START + timedelta(days=31))
    row = tick(school.org, timedelta(days=40))
    assert row.acknowledge_missed_at and row.resolve_missed_at
    assert {d["clock"] for d in audit_of(school.org, "grievance.missed")} == {
        "acknowledge", "resolve",
    }  # fmt: skip
    for column in ("acknowledge_missed_at", "resolve_missed_at"):
        with pytest.raises(psycopg.errors.CheckViolation, match="late_"):
            execute(f"UPDATE core.grievances SET {column} = NULL WHERE id = %s", str(row_id))
    with session_scope(school.org, worker_engine()) as db:
        assert trust.verify(db).ok


def test_a_missed_deadline_reaches_the_officer_and_swift(school) -> None:
    admin = school.reader(None, "client_admin")
    officer = {"name": "Asha Rao", "email": "officer@client.example", "row_version": 0}
    ok(admin("PUT", "/api/grievances/officer", json=officer), 204)
    stale = {**officer, "name": "Someone"}
    assert code(admin("PUT", "/api/grievances/officer", json=stale)) == (409, "stale")
    swift = make_user("swift", "admin")
    address = f"{uuid.uuid4().hex}@swift.example"
    execute("UPDATE core.users SET email = %s WHERE id = %s", address, swift.id)
    file(school, name="Secret Name")
    at_start(school.org)
    tick(school.org, timedelta(hours=73))
    [ours] = mails(school.org, "grievance_missed")
    assert ours.startswith("officer@client.example")
    [theirs] = [m for m in mails("swift", "grievance_missed") if m.startswith(address)]
    assert "Secret Name" not in theirs and BODY["text"] not in theirs
    name = ok(school.client()("GET", "/api/complaints/officer", params={"org": school.org}))
    assert name == {"name": "Asha Rao"}


def test_the_clocks_are_checked_by_the_worker(school) -> None:
    file(school)
    execute(
        "UPDATE core.grievances SET received_at = now() - interval '4 days',"
        " acknowledge_by = now() - interval '1 day' WHERE tenant_id = %s", school.org,
    )  # fmt: skip
    tasks.grievance_clocks(0)
    assert audit_of(school.org, "grievance.missed") == [{"clock": "acknowledge"}]


# ---------------------------------------------------------------------------- who may


def test_nobody_answers_their_own_complaint(school) -> None:
    admin, other = (school.reader(None, "client_admin") for _ in range(2))
    ok(admin("POST", "/api/me/complaints", json=BODY), 201)
    row = one(school.org)
    assert ok(admin("GET", "/api/grievances"))[0]["own"] is True
    for path, body in (
        ("answer", {"text": "Fine"}),
        ("note", {"text": "Fine"}),
        ("resolve", {"text": "Fine", "outcome": "upheld"}),
    ):
        r = admin("POST", f"/api/grievances/{row}/{path}", json=body)
        assert code(r) == (403, "second_person")
    ok(other("POST", f"/api/grievances/{row}/answer", json={"text": "I look at it"}), 204)
    with pytest.raises(psycopg.errors.CheckViolation, match="second_person"):
        execute("UPDATE core.grievances SET acknowledged_by_ref = filed_by_ref WHERE id = %s", row)


def test_another_organisation_sees_nothing(school) -> None:
    file(school)
    row = one(school.org)
    stranger = school.client()
    assert stranger.sign_in(make_user(make_org(), "client_admin")).status_code == 200
    assert ok(stranger("GET", "/api/grievances")) == []
    assert stranger("GET", f"/api/grievances/{row}").status_code == 404
    for path, body in (
        ("answer", {"text": "Hi"}),
        ("resolve", {"text": "Hi", "outcome": "upheld"}),
    ):
        assert stranger("POST", f"/api/grievances/{row}/{path}", json=body).status_code == 404


# ---------------------------------------------------------------------------- privacy


def test_an_erased_person_leaves_a_complaint_without_words(school) -> None:
    who = school.learner(display_name="Kaveri Planted", login_id="kaveri.planted")
    admin = new_admin(school)
    body = {"topic": "conduct", "text": "planted-words about my lead"}
    ok(who("POST", "/api/me/complaints", json=body), 201)
    row = one(school.org)
    ok(admin("POST", f"/api/grievances/{row}/answer", json={"text": "Dear planted-words"}), 204)
    ok(who("POST", f"/api/me/complaints/{row}/reply", json={"text": "planted-words again"}), 204)
    made = ok(who("POST", "/api/me/privacy", json={"kind": "erasure"}), 201)
    ok(admin("POST", f"/api/privacy/requests/{made['id']}/answer", json={"agree": True}), 204)
    quiet(school.org)
    assert traces(school.org) == {}
    [kept] = ok(admin("GET", "/api/grievances"))
    assert (kept["topic"], kept["state"]) == ("conduct", "acknowledged")


def test_closed_complaints_go_after_the_period(school) -> None:
    one_admin, two = school.staff(("admin",)), school.staff(("admin",))
    file(school)
    file(school)
    execute(
        "UPDATE core.grievances SET state = 'resolved', outcome = 'upheld',"
        " received_at = now() - interval '4 years', acknowledged_at = now() - interval '4 years',"
        " acknowledged_by_ref = 'r', resolved_at = now() - interval '4 years',"
        " resolved_by_ref = 'r' WHERE tenant_id = %s AND number = 1", school.org,
    )  # fmt: skip
    made = ok(one_admin("POST", "/api/privacy/purges", json={"category": "complaints"}), 201)["id"]
    ok(two("POST", f"/api/privacy/purges/{made}/approve"), 204)
    quiet(school.org)
    left = sql("SELECT number FROM core.grievances WHERE tenant_id = %s", school.org)
    assert left == [(2,)], "an open complaint stays"
    [(entries,)] = sql(
        "SELECT count(*) FROM core.grievance_entries WHERE tenant_id = %s", school.org
    )
    assert entries == 1
