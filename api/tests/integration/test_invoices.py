"""P8.1: tax invoices, credit notes, payments with TDS, ageing and the accounting file."""

from __future__ import annotations

import csv
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psycopg
import pytest
from sqlalchemy.exc import DBAPIError

from app.adapters.storage import private_storage
from app.core import gst
from app.core.config import SWIFT_TENANT
from app.core.db import session_scope
from app.services.billing import invoices, paper
from tests.conftest import DB, SUPER, Client, make_org, make_user
from tests.integration.test_lifecycle import run, session
from tests.integration.test_quotations import TOTAL, Deal
from tests.integration.test_reports import tags_of, text_of
from tests.team import audit_of, code, ok, run_jobs

SETTINGS: dict[str, Any] = {
    "legal_name": "Swift Test Pvt Ltd", "address": "1 Test Road, Bengaluru",
    "gstin": "29AAGCB7383J1Z4", "prefix": "SSP", "work_sac": "998314", "work_rate": 1800,
    "amc_sac": "998319", "amc_rate": 1200, "signatory": "A Signatory",
    "bank": {"holder": "Swift Test", "name": "Test Bank", "account": "123456789",
             "ifsc": "TEST0000001"},
}  # fmt: skip
PROFILE: dict[str, Any] = {
    "legal_name": "Acme Pvt Ltd", "address": "1 Hill Road, Mysuru", "gstin": None, "state": "29",
    "row_version": 0,
}  # fmt: skip
SETTINGS_URL = "/api/billing/settings"


class Office:
    """Finance and an administrator in Swift's own organisation."""

    def __init__(self, client: Any) -> None:
        self.finance = session(client, make_user("swift", "finance"))
        self.admin = session(client, make_user("swift", "admin"))

    def write(self, who: Client | None = None, **change: Any) -> Any:
        waiting = ok(self.finance("GET", SETTINGS_URL))["waiting"]
        version = waiting["row_version"] if waiting else 0
        body = {**SETTINGS, "row_version": version, **change}
        return (who or self.finance)("PUT", SETTINGS_URL, json=body)

    def approve(self, who: Client | None = None) -> Any:
        version = ok(self.finance("GET", SETTINGS_URL))["waiting"]["row_version"]
        body = {"row_version": version}
        return (who or self.admin)("POST", f"{SETTINGS_URL}/approve", json=body)

    def settle(self, **change: Any) -> None:
        ok(self.write(**change), 204)
        ok(self.approve(), 204)


class Billed(Deal):
    """A client with a checked order."""

    def __init__(self, client: Any, org: str) -> None:
        super().__init__(client, org)
        self.order_id = str(ok(self.order(self.accepted()), 201)["id"])
        ok(self.check(self.order_id), 204)

    def profile(self, **change: Any) -> Any:
        return self.finance("PUT", "/api/billing/profile", json={**PROFILE, **change})

    def ask(self, step: int = 1, kind: str = "milestone", **more: Any) -> dict[str, Any]:
        return {"order_id": self.order_id, "kind": kind, "step": step, **more}

    def preview(self, ask: dict[str, Any]) -> Any:
        return self.finance("POST", "/api/invoices/preview", json=ask)

    def issue(self, step: int = 1, **more: Any) -> str:
        ask = self.ask(step, **more)
        body = {**ask, "fingerprint": ok(self.preview(ask))["fingerprint"]}
        return str(ok(self.finance("POST", "/api/invoices", json=body), 201)["id"])

    def read(self, invoice: str, who: Client | None = None) -> dict[str, Any]:
        return dict(ok((who or self.finance)("GET", f"/api/invoices/{invoice}")))

    def pay(self, invoice: str, amount: int, tds: int = 0, **change: Any) -> Any:
        body = {"received_on": "2026-01-10", "amount": amount, "tds": tds, "reference": "UTR 1"}
        return self.finance("POST", f"/api/invoices/{invoice}/payments", json={**body, **change})

    def credit(self, invoice: str, who: Client | None = None) -> Any:
        version = self.read(invoice)["row_version"]
        body = {"reason": "Wrong address", "row_version": version}
        return (who or self.finance)("POST", f"/api/invoices/{invoice}/credit", json=body)


@pytest.fixture
def office(client) -> Office:  # type: ignore[no-untyped-def]
    made = Office(client)
    made.settle()
    return made


@pytest.fixture
def billed(client, office, org) -> Billed:  # type: ignore[no-untyped-def]
    made = Billed(client, org)
    ok(made.profile(), 204)
    return made


def stored(key: str) -> bytes:
    return b"".join(private_storage().read(key))


def number(code: str) -> int:
    return int(code.rsplit("/", 1)[1])


# ---------------------------------------------------------------------------- settings


def test_nothing_is_issued_before_finance_filled_in_the_settings(client, org) -> None:
    # Other tests use the same Swift, so its settings are put aside for this one.
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        c.execute("SET session_replication_role = replica")
        c.execute("DELETE FROM core.billing_settings WHERE tenant_id = 'swift'")
    deal = Billed(client, org)
    assert ok(deal.finance("GET", "/api/invoices/open"))["missing"] == [
        "settings_missing", "profile_missing",
    ]  # fmt: skip
    assert code(deal.preview(deal.ask())) == (409, "settings_missing")
    office = Office(client)
    assert ok(office.finance("GET", SETTINGS_URL)) == {"current": None, "waiting": None}
    ok(office.write(), 204)
    assert code(deal.preview(deal.ask())) == (409, "settings_missing"), "not approved yet"
    ok(office.approve(), 204)
    assert code(deal.preview(deal.ask())) == (409, "profile_missing")
    ok(deal.profile(), 204)
    ok(deal.preview(deal.ask()))


def test_a_second_person_approves_a_changed_bank_account(client, office) -> None:
    both = session(client, make_user("swift", "finance", "admin"))
    before = ok(both("GET", SETTINGS_URL))["current"]
    bank = {**SETTINGS["bank"], "account": "987654321"}
    ok(office.write(both, bank=bank), 204)
    assert code(office.approve(both)) == (403, "own_settings")
    assert code(office.approve(office.finance)) == (403, "missing_capability")
    seen = ok(office.admin("GET", SETTINGS_URL))
    assert seen["current"] == before and seen["waiting"]["may_approve"]
    assert code(office.write(row_version=99)) == (409, "stale")
    run("UPDATE core.user_sessions SET authenticated_at = now() - interval '1 hour'"
        " WHERE user_id = %s", office.admin.user.id)  # fmt: skip
    assert code(office.approve()) == (403, "reauthentication_required")
    ok(office.approve(Office(client).admin), 204)
    now = ok(both("GET", SETTINGS_URL))
    assert now["current"]["data"]["bank"]["account"] == "987654321" and now["waiting"] is None
    assert "987654321" not in str(audit_of("swift", "billing.settings_written"))
    row = now["current"]["id"]
    for change in ("data = '{}'", "approved_by_ref = 'x'"):
        with pytest.raises(psycopg.errors.CheckViolation, match="never changes"):
            run(f"UPDATE core.billing_settings SET {change} WHERE id = %s", row)


@pytest.mark.parametrize(
    "change",
    [
        {"gstin": "29AAGCB7383J1Z5"}, {"prefix": "SWFT"}, {"prefix": "s"}, {"work_rate": 10_001},
        {"work_sac": "123456"}, {"bank": {**SETTINGS["bank"], "ifsc": "TEST1000001"}},
        {"bank": {**SETTINGS["bank"], "account": "12 34"}},
    ],
)  # fmt: skip
def test_settings_that_cannot_be_right(office, change) -> None:
    assert office.write(**change).status_code == 422


def test_settings_and_totals_stay_in_swifts_own_place(client, office, billed) -> None:
    body = {"month": "2026-01"}
    for who in (billed.finance, billed.buyer, billed.sales):
        assert who("GET", SETTINGS_URL).status_code == 403
        assert who("GET", "/api/billing/ageing").status_code == 403
        assert who("POST", "/api/billing/register", json=body).status_code == 403
    for who in (billed.buyer, billed.sales):
        for path in ("/api/invoices/open", "/api/billing/profile"):
            assert code(who("GET", path)) == (403, "missing_capability")
        assert who("POST", "/api/invoices/preview", json=billed.ask()).status_code == 403
    assert billed.sales("GET", "/api/invoices").status_code == 403


def test_a_client_is_in_the_state_of_its_gst_number(billed) -> None:
    other = billed.profile(gstin="27AAPFU0939F1ZV", row_version=1)
    assert code(other) == (409, "gstin_state")
    ok(billed.profile(gstin="27aapfu0939f1zv", state="27", row_version=1), 204)
    assert ok(billed.finance("GET", "/api/billing/profile"))["gstin"] == "27AAPFU0939F1ZV"
    assert code(billed.profile(row_version=1)) == (409, "stale")
    assert billed.profile(state="28", row_version=2).status_code == 422


# ---------------------------------------------------------------------------- issuing


def test_an_invoice_for_a_payment_step(billed) -> None:
    [order] = ok(billed.finance("GET", "/api/invoices/open"))["orders"]
    assert [(b["kind"], b["step"], b["amount"]) for b in order["open"]] == [
        ("milestone", 1, 841_500), ("milestone", 2, 841_500), ("milestone", 3, 867_003),
    ]  # fmt: skip
    made = billed.issue()
    seen = billed.read(made, billed.buyer)
    today = date.fromisoformat(seen["issued_on"])
    assert seen["due_on"] == str(today + timedelta(days=30))
    assert seen["code"].startswith(f"SSP/{gst.year_of(today)}/") and len(seen["code"]) == 15
    assert [seen[k] for k in ("taxable", "cgst", "sgst", "igst", "total")] == [
        841_500, 75_735, 75_735, 0, 992_970,
    ]  # fmt: skip
    assert (seen["description"], seen["sac"], seen["rate"]) == (
        "Forklift course: Start", "998314", 1800,
    )  # fmt: skip
    assert (seen["order_reference"], seen["place_of_supply"]) == ("PO/77", "Karnataka")
    assert (seen["status"], seen["outstanding"], seen["may_change"]) == ("open", 992_970, False)
    [order] = ok(billed.finance("GET", "/api/invoices/open"))["orders"]
    assert [b["step"] for b in order["open"]] == [2, 3]
    assert code(billed.preview(billed.ask())) == (409, "already_invoiced")
    assert audit_of(billed.org, "invoice.issued") == [{"code": seen["code"], "total": 992_970}]


def test_another_state_pays_igst(billed) -> None:
    ok(billed.profile(gstin="27AAPFU0939F1ZV", state="27", row_version=1), 204)
    seen = billed.read(billed.issue())
    assert [seen[k] for k in ("cgst", "sgst", "igst", "total")] == [0, 0, 151_470, 992_970]


def test_a_year_of_maintenance_is_invoiced_as_it_was_ordered(client, billed) -> None:
    """P8.2: finance no longer types the first day. The client's order has it."""
    pm = session(client, make_user("swift", "project_manager"), billed.org)
    assert code(billed.preview(billed.ask(kind="amc"))) == (409, "already_invoiced")
    delivered = {"order_id": billed.order_id, "delivered_on": "2024-01-01"}
    contract = ok(pm("POST", "/api/support/contracts", json=delivered), 201)["id"]
    assert code(billed.preview(billed.ask(kind="amc"))) == (409, "already_invoiced")
    periods = []
    for _ in range(2):
        [row] = ok(billed.buyer("GET", "/api/support/contracts"))
        offer = row["next_year"]
        body = {k: offer[k] for k in ("number", "starts_on", "amount")}
        path = f"/api/support/contracts/{contract}/years"
        ok(billed.buyer("POST", path, json=body), 201)
        periods.append((offer["starts_on"], offer["ends_on"]))
    typed = {**billed.ask(kind="amc"), "period_start": "2020-01-01"}
    assert billed.preview(typed).status_code == 422
    first = billed.read(billed.issue(kind="amc"))
    assert (first["taxable"], first["rate"], first["sac"]) == (471_751, 1200, "998319")
    second = billed.read(billed.issue(2, kind="amc"))
    assert [(x["period_start"], x["period_end"]) for x in (first, second)] == periods
    assert code(billed.preview(billed.ask(3, "amc"))) == (409, "already_invoiced")


def test_only_a_checked_order_can_be_invoiced(client, office, org) -> None:
    deal = Deal(client, org)
    order = ok(deal.order(deal.accepted()), 201)["id"]
    ok(deal.finance("PUT", "/api/billing/profile", json=PROFILE), 204)
    assert ok(deal.finance("GET", "/api/invoices/open"))["orders"] == []
    ask = {"order_id": order, "kind": "milestone", "step": 1}
    refused = deal.finance("POST", "/api/invoices/preview", json=ask)
    assert code(refused) == (409, "order_not_checked")


def test_what_was_not_on_the_screen_is_not_issued(office, billed) -> None:
    ask = billed.ask()
    seen = ok(billed.preview(ask))["fingerprint"]
    office.settle(work_rate=500)
    late = billed.finance("POST", "/api/invoices", json={**ask, "fingerprint": seen})
    assert code(late) == (409, "stale")
    assert billed.read(billed.issue())["rate"] == 500


def test_an_issued_invoice_never_changes(office, billed) -> None:
    made = billed.issue()
    before = billed.read(made)
    office.settle(address="2 New Road, Bengaluru")
    ok(billed.profile(legal_name="Other Ltd", row_version=1), 204)
    assert billed.read(made) == before
    for change in ("total = total + 1, taxable = taxable + 1", "code = 'x'", "buyer = '{}'",
                   "issued_on = '2020-01-01'", "due_on = '2040-01-01'"):  # fmt: skip
        with pytest.raises(psycopg.errors.CheckViolation, match="never changes"):
            run(f"UPDATE core.invoices SET {change} WHERE id = %s", made)
    with pytest.raises(DBAPIError, match="permission denied"), session_scope(billed.org) as db:
        db.connection().exec_driver_sql("DELETE FROM core.invoices")


def test_the_client_hears_about_it_by_mail(billed) -> None:
    run("UPDATE core.users SET email = 'buyer@acme.example' WHERE id = %s", billed.buyer.user.id)
    made = billed.issue()
    ok(billed.credit(made), 204)
    waiting = run(
        "SELECT task_name FROM procrastinate_jobs WHERE args->>'tenant_id' = %s ORDER BY id",
        billed.org,
    )
    names = ["invoice.print", "mail.send", "invoice.print_credit", "mail.send"]
    assert [x for (x,) in waiting] == names


# ---------------------------------------------------------------------------- numbers


def test_numbers_have_no_gaps_across_clients_and_at_the_same_time(client, office) -> None:
    deals = [Billed(client, make_org()) for _ in range(4)]
    for deal in deals:
        ok(deal.profile(), 204)
    first = number(deals[0].read(deals[0].issue(1))["code"])
    with ThreadPoolExecutor(4) as pool:
        made = list(pool.map(lambda d: d.issue(2), deals))
    codes = [number(d.read(m)["code"]) for d, m in zip(deals, made, strict=True)]
    assert sorted(codes) == [first + n for n in (1, 2, 3, 4)]


def test_the_same_step_cannot_be_invoiced_twice_at_the_same_time(billed) -> None:
    ask = billed.ask()
    body = {**ask, "fingerprint": ok(billed.preview(ask))["fingerprint"]}
    with ThreadPoolExecutor(4) as pool:
        replies = list(
            pool.map(lambda _: billed.finance("POST", "/api/invoices", json=body), range(4))
        )
    assert sorted(r.status_code for r in replies) == [201, 409, 409, 409]
    assert len(ok(billed.finance("GET", "/api/invoices"))) == 1


def test_a_number_that_was_not_used_is_given_again(billed) -> None:
    first = number(billed.read(billed.issue(1))["code"])
    with session_scope(billed.org) as db:
        taken, _ = invoices._take(db, "invoice", 5, 99_999, "SSP")
        assert number(taken) == first + 1
        assert db.tenant_id == billed.org
        db.rollback()
    assert number(billed.read(billed.issue(2))["code"]) == first + 1


def test_the_series_starts_again_with_the_financial_year(monkeypatch, billed) -> None:
    def at(*when: int) -> None:
        moment = datetime(*when, tzinfo=UTC)  # type: ignore[arg-type,misc]
        monkeypatch.setattr(invoices, "utcnow", lambda: moment)

    with psycopg.connect(f"{SUPER}/{DB}") as c:
        c.execute("DELETE FROM core.counters WHERE tenant_id = 'swift' AND name LIKE '%-6_-6_'")
    at(2061, 3, 31, 18, 29)  # 23:59 in India
    old = billed.read(billed.issue(1))
    at(2061, 3, 31, 18, 31)  # 00:01 in India
    new = billed.read(billed.issue(2))
    assert [(x["code"], x["issued_on"]) for x in (old, new)] == [
        ("SSP/60-61/00001", "2061-03-31"), ("SSP/61-62/00001", "2061-04-01"),
    ]  # fmt: skip
    # Another test may use these years again.
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        c.execute("SET session_replication_role = replica")
        c.execute("DELETE FROM core.invoices WHERE code LIKE 'SSP/6_-6_/%'")


# ---------------------------------------------------------------------------- credit notes


def test_a_credit_note_cancels_an_invoice_and_frees_the_step(billed) -> None:
    made = billed.issue()
    ok(billed.pay(made, 1000), 201)
    assert code(billed.credit(made)) == (409, "has_payments")
    with pytest.raises(psycopg.errors.CheckViolation, match="has payments"):
        run("UPDATE core.invoices SET credit_code = 'x', credited_on = now(),"
            " credited_by_ref = 'x', credit_reason = 'x' WHERE id = %s", made)  # fmt: skip
    [paid] = billed.read(made)["payments"]
    body = {"reason": "Typed wrong", "row_version": 1}
    ok(billed.finance("POST", f"/api/payments/{paid['id']}/void", json=body), 204)
    assert code(billed.credit(made, billed.buyer)) == (403, "missing_capability")
    ok(billed.credit(made), 204)
    seen = billed.read(made)
    assert (seen["status"], seen["outstanding"]) == ("credited", 0)
    assert seen["credit_code"].startswith("SSP-C/") and len(seen["credit_code"]) == 16
    assert code(billed.credit(made)) == (409, "credited")
    assert code(billed.pay(made, 1)) == (409, "credited")
    again = billed.read(billed.issue())
    assert again["code"] != seen["code"]
    # The first one stays, with its number.
    assert {x["status"] for x in ok(billed.buyer("GET", "/api/invoices"))} == {"credited", "open"}
    with pytest.raises(psycopg.errors.CheckViolation, match="never changes"):
        run("UPDATE core.invoices SET credit_reason = 'y' WHERE id = %s", made)


def test_a_credit_note_needs_a_recent_sign_in(billed) -> None:
    made = billed.issue()
    run("UPDATE core.user_sessions SET authenticated_at = now() - interval '1 hour'"
        " WHERE user_id = %s", billed.finance.user.id)  # fmt: skip
    assert code(billed.credit(made)) == (403, "reauthentication_required")


# ---------------------------------------------------------------------------- payments


def test_payments_and_tds_close_an_invoice(billed) -> None:
    made = billed.issue()
    ok(billed.pay(made, 500_000, 50_000), 201)
    assert billed.read(made)["outstanding"] == 442_970
    assert code(billed.pay(made, 442_971)) == (409, "too_much")
    assert code(billed.pay(made, 0, 841_500 - 50_000 + 1)) == (422, "tds_too_high")
    assert code(billed.pay(made, 0)) == (422, "nothing_received")
    assert code(billed.pay(made, 1, received_on="2999-01-01")) == (422, "date_ahead")
    ok(billed.pay(made, 408_820, 34_150), 201)
    seen = billed.read(made, billed.buyer)
    assert (seen["status"], seen["outstanding"], len(seen["payments"])) == ("paid", 0, 2)
    first = seen["payments"][0]["id"]
    body = {"reason": "Bounced", "row_version": 1}
    ok(billed.finance("POST", f"/api/payments/{first}/void", json=body), 204)
    again = billed.finance("POST", f"/api/payments/{first}/void", json=body)
    assert code(again) == (409, "stale")
    assert len(billed.read(made)["payments"]) == 2
    assert len(billed.read(made, billed.buyer)["payments"]) == 1
    for change in ("amount = 1", "tds = 1", "received_on = '2020-01-01'", "void_reason = 'z'"):
        with pytest.raises(psycopg.errors.CheckViolation, match="never changes"):
            run(f"UPDATE core.payments SET {change} WHERE id = %s", first)
    assert audit_of(billed.org, "invoice.paid")[0]["tds"] == 50_000
    assert "UTR" not in str(audit_of(billed.org, "invoice.paid"))


def test_two_payments_at_the_same_time_never_exceed_the_invoice(billed) -> None:
    made = billed.issue()
    with ThreadPoolExecutor(4) as pool:
        replies = list(pool.map(lambda _: billed.pay(made, 400_000), range(4)))
    assert sorted(r.status_code for r in replies) == [201, 201, 409, 409]
    with pytest.raises(psycopg.errors.CheckViolation, match="more than"):
        run("INSERT INTO core.payments (id, tenant_id, invoice_id, received_on, amount, tds,"
            " reference, recorded_by_ref) VALUES (gen_random_uuid(), %s, %s, now(), 300000, 0,"
            " '', 'x')", billed.org, made)  # fmt: skip


def test_another_client_finds_nothing(client, office, billed) -> None:
    made = billed.issue()
    other = Billed(client, make_org())
    for who in (other.buyer, other.finance):
        assert who("GET", f"/api/invoices/{made}").status_code == 404
        assert who("GET", f"/api/invoices/{made}/file").status_code == 404
    assert ok(other.buyer("GET", "/api/invoices")) == []
    assert other.pay(made, 1).status_code == 404
    assert code(other.preview(billed.ask())) == (404, "not_found")


def test_an_unpaid_invoice_stops_nobody(client, billed) -> None:
    made = billed.issue()
    age(made, 400)
    assert billed.read(made)["status"] == "overdue"
    worker = session(client, make_user(billed.org, "worker"))
    assert worker("GET", "/api/learn").status_code == 200
    assert worker("GET", "/api/invoices").status_code == 403


# ---------------------------------------------------------------------------- ageing and export


def age(invoice: str, days: int) -> None:
    """As if the last day to pay was so many days ago."""
    with session_scope(SWIFT_TENANT) as db:
        today = invoices.seller_today(db)
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        c.execute("SET session_replication_role = replica")
        c.execute("UPDATE core.invoices SET due_on = %s WHERE id = %s",
                  (today - timedelta(days=days), invoice))  # fmt: skip


def test_ageing_by_client(office, billed) -> None:
    for step, days in ((1, 30), (2, 31), (3, 91)):
        age(billed.issue(step), days)
    ok(billed.pay(ok(billed.finance("GET", "/api/invoices"))[0]["id"], 1000), 201)
    found = ok(office.finance("GET", "/api/billing/ageing"))
    [mine] = [c for c in found["clients"] if c["client"] == billed.org]
    whole = 992_970
    assert (mine["to_30"], mine["to_60"]) == (whole, whole)
    assert mine["over_90"] == 1_023_063 - 1000
    assert mine["total"] == mine["to_30"] + mine["to_60"] + mine["over_90"]
    assert found["sum"]["total"] == sum(c["total"] for c in found["clients"])


def test_the_accounting_file_holds_every_paper_of_the_month(office, billed) -> None:
    ok(billed.profile(legal_name="=HYPERLINK(1)", row_version=1), 204)
    first, second = billed.issue(1), billed.issue(2)
    ok(billed.credit(first), 204)
    today = billed.read(second)["issued_on"]
    ok(billed.pay(second, 900_000, 84_150, received_on=today, reference="+1"), 201)
    answer = office.finance("POST", "/api/billing/register", json={"month": today[:7]})
    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/csv")
    rows = [r for r in csv.DictReader(io.StringIO(answer.text.removeprefix("\ufeff")))
            if r["client"] == billed.org]  # fmt: skip
    assert [r["type"] for r in rows] == ["invoice", "invoice", "credit note", "payment"]
    assert rows[0]["client_name"] == "'=HYPERLINK(1)" and rows[3]["reference"] == "'+1"
    assert (rows[1]["taxable"], rows[1]["cgst"], rows[1]["total"]) == ("8415.0", "757.35", "9929.7")
    assert rows[2]["total"] == "-9929.7" and rows[2]["for_invoice"] == rows[0]["number"]
    assert (rows[3]["received"], rows[3]["tds"]) == ("9000.0", "841.5")
    assert audit_of("swift", "invoice.exported")[-1]["month"] == today[:7]
    empty = office.finance("POST", "/api/billing/register", json={"month": "2001-01"})
    assert len(empty.text.splitlines()) == 1


# ---------------------------------------------------------------------------- the PDF


def test_the_pdf_of_an_invoice_and_its_credit_note(billed) -> None:
    made = billed.issue()
    file = f"/api/invoices/{made}/file"
    assert billed.buyer("GET", file).status_code == 404
    assert run_jobs(billed.org) == ["invoice.print"]
    seen = billed.read(made, billed.buyer)
    assert seen["has_file"] and not seen["has_credit_file"]
    assert "http" in ok(billed.buyer("GET", file))["url"]
    pdf = stored(f"{billed.org}/invoices/{made}.pdf")
    text = text_of(pdf)
    for words in ("Tax invoice", seen["code"], "29AAGCB7383J1Z4", "Karnataka (29)", "998314",
                  "CGST at 9%", "757.35", "9,929.70", "123456789", "not registered"):  # fmt: skip
        assert words in text, words
    assert b"pdfuaid:part>1<" in pdf.replace(b" ", b"")
    assert {"H1", "Table", "TR", "TH", "TD"} <= tags_of(pdf)
    ok(billed.credit(made), 204)
    run_jobs(billed.org)
    assert "http" in ok(billed.buyer("GET", f"{file}?credit_note=true"))["url"]
    note = text_of(stored(f"{billed.org}/invoices/{made}-credit.pdf"))
    for words in ("Credit note", billed.read(made)["credit_code"], seen["code"], "Wrong address"):
        assert words in note, words
    # The invoice itself was made once and is still the same file.
    assert stored(f"{billed.org}/invoices/{made}.pdf") == pdf


def test_text_from_a_client_is_not_markup_in_the_pdf(billed) -> None:
    name = '#panic("x") *bold* $x$ <label>'
    ok(billed.profile(legal_name=name, row_version=1), 204)
    with session_scope(billed.org) as db:
        found = paper.data(
            next(i for i, _ in invoices.open_sums(db)), credit=False
        ) if billed.issue() else {}  # fmt: skip
    assert name in text_of(paper.render(found))


def test_the_total_of_all_steps_is_the_total_of_the_offer(billed) -> None:
    assert sum(billed.read(billed.issue(n))["taxable"] for n in (1, 2, 3)) == TOTAL
