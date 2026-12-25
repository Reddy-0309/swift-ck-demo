"""P7.3: quotations, purchase orders and the check by finance."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import psycopg
import pytest

from app.core.security import utcnow
from app.schemas.lifecycle import QuotationIn
from app.services.lifecycle.quotations import _sums, share
from tests.conftest import DB, SUPER, Client, make_org, make_user
from tests.integration.test_lifecycle import factor, run, session
from tests.team import Team, audit_of, code, ok

QUOTE: dict[str, Any] = {
    "title": "Forklift course", "scope": "One course in two languages.",
    "lines": [
        {"text": "Storyboard", "quantity": "2.5", "unit": "day", "price": 1_000_001},
        {"text": "Recording", "quantity": 1, "unit": "piece", "price": 50_000},
    ],
    "milestones": [{"title": "Start", "percent": 33}, {"title": "Storyboard", "percent": 33},
                   {"title": "Delivery", "percent": 34}],
    "payment_days": 30, "warranty_days": 90, "amc_rate": 1850,
}  # fmt: skip
TOTAL = 2_550_003


def offer(**change: Any) -> dict[str, Any]:
    until = (utcnow() + timedelta(days=30)).date().isoformat()
    return {**QUOTE, "valid_until": until, **change}


class Deal:
    def __init__(self, client: Any, org: str) -> None:
        self.org = org
        self.sales = session(client, make_user("swift", "sales"), org)
        self.finance = session(client, make_user("swift", "finance"), org)
        self.buyer = session(client, factor(make_user(org, "client_admin", display_name="Buyer")))

    def draft(self, **change: Any) -> str:
        return str(ok(self.sales("POST", "/api/quotations", json=offer(**change)), 201)["id"])

    def look(self, quote: str, who: Client | None = None) -> dict[str, Any]:
        return dict(ok((who or self.sales)("GET", f"/api/quotations/{quote}")))

    def sent(self) -> str:
        quote = self.draft()
        ok(self.sales("POST", f"/api/quotations/{quote}/send", json={"row_version": 1}), 204)
        return quote

    def answer(self, quote: str, *, accept: bool = True, **change: Any) -> Any:
        body = {"sha256": self.look(quote)["sha256"], "accept": accept, **change}
        return self.buyer("POST", f"/api/quotations/{quote}/decide", json=body)

    def accepted(self) -> str:
        quote = self.sent()
        ok(self.answer(quote), 204)
        return quote

    def order(self, quote: str, **change: Any) -> Any:
        body = {"reference": "PO/77", "ordered_on": "2026-01-05", "amount": TOTAL, **change}
        return self.buyer("POST", f"/api/quotations/{quote}/orders", json=body)

    def check(self, order: str, who: Client | None = None, **change: Any) -> Any:
        body = {"verified": True, "row_version": 1, **change}
        return (who or self.finance)("POST", f"/api/orders/{order}/check", json=body)


@pytest.fixture
def deal(client, org) -> Deal:  # type: ignore[no-untyped-def]
    return Deal(client, org)


def test_sums_are_exact_to_the_paisa() -> None:
    done = _sums(QuotationIn.model_validate(offer()))
    # 2.5 x 10,000.01 rupees is 25,000.025 rupees, which rounds up.
    assert [x["amount"] for x in done["lines"]] == [2_500_003, 50_000]
    assert done["total"] == TOTAL
    assert [x["amount"] for x in done["milestones"]] == [841_500, 841_500, 867_003]
    assert sum(x["amount"] for x in done["milestones"]) == TOTAL
    assert share(TOTAL, 1850) == 471_751


def test_an_offer_gets_its_number_when_it_is_sent_and_then_stays(deal) -> None:
    quote = deal.draft()
    path = f"/api/quotations/{quote}"
    assert deal.look(quote)["code"] is None
    assert deal.buyer("GET", path).status_code == 404
    assert ok(deal.buyer("GET", "/api/quotations")) == []
    ok(deal.sales("PUT", path, json={**offer(title="Better"), "row_version": 1}), 204)
    assert code(deal.sales("PUT", path, json={**offer(), "row_version": 1})) == (409, "stale")
    ok(deal.sales("POST", f"{path}/send", json={"row_version": 2}), 204)
    seen = deal.look(quote, deal.buyer)
    assert seen["code"] == f"{deal.org.upper()}-Q0001" and seen["may_decide"]
    assert (seen["total"], seen["amc_amount"]) == (TOTAL, 471_751)
    late = deal.sales("PUT", path, json={**offer(), "row_version": 3})
    assert code(late) == (409, "immutable")
    assert code(deal.sales("DELETE", f"{path}?row_version=3")) == (409, "immutable")
    for change in ("total = 1", "title = 'x'", "author_ref = 'x'", "state = 'draft'"):
        with pytest.raises(psycopg.errors.CheckViolation):
            run(f"UPDATE core.quotations SET {change} WHERE id = %s", quote)
    with pytest.raises(psycopg.errors.CheckViolation, match="stays"):
        run("DELETE FROM core.quotations WHERE id = %s", quote)


def test_a_changed_offer_is_a_new_one(deal) -> None:
    first = deal.sent()
    path = f"/api/quotations/{first}"
    ok(deal.sales("POST", f"{path}/withdraw", json={"reason": "New scope"}), 204)
    assert code(deal.answer(first)) == (409, "wrong_state")
    second = ok(deal.sales("POST", f"{path}/copy"), 201)["id"]
    ok(deal.sales("POST", f"/api/quotations/{second}/send", json={"row_version": 1}), 204)
    assert deal.look(second)["code"].endswith("-Q0002")
    assert deal.look(first)["sha256"] != deal.look(second)["sha256"]
    third = deal.draft()
    ok(deal.sales("DELETE", f"/api/quotations/{third}?row_version=1"), 204)
    assert third not in {q["id"] for q in ok(deal.sales("GET", "/api/quotations"))}


@pytest.mark.parametrize(
    ("change", "expected"),
    [({"milestones": [{"title": "All", "percent": 99}]}, "steps_not_100"),
     ({"lines": [{"text": "x", "quantity": 1_000_000, "unit": "x", "price": 10**11}]},
      "sum_too_large")],
)  # fmt: skip
def test_sums_that_do_not_work_are_refused(deal, change: Any, expected: str) -> None:
    assert code(deal.sales("POST", "/api/quotations", json=offer(**change))) == (422, expected)


def test_offers_that_cannot_be_sent(deal) -> None:
    for change, expected in (
        ({"valid_until": "2026-01-01"}, "already_over"),
        ({"lines": [{"text": "x", "quantity": 1, "unit": "x", "price": 0}]}, "nothing_to_pay"),
    ):
        path = f"/api/quotations/{deal.draft(**change)}/send"
        assert code(deal.sales("POST", path, json={"row_version": 1})) == (422, expected)


def test_the_client_accepts_what_it_read_and_nobody_else_does(client, deal) -> None:
    quote = deal.sent()
    assert code(deal.answer(quote, sha256="0" * 64)) == (409, "stale")
    assert code(deal.answer(quote, accept=False)) == (422, "reason_needed")
    body = {"sha256": deal.look(quote)["sha256"], "accept": True}
    path = f"/api/quotations/{quote}/decide"
    assert code(deal.sales("POST", path, json=body)) == (403, "missing_capability")
    run("UPDATE core.user_sessions SET authenticated_at = now() - interval '1 hour'"
        " WHERE user_id = %s", deal.buyer.user.id)  # fmt: skip
    assert code(deal.answer(quote)) == (403, "reauthentication_required")
    run("UPDATE core.user_sessions SET authenticated_at = now() WHERE user_id = %s",
        deal.buyer.user.id)  # fmt: skip
    ok(deal.answer(quote), 204)
    done = deal.look(quote)
    assert (done["state"], done["decided_by_name"]) == ("accepted", "Buyer")
    assert [d["total"] for d in audit_of(deal.org, "quotation.accepted")] == [TOTAL]


def test_an_offer_ends_after_its_last_day(deal) -> None:
    quote = deal.sent()
    with psycopg.connect(f"{SUPER}/{DB}") as c:  # time passes
        c.execute("SET session_replication_role = replica")
        c.execute("UPDATE core.quotations SET valid_until = '2026-01-01' WHERE id = %s", (quote,))
    seen = deal.look(quote, deal.buyer)
    assert seen["expired"] and not seen["may_decide"]
    assert code(deal.answer(quote)) == (409, "already_over")


def test_finance_compares_the_order_with_the_offer(deal) -> None:
    quote = deal.sent()
    assert code(deal.order(quote)) == (409, "not_accepted")
    ok(deal.answer(quote), 204)
    wrong = ok(deal.order(quote, amount=TOTAL - 1), 201)["id"]
    assert code(deal.order(quote, reference="PO/78")) == (409, "order_exists")
    assert code(deal.check(wrong)) == (409, "order_differs")
    assert code(deal.check(wrong, verified=False)) == (422, "reason_needed")
    ok(deal.check(wrong, verified=False, reason="One paisa short"), 204)
    seen = deal.look(quote, deal.buyer)
    assert seen["may_order"] and seen["orders"][0]["reason"] == "One paisa short"
    right = ok(deal.order(quote), 201)["id"]
    assert code(deal.check(right, deal.sales)) == (403, "missing_capability")
    ok(deal.check(right), 204)
    assert deal.look(quote)["order_state"] == "verified"
    assert code(deal.check(right, row_version=2)) == (409, "wrong_state")
    with pytest.raises(psycopg.errors.CheckViolation, match="never changes"):
        run("UPDATE core.purchase_orders SET reason = 'x' WHERE id = %s", right)
    # The same number of the client cannot pay for a second offer.
    assert code(deal.order(deal.accepted())) == (409, "reference_used")


def test_who_wrote_the_offer_never_checks_its_order(client, deal) -> None:
    both = session(client, make_user("swift", "sales", "finance"), deal.org)
    quote = ok(both("POST", "/api/quotations", json=offer()), 201)["id"]
    # Somebody else sends it, so only the author is the same person.
    ok(deal.sales("POST", f"/api/quotations/{quote}/send", json={"row_version": 1}), 204)
    ok(deal.answer(quote), 204)
    order = ok(deal.order(quote), 201)["id"]
    assert code(deal.check(order, both)) == (403, "second_person")
    with pytest.raises(psycopg.errors.CheckViolation, match="offered it"):
        run("UPDATE core.purchase_orders o SET state = 'verified', checked_at = now(),"
            " checked_by_ref = q.author_ref FROM core.quotations q"
            " WHERE q.id = o.quotation_id AND o.id = %s", order)  # fmt: skip


def test_the_file_of_an_order(client, deal) -> None:
    quote = deal.accepted()
    team = Team.__new__(Team)
    team.org = deal.org
    file = team.upload(deal.buyer, "order", "po.pdf", b"%PDF-1.7 order")
    order = ok(deal.order(quote, upload_id=file), 201)["id"]
    link = ok(deal.finance("GET", f"/api/orders/{order}/file"))["url"]
    assert "po.pdf" in link
    without = deal.sales("POST", "/api/uploads", json={
        "kind": "order", "filename": "x.pdf", "size": 5, "sha256": "0" * 64})  # fmt: skip
    assert without.status_code == 403


def test_prices_stay_inside_their_client(client, deal) -> None:
    quote = deal.accepted()
    order = ok(deal.order(quote), 201)["id"]
    other = Deal(client, make_org())
    assert ok(other.buyer("GET", "/api/quotations")) == []
    for c in (other.buyer, other.sales, other.finance):
        assert c("GET", f"/api/quotations/{quote}").status_code == 404
        assert c("GET", f"/api/orders/{order}/file").status_code == 404
    assert other.check(order).status_code == 404
    # A learner's lead in the same client sees no prices.
    lead = session(client, make_user(deal.org, "learning_lead"))
    assert lead("GET", "/api/quotations").status_code == 403
