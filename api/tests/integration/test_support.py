"""P8.2: warranty, yearly maintenance, reminders and tickets."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import psycopg
import pytest

from app.core.db import session_scope, worker_engine
from app.services.support import contracts
from tests.conftest import Client, make_org, make_user
from tests.integration.test_assets import mails
from tests.integration.test_lifecycle import run, session
from tests.integration.test_quotations import Deal
from tests.integration.test_resolve import ask
from tests.team import audit_of, code, ok

YEAR_PRICE = 471_751


def today() -> date:
    return (datetime.now(UTC) + timedelta(hours=5, minutes=30)).date()  # as in the test clients


def ago(days: int) -> str:
    return str(today() - timedelta(days=days))


class Care(Deal):
    """A client with a checked order: 90 days of warranty, and years with 10 hours of changes."""

    def __init__(self, client: Any, org: str, **offer: Any) -> None:
        super().__init__(client, org)
        self.make = client
        self.pm = session(client, make_user("swift", "project_manager"), org)
        self.lead = session(client, make_user(org, "learning_lead", display_name="Lead"))
        quote = self.draft(**{"amc_hours": 10, **offer})
        ok(self.sales("POST", f"/api/quotations/{quote}/send", json={"row_version": 1}), 204)
        ok(self.answer(quote), 204)
        self.order_id = str(ok(self.order(quote), 201)["id"])
        ok(self.check(self.order_id), 204)

    def deliver(self, days_ago: int, who: Client | None = None) -> Any:
        body = {"order_id": self.order_id, "delivered_on": ago(days_ago)}
        return (who or self.pm)("POST", "/api/support/contracts", json=body)

    def contract(self, who: Client | None = None) -> dict[str, Any]:
        [row] = ok((who or self.buyer)("GET", "/api/support/contracts"))
        return dict(row)

    def year(self, who: Client | None = None, **change: Any) -> Any:
        row = self.contract()
        offer = row["next_year"] or {"number": 9, "starts_on": ago(0), "amount": 1}
        body = {k: offer[k] for k in ("number", "starts_on", "amount")} | change
        path = f"/api/support/contracts/{row['id']}/years"
        return (who or self.buyer)("POST", path, json=body)

    def ask(self, kind: str = "fault", who: Client | None = None, **change: Any) -> Any:
        body = {"kind": kind, "title": "Lesson 2", "body": "It stops.",
                "contract_id": self.contract()["id"], **change}  # fmt: skip
        return (who or self.lead)("POST", "/api/support/tickets", json=body)

    def ticket(self, kind: str = "fault", **change: Any) -> str:
        return str(ok(self.ask(kind, **change), 201)["id"])

    def see(self, ticket: str) -> dict[str, Any]:
        return dict(ok(self.pm("GET", f"/api/support/tickets/{ticket}")))

    def read(self, ticket: str, who: Client | None = None) -> dict[str, Any]:
        return dict(ok((who or self.lead)("GET", f"/api/client/tickets/{ticket}")))

    def act(self, ticket: str, what: str, who: Client | None = None, **body: Any) -> Any:
        full = {"row_version": self.see(ticket)["row_version"], **body}
        return (who or self.pm)("POST", f"/api/support/tickets/{ticket}/{what}", json=full)

    def judge(self, ticket: str, kind: str, hours: float = 0) -> str:
        ok(self.act(ticket, "check", kind=kind, hours=hours), 204)
        return str(self.see(ticket)["cover"])

    def say(self, ticket: str, text: str = "Hello", **more: Any) -> Any:
        body = {"text": text, **more}
        return self.pm("POST", f"/api/support/tickets/{ticket}/replies", json=body)

    def answer_back(self, ticket: str, text: str = "Thanks", who: Client | None = None) -> Any:
        path = f"/api/client/tickets/{ticket}/replies"
        return (who or self.lead)("POST", path, json={"text": text})


@pytest.fixture
def care(client, org) -> Care:  # type: ignore[no-untyped-def]
    return Care(client, org)


# ---------------------------------------------------------------------------- cover


def test_the_warranty_runs_from_the_delivery(care) -> None:
    before = care.contract()
    assert (before["id"], before["cover"], before["next_year"]) == (None, None, None)
    ahead = {"order_id": care.order_id, "delivered_on": str(today() + timedelta(days=1))}
    assert code(care.pm("POST", "/api/support/contracts", json=ahead)) == (422, "date_ahead")
    ok(care.deliver(90), 201)
    seen = care.contract()
    assert (seen["cover"], seen["covered_until"], seen["warranty_until"]) == (
        "warranty", str(today()), str(today()),
    )  # fmt: skip
    assert code(care.deliver(1)) == (409, "delivered_already")
    # A typing mistake can be corrected, and only by somebody who saw the newest version.
    path = f"/api/support/contracts/{seen['id']}"
    fix = {"delivered_on": ago(91), "row_version": 1}
    ok(care.pm("PUT", path, json=fix), 204)
    assert code(care.pm("PUT", path, json=fix)) == (409, "stale")
    assert care.contract()["cover"] is None
    assert [x["day"] for x in audit_of(care.org, "care.corrected")] == [ago(91)]


def test_only_a_checked_order_has_a_delivery(client, org) -> None:
    deal = Deal(client, org)
    pm = session(client, make_user("swift", "project_manager"), org)
    order = ok(deal.order(deal.accepted()), 201)["id"]
    assert ok(pm("GET", "/api/support/contracts")) == []
    body = {"order_id": order, "delivered_on": ago(1)}
    assert code(pm("POST", "/api/support/contracts", json=body)) == (409, "order_not_checked")
    with pytest.raises(psycopg.errors.CheckViolation, match="not checked"):
        run("INSERT INTO core.care_contracts (id, tenant_id, order_id, delivered_on,"
            " warranty_until, recorded_by_ref) VALUES (gen_random_uuid(), %s, %s, now(), now(),"
            " 'x')", org, order)  # fmt: skip


def test_the_client_orders_maintenance_year_by_year(care) -> None:
    ok(care.deliver(10), 201)
    ends = date.fromisoformat(care.contract()["warranty_until"])
    offer = care.contract()["next_year"]
    first = ends + timedelta(days=1)
    assert (offer["number"], offer["starts_on"], offer["amount"], offer["hours"]) == (
        1, str(first), YEAR_PRICE, 10,
    )  # fmt: skip
    ok(care.year(), 201)
    after = care.contract()
    assert (after["cover"], after["next_year"]) == ("warranty", None)
    assert after["covered_until"] == offer["ends_on"]
    assert 364 <= (date.fromisoformat(offer["ends_on"]) - first).days <= 365
    assert code(care.year()) == (409, "no_year")  # one already waits for its start
    assert audit_of(care.org, "care.year_ordered") == [{"year": 1, "amount": YEAR_PRICE}]
    # What the client ordered rests on this date, so the date stays.
    fix = {"delivered_on": ago(20), "row_version": after["row_version"]}
    path = f"/api/support/contracts/{after['id']}"
    assert code(care.pm("PUT", path, json=fix)) == (409, "year_ordered")
    with pytest.raises(psycopg.errors.CheckViolation, match="after this date"):
        run("UPDATE core.care_contracts SET delivered_on = now(), warranty_until = now()"
            " WHERE tenant_id = %s", care.org)  # fmt: skip
    with pytest.raises(psycopg.errors.CheckViolation, match="never changes"):
        run("UPDATE core.care_years SET amount = 1 WHERE tenant_id = %s", care.org)


def test_nobody_pays_for_days_without_cover(care) -> None:
    ok(care.deliver(200), 201)
    assert care.contract()["cover"] is None
    assert care.contract()["next_year"]["starts_on"] == str(today())
    ok(care.year(), 201)
    seen = care.contract()
    assert (seen["cover"], seen["next_year"]["number"]) == ("maintenance", 2)
    ok(care.year(), 201)
    with pytest.raises(psycopg.errors.CheckViolation, match="too early"):
        run("INSERT INTO core.care_years (id, tenant_id, contract_id, number, starts_on, ends_on,"
            " amount, hours, ordered_by_ref, ordered_at) SELECT gen_random_uuid(), tenant_id, id,"
            " 3, now(), now() + interval '9 days', 1, 0, 'x', now() FROM core.care_contracts"
            " WHERE tenant_id = %s", care.org)  # fmt: skip


def test_only_the_client_orders_and_only_what_the_screen_showed(care) -> None:
    ok(care.deliver(10), 201)
    for who in (care.lead, care.pm, care.sales, care.finance):
        assert code(care.year(who)) == (403, "missing_capability")
    for change in ({"amount": 1}, {"starts_on": ago(0)}, {"number": 2}):
        assert code(care.year(**change)) == (409, "stale")
    run("UPDATE core.user_sessions SET authenticated_at = now() - interval '1 day'"
        " WHERE tenant_id = %s", care.org)  # fmt: skip
    assert code(care.year()) == (403, "reauthentication_required")
    assert care.contract()["years"] == []


def test_two_orders_at_once_make_one_year(care) -> None:
    ok(care.deliver(10), 201)
    with ThreadPoolExecutor(2) as pool:
        done = sorted(r.status_code for r in pool.map(lambda _: care.year(), range(2)))
    assert done == [201, 409] and len(care.contract()["years"]) == 1


def test_prices_are_for_the_people_who_deal_with_them(care) -> None:
    ok(care.deliver(200), 201)
    ok(care.year(), 201)
    for who, price in (
        (care.buyer, YEAR_PRICE), (care.sales, YEAR_PRICE), (care.finance, YEAR_PRICE),
        (care.pm, None), (care.lead, None),
    ):  # fmt: skip
        seen = care.contract(who)
        assert seen["years"][0]["amount"] == price and seen["next_year"]["amount"] == price
    worker = session(care.make, make_user(care.org))
    for path in ("support/contracts", "support/tickets"):
        assert code(worker("GET", f"/api/{path}")) == (403, "missing_capability")


def test_a_quotation_without_maintenance_offers_no_year(client, org) -> None:
    care = Care(client, org, amc_rate=None, amc_hours=0)
    ok(care.deliver(1), 201)
    assert (care.contract()["offered"], care.contract()["next_year"]) == (False, None)
    assert code(care.year()) == (409, "no_year")
    lost = care.sales("POST", "/api/quotations", json={**_offer(), "amc_rate": None})
    assert code(lost) == (422, "hours_without_amc")


def _offer() -> dict[str, Any]:
    from tests.integration.test_quotations import offer

    return offer(amc_hours=10)


# ---------------------------------------------------------------------------- reminders


def remind(org: str, day: date, hour: int = 6) -> int:
    at = datetime.combine(day, time(hour, 30), UTC)  # 6:30 is noon in India
    with session_scope(org, worker_engine()) as db:
        return contracts.remind(db, at)


def test_reminders_come_once_at_60_30_and_7_days_and_at_the_end(care) -> None:
    run("UPDATE core.users SET email = id || '@example.test' WHERE tenant_id = %s OR id IN"
        " (SELECT user_id FROM core.staff_assignments WHERE client_id = %s)",
        care.org, care.org)  # fmt: skip
    ok(care.deliver(0), 201)
    end = date.fromisoformat(care.contract()["covered_until"])
    left = (90, 61, 60, 59, 30, 29, 8, 7, 0, -1, -2)
    assert [remind(care.org, end - timedelta(days=d)) for d in left] == [
        0, 0, 1, 0, 1, 0, 0, 1, 0, 1, 0,
    ]  # fmt: skip
    # The client administrator, sales and the project manager.
    assert mails(care.org, "care_ending") == 9
    assert mails(care.org, "care_ended") == 3
    assert care.contract()["row_version"] == 1  # a reminder is not a change
    # A year that the client orders starts the reminders again, for its own end.
    ok(care.year(), 201)
    assert mails(care.org, "care_ordered") == 2  # finance and the project manager
    later = date.fromisoformat(care.contract()["covered_until"])
    assert remind(care.org, end - timedelta(days=7)) == 0
    assert remind(care.org, later - timedelta(days=60), hour=20) == 0  # at night
    assert remind(care.org, later - timedelta(days=60)) == 1


# ---------------------------------------------------------------------------- the plan


def test_the_plan_decides_what_is_included(care) -> None:
    ok(care.deliver(10), 201)
    first, second = care.ticket("fault"), care.ticket("question")
    assert (care.judge(first, "fault"), care.judge(second, "question")) == ("warranty",) * 2
    # The client called it a fault, but it is a change, and the warranty covers no changes.
    third = care.ticket("fault")
    assert code(care.act(third, "check", kind="change")) == (422, "hours_needed")
    assert care.judge(third, "change", 2) == "outside"
    assert care.read(third)["asked_kind"] == "fault"
    assert care.judge(care.ticket("danger"), "danger") == "danger"


def test_changes_use_up_the_hours_of_the_year(care) -> None:
    ok(care.deliver(200), 201)
    ok(care.year(), 201)
    first, second = care.ticket("change"), care.ticket("change")
    assert care.see(first)["hours_left"] == 10
    assert care.judge(first, "change", 6.1) == "maintenance"  # quarters: 6.0
    assert care.see(second)["hours_left"] == 4
    assert care.judge(second, "change", 4.25) == "outside"
    assert care.judge(second, "change", 4) == "maintenance"
    assert care.contract()["years"][0]["hours_used"] == 10
    # A better estimate of the same ticket counts once.
    assert care.judge(first, "change", 6) == "maintenance"
    third = care.ticket("fault")
    assert care.judge(third, "fault") == "maintenance"  # faults need no hours


def test_two_estimates_at_once_do_not_overdraw_the_year(care) -> None:
    ok(care.deliver(200), 201)
    ok(care.year(), 201)
    both = [care.ticket("change"), care.ticket("change")]
    with ThreadPoolExecutor(2) as pool:
        covers = sorted(pool.map(lambda x: care.judge(x, "change", 6), both))
    assert covers == ["maintenance", "outside"]


def test_without_cover_only_a_danger_can_be_raised(care) -> None:
    ok(care.deliver(90), 201)
    early = care.ticket("fault")
    # Tomorrow the warranty is over.
    run("UPDATE core.care_contracts SET warranty_until = warranty_until - 1 WHERE tenant_id = %s",
        care.org)  # fmt: skip
    for kind in ("fault", "question", "change"):
        assert code(care.ask(kind)) == (409, "not_covered")
        assert code(care.ask(kind, care.pm)) == (409, "not_covered")
    assert care.judge(care.ticket("danger"), "danger") == "danger"
    ok(care.ask("danger", contract_id=None), 201)
    assert code(care.ask("fault", contract_id=None)) == (422, "contract_needed")
    # What is open goes on.
    ok(care.answer_back(early), 204)
    ok(care.say(early), 204)
    # And workers still get their guides (D-13).
    worker = session(care.make, make_user(care.org))
    ask(worker, care.org, query="forklift")


def test_the_day_it_was_raised_decides(care) -> None:
    ok(care.deliver(90), 201)
    ticket = care.ticket("fault")
    run("UPDATE core.care_contracts SET delivered_on = delivered_on - 5 WHERE tenant_id = %s",
        care.org)  # fmt: skip
    run("ALTER TABLE core.tickets DISABLE TRIGGER guard")
    try:
        run("UPDATE core.tickets SET raised_on = raised_on - 5 WHERE id = %s", ticket)
        run("UPDATE core.care_contracts SET warranty_until = warranty_until - 3"
            " WHERE tenant_id = %s", care.org)  # fmt: skip
    finally:
        run("ALTER TABLE core.tickets ENABLE TRIGGER guard")
    assert care.contract()["cover"] is None
    assert care.judge(ticket, "fault") == "warranty"


# ---------------------------------------------------------------------------- a ticket's way


def test_a_ticket_from_the_question_to_the_answer(care) -> None:
    ok(care.deliver(1), 201)
    ticket = care.ticket("question")
    seen = care.read(ticket)
    assert (seen["code"], seen["state"], seen["raised_by"]) == (
        f"{care.org.upper()}-T0001", "new", "Lead",
    )  # fmt: skip
    assert code(care.act(ticket, "solve", text="Done")) == (409, "check_first")
    ok(care.say(ticket, "Which phone?", waiting=True), 204)
    assert care.read(ticket)["state"] == "waiting"
    ok(care.answer_back(ticket, "A small one"), 204)
    assert care.read(ticket)["state"] == "new"
    care.judge(ticket, "question")
    ok(care.act(ticket, "solve", text="Use the menu"), 204)
    assert code(care.act(ticket, "solve", text="Again")) == (409, "ticket_closed")
    assert code(care.say(ticket)) == (409, "ticket_closed")
    # An answer within 14 days opens it again.
    ok(care.answer_back(ticket, "Still broken", care.buyer), 204)
    again = care.read(ticket)
    assert again["state"] == "open"
    assert [e["kind"] for e in again["entries"]] == [
        "message", "message", "checked", "solved", "reopened",
    ]  # fmt: skip
    ok(care.act(ticket, "solve", text="Now it works"), 204)
    run("UPDATE core.tickets SET solved_at = now() - interval '15 days' WHERE id = %s", ticket)
    assert care.read(ticket)["may_reply"] is False
    assert code(care.answer_back(ticket)) == (409, "ticket_closed")


def test_notes_never_reach_the_client(care) -> None:
    ok(care.deliver(1), 201)
    ticket = care.ticket()
    ok(care.say(ticket, "margin is thin", note=True), 204)
    ok(care.say(ticket, "We look at it"), 204)
    assert "margin is thin" in json.dumps(care.see(ticket))
    shown = json.dumps(care.read(ticket)) + json.dumps(ok(care.lead("GET", "/api/support/tickets")))
    assert "margin" not in shown and "note" not in shown and "hours_left" not in shown
    for who in (care.lead, care.buyer):
        assert code(who("GET", f"/api/support/tickets/{ticket}")) == (403, "missing_capability")
    sly = {"text": "x", "note": True}
    path = f"/api/client/tickets/{ticket}/replies"
    assert care.lead("POST", path, json=sly).status_code == 422
    for what in ("check", "solve", "change", "replies"):
        r = care.lead("POST", f"/api/support/tickets/{ticket}/{what}", json={})
        assert code(r) == (403, "missing_capability")


def test_words_stay_out_of_mail_and_audit(care) -> None:
    run("UPDATE core.users SET email = id || '@example.test' WHERE tenant_id = %s OR id IN"
        " (SELECT user_id FROM core.staff_assignments WHERE client_id = %s)",
        care.org, care.org)  # fmt: skip
    ok(care.deliver(1), 201)
    ticket = care.ticket(title="planted title", body="planted body")
    ok(care.say(ticket, "planted answer"), 204)
    ok(care.answer_back(ticket, "planted reply"), 204)
    care.ticket("danger")
    counted = {t: mails(care.org, t) for t in ("ticket_new", "ticket_danger", "ticket_answer",
                                               "ticket_replied")}  # fmt: skip
    assert counted == dict.fromkeys(counted, 1)  # the project manager, or whoever raised it
    from app.core.security import unseal

    [(sealed,)] = run("SELECT string_agg(sealed_message, ' ') FROM core.mail_messages"
                      " WHERE tenant_id = %s AND template = 'ticket_new'", care.org)  # fmt: skip
    assert "planted" not in unseal(str(sealed))
    [(details,)] = run("SELECT string_agg(details::text, ' ') FROM core.audit_entries"
                       " WHERE tenant_id = %s", care.org)  # fmt: skip
    assert "planted" not in str(details)


def test_a_danger_comes_first_and_stays_a_ticket_after_a_call(care) -> None:
    ok(care.deliver(1), 201)
    care.ticket()
    urgent = ok(care.ask("danger", care.pm), 201)["id"]
    care.ticket()
    assert ok(care.pm("GET", "/api/support/tickets"))[0]["id"] == urgent
    care.judge(urgent, "danger")
    ok(care.act(urgent, "solve", text="Withdrawn"), 204)
    assert ok(care.pm("GET", "/api/support/tickets"))[0]["id"] != urgent


# ---------------------------------------------------------------------------- outside the plan


def test_work_outside_the_plan_is_decided_by_the_client(client, studio) -> None:
    care = Care(client, studio.org)
    care.pm = studio.pm
    project = studio.project()
    ok(care.deliver(1), 201)
    ticket = care.ticket("change", title="A new lesson")
    way = {"project_id": project["id"], "hours": 12, "days": 3}
    assert code(care.act(ticket, "change", **way)) == (409, "included")
    care.judge(ticket, "change", 12)
    assert [p["id"] for p in ok(care.pm("GET", "/api/support/projects"))] == [project["id"]]
    ok(care.act(ticket, "change", **way), 204)
    seen = care.read(ticket)
    assert (seen["state"], seen["change"]["state"]) == ("moved", "estimated")
    [change] = ok(studio.pm("GET", f"/api/projects/{project['id']}/changes"))["changes"]
    assert (change["code"], change["billing"], change["hours"], change["days"]) == (
        seen["change"]["code"], "billable", 12, 3,
    )  # fmt: skip
    assert change["title"].endswith("-T0001 A new lesson")
    # The people who raised it cannot spend the money. The client's reviewer decides.
    path = f"/api/changes/{change['id']}/decision"
    decision = {"accept": False, "row_version": change["row_version"]}
    assert care.lead("PUT", path, json=decision).status_code == 403
    ok(studio.reviewer("PUT", path, json=decision), 204)
    assert care.read(ticket)["change"]["state"] == "declined"
    # It is over for the ticket, whichever way it is tried.
    assert code(care.answer_back(ticket)) == (409, "ticket_closed")
    assert code(care.act(ticket, "check", kind="fault")) == (409, "ticket_closed")
    with pytest.raises(psycopg.errors.CheckViolation, match="stays"):
        run("UPDATE core.tickets SET state = 'open', change_id = NULL WHERE id = %s", ticket)


def test_included_work_never_becomes_a_bill(client, studio) -> None:
    care = Care(client, studio.org)
    care.pm = studio.pm
    project = studio.project()
    ok(care.deliver(1), 201)
    ticket = care.ticket()
    care.judge(ticket, "fault")
    way = {"project_id": project["id"], "hours": 1, "days": 0}
    assert code(care.act(ticket, "change", **way)) == (409, "included")
    assert ok(studio.pm("GET", f"/api/projects/{project['id']}/changes"))["changes"] == []
    with pytest.raises(psycopg.errors.CheckViolation, match="stays"):
        run("UPDATE core.tickets SET body = 'x' WHERE id = %s", ticket)


# ---------------------------------------------------------------------------- other clients


def test_another_client_reaches_nothing(care, client) -> None:
    ok(care.deliver(1), 201)
    ticket = care.ticket()
    contract = care.contract()["id"]
    other = session(client, make_user(make_org(), "client_admin"))
    assert ok(other("GET", "/api/support/contracts")) == []
    assert ok(other("GET", "/api/support/tickets")) == []
    assert other("GET", f"/api/client/tickets/{ticket}").status_code == 404
    reply = {"text": "x"}
    assert other("POST", f"/api/client/tickets/{ticket}/replies", json=reply).status_code == 404
    year = {"number": 1, "starts_on": ago(0), "amount": 1}
    path = f"/api/support/contracts/{contract}/years"
    assert other("POST", path, json=year).status_code == 404
    new = {"kind": "fault", "title": "x", "body": "x", "contract_id": contract}
    assert other("POST", "/api/support/tickets", json=new).status_code == 404
    # A project manager of another client, too.
    pm = session(client, make_user("swift", "project_manager"), make_org())
    assert pm("GET", f"/api/support/tickets/{ticket}").status_code == 404
    late = {"order_id": care.order_id, "delivered_on": ago(1)}
    assert pm("POST", "/api/support/contracts", json=late).status_code == 404
