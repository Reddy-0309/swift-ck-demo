"""P7.2: enquiries, new clients, the wording, who signed it. D-19: notice for a second factor."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import timedelta

import psycopg
import pytest

from app.core.db import session_scope, worker_engine
from app.core.security import new_totp_secret, seal, utcnow
from app.models import TotpDevice
from app.repositories import privacy
from tests.conftest import DB, SUPER, Client, Made, assign, make_org, make_user
from tests.team import audit_of, code, ok

ENQUIRY = {
    "company": "Acme Tiles", "contact_name": "Asha Rao", "contact_email": "asha@acme.example",
    "need": "Safety training for forty people", "source": "referral",
}  # fmt: skip
BODY = "On {{date}} Swift and {{client}} of {{ address }} promise to keep secrets for three years."
PARTY = {"legal_name": "Acme {{date}} Pvt Ltd", "address": "1 Hill Road, Mysuru"}


def run(sql: str, *args: object) -> list[tuple[object, ...]]:
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        found = c.execute(sql, args)  # type: ignore[arg-type]
        return found.fetchall() if found.description else []


def factor(user: Made) -> Made:
    user.totp = new_totp_secret()
    with session_scope(user.org) as db:
        db.add(TotpDevice(tenant_id=user.org, user_id=user.id, sealed_secret=seal(user.totp),
                          confirmed_at=utcnow()))  # fmt: skip
    return user


def session(client, user: Made, inside: str = "") -> Client:  # type: ignore[no-untyped-def]
    c = client()
    assert c.sign_in(user).status_code == 200
    c.user = user
    if inside:
        assign(user, inside)
        ok(c("POST", f"/api/orgs/{inside}/enter"))
        c.org = inside
    return c


@pytest.fixture
def sales(client) -> Client:  # type: ignore[no-untyped-def]
    return session(client, make_user("swift", "sales"))


@pytest.fixture
def admin(client) -> Client:  # type: ignore[no-untyped-def]
    return session(client, make_user("swift", "admin"))


@pytest.fixture
def wording(sales: Client, admin: Client) -> Iterator[int]:
    made = ok(sales("POST", "/api/nda-templates", json={"title": "NDA", "body": BODY}), 201)["id"]
    path = f"/api/nda-templates/{made}"
    ok(admin("POST", f"{path}/approve", json={"row_version": 1}), 204)
    [mine] = [t for t in ok(sales("GET", "/api/nda-templates")) if t["id"] == made]
    yield mine["number"]


def enquiry(c: Client, made: str) -> dict[str, object]:
    [row] = [e for e in ok(c("GET", "/api/enquiries")) if e["id"] == made]
    return dict(row)


def register(c: Client) -> str:
    return str(ok(c("POST", "/api/enquiries", json=ENQUIRY), 201)["id"])


def new_code() -> str:
    return f"n-{uuid.uuid4().hex[:10]}"


# ---------------------------------------------------------------------------- enquiries


def test_an_enquiry_becomes_a_client_only_when_an_admin_approves(sales, admin) -> None:
    made, org = register(sales), new_code()
    path = f"/api/enquiries/{made}"
    ok(sales("POST", f"{path}/propose", json={"code": org, "row_version": 1}), 204)
    assert not run("SELECT 1 FROM core.organisations WHERE id = %s", org)
    row = enquiry(admin, made)
    assert (row["state"], row["may_decide"]) == ("proposed", True)
    assert not enquiry(sales, made)["may_decide"]
    ok(admin("POST", f"{path}/decide", json={"agree": True, "row_version": 2}), 204)
    assert run("SELECT name, kind, synthetic FROM core.organisations WHERE id = %s", org) == [
        ("Acme Tiles", "client", False)
    ]
    assert enquiry(sales, made)["state"] == "client"
    # Sales goes on with the client at once. The approval is in the trail, without names.
    ok(sales("POST", f"/api/orgs/{org}/enter"))
    assert {"client": org} in audit_of("swift", "enquiry.approved")
    trail = str(run("SELECT details FROM core.audit_entries WHERE entity_id = %s", made))
    assert "referral" in trail and "Asha" not in trail and "Acme" not in trail


def test_nobody_approves_the_client_they_proposed(client, sales) -> None:
    both = session(client, make_user("swift", "sales", "admin"))
    made = register(both)
    path = f"/api/enquiries/{made}"
    ok(both("POST", f"{path}/propose", json={"code": new_code(), "row_version": 1}), 204)
    refused = both("POST", f"{path}/decide", json={"agree": True, "row_version": 2})
    assert code(refused) == (403, "second_person")
    # Neither do the tables allow it, nor the other role.
    with pytest.raises(psycopg.errors.CheckViolation, match="second_person"):
        run("UPDATE core.enquiries SET decided_by_ref = proposed_by_ref WHERE id = %s", made)
    refused = sales("POST", f"{path}/decide", json={"agree": True, "row_version": 2})
    assert code(refused) == (403, "missing_capability")


def test_a_proposal_goes_back_with_a_reason_and_can_be_made_again(sales, admin) -> None:
    made = register(sales)
    path = f"/api/enquiries/{made}"
    taken = make_org()
    refused = sales("POST", f"{path}/propose", json={"code": taken, "row_version": 1})
    assert code(refused) == (409, "org_taken")
    refused = sales("POST", f"{path}/propose", json={"code": "no spaces", "row_version": 1})
    assert code(refused) == (422, "invalid_code")
    ok(sales("POST", f"{path}/propose", json={"code": new_code(), "row_version": 1}), 204)
    no = {"agree": False, "row_version": 2}
    assert code(admin("POST", f"{path}/decide", json=no)) == (422, "reason_needed")
    ok(admin("POST", f"{path}/decide", json={**no, "note": "Ask for the GST number"}), 204)
    row = enquiry(sales, made)
    assert (row["state"], row["note"]) == ("open", "Ask for the GST number")
    ok(sales("POST", f"{path}/propose", json={"code": new_code(), "row_version": 3}), 204)


def test_enquiries_change_with_a_version_and_close_with_a_reason(sales) -> None:
    made = register(sales)
    path = f"/api/enquiries/{made}"
    ok(sales("PUT", path, json={**ENQUIRY, "need": "For sixty people", "row_version": 1}), 204)
    assert code(sales("PUT", path, json={**ENQUIRY, "row_version": 1})) == (409, "stale")
    ok(sales("POST", f"{path}/lose", json={"reason": "price", "row_version": 2}), 204)
    again = sales("PUT", path, json={**ENQUIRY, "row_version": 3})
    assert code(again) == (409, "wrong_state")


def test_closed_enquiries_leave_after_the_period(sales) -> None:
    made, stays = register(sales), register(sales)
    ok(sales("POST", f"/api/enquiries/{made}/lose", json={"reason": "other", "row_version": 1}),
       204)  # fmt: skip
    run("UPDATE core.enquiries SET closed_at = now() - interval '3 years' WHERE id = %s", made)
    with session_scope("swift", worker_engine()) as db:
        gone = privacy.delete_old(db, "enquiries", utcnow() - timedelta(days=730))
    assert gone["enquiries"] >= 1
    left = {e["id"] for e in ok(sales("GET", "/api/enquiries"))}
    assert made not in left and stays in left


# ---------------------------------------------------------------------------- the wording


def test_a_wording_needs_a_second_person_and_then_never_changes(client, sales, admin) -> None:
    both = session(client, make_user("swift", "sales", "admin"))
    made = ok(both("POST", "/api/nda-templates", json={"title": "NDA", "body": BODY}), 201)["id"]
    path = f"/api/nda-templates/{made}"
    assert code(both("POST", f"{path}/approve", json={"row_version": 1})) == (403, "second_person")
    # An edit by somebody else makes that person the author.
    ok(sales("PUT", path, json={"title": "NDA 2", "body": BODY, "row_version": 1}), 204)
    assert code(admin("POST", f"{path}/approve", json={"row_version": 1})) == (409, "stale")
    ok(both("POST", f"{path}/approve", json={"row_version": 2}), 204)
    late = sales("PUT", path, json={"title": "NDA 3", "body": BODY, "row_version": 3})
    assert code(late) == (409, "immutable")
    with pytest.raises(psycopg.errors.CheckViolation, match="never changes"):
        run("UPDATE core.nda_templates SET body = 'x' WHERE id = %s", made)


@pytest.mark.parametrize(
    ("body", "expected"),
    [(BODY.replace("{{date}}", "{{salary}}"), "unknown_blank"),
     (BODY.replace("{{client}}", "you"), "blank_missing")],
)  # fmt: skip
def test_a_wording_with_wrong_blanks_is_refused(sales, body: str, expected: str) -> None:
    r = sales("POST", "/api/nda-templates", json={"title": "NDA", "body": body})
    assert code(r) == (422, expected)


# ---------------------------------------------------------------------------- agreements


def both_sides(client, org: str) -> tuple[Client, Client, Client]:  # type: ignore[no-untyped-def]
    seller = session(client, make_user("swift", "sales"), org)
    director = session(client, make_user("swift", "admin", display_name="Dir Ector"), org)
    theirs = session(client, factor(make_user(org, "client_admin", display_name="Client Head")))
    return seller, director, theirs


def signing(c: Client, made: str, **change: object) -> dict[str, object]:
    shown = ok(c("GET", f"/api/ndas/{made}"))
    return {"sha256": shown["sha256"], "job_title": "Head", "agree": True, **change}


def test_an_nda_counts_once_both_sides_signed_the_same_words(client, org, wording) -> None:
    seller, director, theirs = both_sides(client, org)
    seen = ok(seller("POST", "/api/ndas/preview", json=PARTY))
    made = ok(seller("POST", "/api/ndas", json=PARTY), 201)["id"]
    path = f"/api/ndas/{made}"
    shown = ok(theirs("GET", path))
    # A name that looks like a blank is not filled in a second time.
    assert "Acme {{date}} Pvt Ltd of 1 Hill Road, Mysuru" in shown["body"]
    assert (shown["body"], shown["template_number"]) == (seen["body"], wording)
    assert code(seller("POST", "/api/ndas", json=PARTY)) == (409, "nda_open")

    wrong = signing(theirs, made, sha256="0" * 64)
    assert code(theirs("POST", f"{path}/sign", json=wrong)) == (409, "stale")
    assert (
        theirs("POST", f"{path}/sign", json=signing(theirs, made, agree=False)).status_code == 422
    )
    ok(theirs("POST", f"{path}/sign", json=signing(theirs, made)), 204)
    twice = theirs("POST", f"{path}/sign", json=signing(theirs, made))
    assert code(twice) == (409, "already_signed")
    assert ok(theirs("GET", path))["state"] == "sent"
    ok(director("POST", f"{path}/sign", json=signing(director, made)), 204)
    done = ok(theirs("GET", path))
    assert (done["state"], done["may_sign"]) == ("signed", False)
    assert [(x["side"], x["name"]) for x in done["signatures"]] == [
        ("client", "Client Head"), ("swift", "Dir Ector"),
    ]  # fmt: skip
    assert code(seller("POST", f"{path}/cancel")) == (409, "wrong_state")
    assert [d["sha256"] for d in audit_of(org, "nda.completed")] == [shown["sha256"]]
    assert "Client Head" not in str(audit_of(org, "nda.signed"))


def test_signing_needs_a_second_factor_and_a_recent_sign_in(client, org, wording) -> None:
    seller, _, theirs = both_sides(client, org)
    made = ok(seller("POST", "/api/ndas", json=PARTY), 201)["id"]
    path = f"/api/ndas/{made}/sign"
    plain = session(client, make_user(org, "client_admin"))
    assert code(plain("POST", path, json=signing(plain, made))) == (403, "authenticator_needed")
    run("UPDATE core.user_sessions SET authenticated_at = now() - interval '1 hour'"
        " WHERE user_id = %s", theirs.user.id)  # type: ignore[attr-defined]  # fmt: skip
    late = theirs("POST", path, json=signing(theirs, made))
    assert code(late) == (403, "reauthentication_required")
    assert code(seller("POST", path, json=signing(seller, made))) == (403, "missing_capability")


def test_who_sent_it_does_not_sign_it(client, org, wording) -> None:
    both = session(client, make_user("swift", "sales", "admin"), org)
    made = ok(both("POST", "/api/ndas", json=PARTY), 201)["id"]
    refused = both("POST", f"/api/ndas/{made}/sign", json=signing(both, made))
    assert code(refused) == (403, "second_person")


def test_the_tables_refuse_what_the_service_refuses(client, org, wording) -> None:
    seller, _, theirs = both_sides(client, org)
    made = ok(seller("POST", "/api/ndas", json=PARTY), 201)["id"]
    sign = (
        "INSERT INTO core.nda_signatures (id, tenant_id, nda_id, side, by_ref, name, job_title,"
        " sha256, at) SELECT gen_random_uuid(), tenant_id, id, %s, {who}, 'x', 'x', {sha}, now()"
        " FROM core.ndas WHERE id = %s"
    )
    for who, sha in (("sent_by_ref", "sha256"), ("'other'", "'0'")):
        with pytest.raises(psycopg.errors.CheckViolation, match="cannot be signed"):
            run(sign.format(who=who, sha=sha), "swift", made)
    complete = "UPDATE core.ndas SET state = 'signed', signed_at = now() WHERE id = %s"
    with pytest.raises(psycopg.errors.CheckViolation, match="both sides"):
        run(complete, made)
    # The runtime role cannot change the words, or take a signature back.
    ok(theirs("POST", f"/api/ndas/{made}/sign", json=signing(theirs, made)), 204)
    for statement in (
        "UPDATE core.ndas SET body = 'x'", "DELETE FROM core.ndas",
        "UPDATE core.nda_signatures SET name = 'x'", "DELETE FROM core.nda_signatures",
    ):  # fmt: skip
        with psycopg.connect(f"{SUPER}/{DB}") as c:
            c.execute("SET ROLE swift_app")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(statement)  # type: ignore[arg-type]
    ok(seller("POST", f"/api/ndas/{made}/cancel"), 204)
    with pytest.raises(psycopg.errors.CheckViolation, match="closed agreement"):
        run("UPDATE core.ndas SET state = 'sent', cancelled_by_ref = NULL WHERE id = %s", made)


def test_agreements_stay_inside_their_client(client, org, wording) -> None:
    seller, _, _ = both_sides(client, org)
    made = ok(seller("POST", "/api/ndas", json=PARTY), 201)["id"]
    other = session(client, factor(make_user(make_org(), "client_admin")))
    assert ok(other("GET", "/api/ndas")) == []
    assert other("GET", f"/api/ndas/{made}").status_code == 404
    body = {"sha256": "0" * 64, "job_title": "x", "agree": True}
    assert other("POST", f"/api/ndas/{made}/sign", json=body).status_code == 404
    assert other("GET", "/api/enquiries").status_code == 403
    assert other("GET", "/api/nda-templates").status_code == 403
    # Not in Swift's own organisation either: an agreement always belongs to a client.
    home = session(client, make_user("swift", "sales"))
    assert code(home("POST", "/api/ndas", json=PARTY)) == (409, "client_only")


# ---------------------------------------------------------------------------- D-19


def test_staff_get_a_notice_period_before_they_need_an_authenticator(client) -> None:
    user = make_user("swift", "qa_reviewer")
    c = session(client, user)
    me = ok(c("GET", "/api/me"))
    assert me["mfa_required"] and not me["mfa_enrolled"]
    first = me["mfa_due_at"]
    assert first > (utcnow() + timedelta(days=13)).isoformat()
    # It is not an edit of the person, so nobody's open form goes stale.
    assert run("SELECT row_version FROM core.users WHERE id = %s", user.id) == [(1,)]
    # Signing in again does not move the date.
    assert ok(session(client, user)("GET", "/api/me"))["mfa_due_at"] == first
    run("UPDATE core.users SET mfa_due_at = now() WHERE id = %s", user.id)
    assert client().sign_in(user).json()["step"] == "mfa_enrol"


@pytest.mark.parametrize(
    ("role", "synthetic", "expected"),
    [("client_admin", False, True), ("client_admin", True, False), ("learning_lead", False, False),
     ("sme", False, False)],
)  # fmt: skip
def test_who_gets_the_notice(client, role: str, synthetic: bool, expected: bool) -> None:
    me = ok(session(client, make_user(make_org(synthetic=synthetic), role))("GET", "/api/me"))
    assert (me["mfa_due_at"] is not None, me["mfa_required"]) == (expected, expected)
