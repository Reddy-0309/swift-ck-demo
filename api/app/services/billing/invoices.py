"""Invoices for the payment steps and maintenance years of a checked order, and their payments."""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.adapters.storage import private_storage
from app.core import audit, gst
from app.core.capabilities import ADMIN_ROLE, Cap
from app.core.config import SWIFT_TENANT
from app.core.db import TenantSession, tenant_scope
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.jobs.queue import enqueue
from app.models import Invoice, Payment
from app.repositories import billing as repo
from app.repositories import identity, ops, rows
from app.schemas import billing as s
from app.services import auth, mail, orgs
from app.services.billing import settings
from app.services.lifecycle import orders, quotations


def _event(db: TenantSession, who: Principal, row: Invoice, what: str, **more: Any) -> None:
    db.flush()
    audit.record(
        db, f"invoice.{what}", entity_type="invoice", entity_id=str(row.id),
        actor_ref=who.actor_ref, code=row.code, **more,
    )  # fmt: skip


def _take(db: TenantSession, series: str, width: int, limit: int, prefix: str) -> tuple[str, date]:
    """The next number of Swift's own series, and the day.

    The counter stays locked until the transaction ends. So numbers have no gaps, and the dates run
    in the same order as the numbers, whichever client the paper is for.
    """
    with tenant_scope(db, SWIFT_TENANT):
        zone = ZoneInfo(orgs.current(db).timezone)
        year = gst.year_of(utcnow().astimezone(zone).date())
        number = ops.next_number(db, f"{series}-{year}")
        day = utcnow().astimezone(zone).date()
    if gst.year_of(day) != year or number > limit:
        raise Conflict("Try again", code="number_unavailable")
    return f"{prefix}/{year}/{number:0{width}d}", day


def seller_today(db: TenantSession) -> date:
    with tenant_scope(db, SWIFT_TENANT):
        return quotations.today(db)


# ---------------------------------------------------------------------------- what can be invoiced


def _later(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)


def _open(deal: orders.Deal, made: Sequence[Invoice]) -> list[s.Billable]:
    quote, live = deal.quotation, [i for i in made if i.credit_code is None]
    billed = {i.step for i in live if i.kind == "milestone"}
    out = [
        s.Billable(
            order_id=deal.order.id, kind="milestone", step=n, title=step["title"],
            amount=step["amount"], period_start=None,
        )
        for n, step in enumerate(quote.milestones, 1)
        if n not in billed and step["amount"] > 0
    ]  # fmt: skip
    amount = quotations.share(quote.total, quote.amc_rate or 0)
    if amount:
        years = {i.step: i for i in live if i.kind == "amc"}
        year = next(n for n in range(1, len(years) + 2) if n not in years)
        near = next(iter(years.values()), None)
        start = _later(near.period_start, year - near.step) if near and near.period_start else None
        out.append(
            s.Billable(
                order_id=deal.order.id, kind="amc", step=year, title="", amount=amount,
                period_start=start,
            )
        )  # fmt: skip
    return out


def _missing(db: TenantSession) -> list[str]:
    out = [] if settings.current(db) else ["settings_missing"]
    return out if repo.profile(db) else [*out, "profile_missing"]


def to_invoice(db: TenantSession) -> s.ToInvoice:
    made: dict[uuid.UUID, list[Invoice]] = {}
    for i in repo.invoices(db):
        made.setdefault(i.order_id, []).append(i)
    found = [
        s.BillableOrder(
            quotation=d.code, title=d.quotation.title, reference=d.order.reference,
            open=_open(d, made.get(d.order.id, [])),
        )
        for d in orders.deals(db)
    ]  # fmt: skip
    return s.ToInvoice(missing=_missing(db), orders=[o for o in found if o.open])


# ---------------------------------------------------------------------------- issuing


def _paper(db: TenantSession, body: s.InvoiceAsk, *, lock: bool) -> tuple[s.InvoicePreview, Any]:
    deal = orders.deal(db, body.order_id, lock=lock)
    seller, buyer = settings.current(db), repo.profile(db)
    if seller is None or buyer is None:
        raise Conflict("Some details are missing", code=_missing(db)[0])
    choice = next(
        (
            b
            for b in _open(deal, repo.invoices(db, order_id=deal.order.id))
            if (b.kind, b.step) == (body.kind, body.step)
        ),
        None,
    )
    if choice is None:
        raise Conflict(
            "There is an invoice for this already, or another year comes first",
            code="already_invoiced",
        )
    start = end = None
    title = deal.quotation.title
    if choice.kind == "amc":
        start = choice.period_start or body.period_start
        if start is None:
            raise Invalid("Say when the first year starts", code="start_needed")
        end = _later(start, 1) - timedelta(days=1)
        text, sac, rate = f"Maintenance for one year: {title}", seller.amc_sac, seller.amc_rate
    else:
        text, sac, rate = f"{title}: {choice.title}", seller.work_sac, seller.work_rate
    seller_state = seller.gstin[:2]
    tax = gst.tax(choice.amount, rate, seller_state, buyer.state)
    paper = s.Paper(
        description=text, quotation=deal.code, order_reference=deal.order.reference,
        seller=s.Seller.model_validate({**seller.model_dump(), "state": seller_state}),
        buyer=s.Buyer.model_validate(buyer), seller_state=gst.STATES[seller_state],
        place_of_supply=gst.STATES[buyer.state], state_tax=gst.state_tax(seller_state),
        sac=sac, rate=rate, taxable=choice.amount, cgst=tax.cgst, sgst=tax.sgst, igst=tax.igst,
        total=choice.amount + tax.cgst + tax.sgst + tax.igst, period_start=start, period_end=end,
    )  # fmt: skip
    print_ = sha256_hex(json.dumps(paper.model_dump(mode="json"), sort_keys=True))
    days = deal.quotation.payment_days
    return s.InvoicePreview(**paper.model_dump(), payment_days=days, fingerprint=print_), seller


def preview(db: TenantSession, body: s.InvoiceAsk) -> s.InvoicePreview:
    return _paper(db, body, lock=False)[0]


def issue(db: TenantSession, who: Principal, body: s.InvoiceIn) -> uuid.UUID:
    paper, seller = _paper(db, body, lock=True)
    if paper.fingerprint != body.fingerprint:
        raise Conflict("The details changed since you looked. Look again.", code="stale")
    code, day = _take(db, "invoice", 5, 99_999, seller.prefix)
    same = (
        "description", "quotation", "order_reference", "sac", "rate", "taxable", "cgst", "sgst",
        "igst", "total", "period_start", "period_end",
    )  # fmt: skip
    row = Invoice(
        id=uuid.uuid4(), tenant_id=db.tenant_id, code=code, order_id=body.order_id, kind=body.kind,
        step=body.step, issued_on=day, due_on=day + timedelta(days=paper.payment_days),
        issued_by_ref=who.actor_ref, seller=paper.seller.model_dump(mode="json"),
        buyer=paper.buyer.model_dump(mode="json"), **{k: getattr(paper, k) for k in same},
    )  # fmt: skip
    db.add(row)
    _event(db, who, row, "issued", total=row.total)
    enqueue(db, "invoice.print", invoice_id=str(row.id))
    _tell(db, "invoice_issued", row, row.code)
    return row.id


def _tell(db: TenantSession, template: str, row: Invoice, code: str) -> None:
    org = orgs.current(db)
    for person in identity.with_role(db, ADMIN_ROLE["client"]):
        if person.email:
            mail.queue(
                db, to=person.email, template=template, org=org, path=f"/invoices/{row.id}",
                name=person.display_name, code=code, invoice=row.code,
            )  # fmt: skip


def credit(db: TenantSession, who: Principal, invoice_id: uuid.UUID, body: s.CreditIn) -> None:
    row = _get(db, invoice_id, body.row_version)
    if row.credit_code:
        raise Conflict("This invoice has a credit note already", code="credited")
    if any(p.void_at is None for p in repo.payments(db, [row.id])):
        raise Conflict("Strike out its payments first", code="has_payments")
    auth.require_recent(who)
    prefix = row.code.split("/")[0]
    row.credit_code, row.credited_on = _take(db, "credit", 4, 9_999, f"{prefix}-C")
    row.credited_by_ref, row.credit_reason = who.actor_ref, body.reason
    _event(db, who, row, "credited", credit=row.credit_code, total=row.total)
    enqueue(db, "invoice.print_credit", invoice_id=str(row.id))
    _tell(db, "invoice_credited", row, row.credit_code)


# ---------------------------------------------------------------------------- payments


def pay(db: TenantSession, who: Principal, invoice_id: uuid.UUID, body: s.PaymentIn) -> uuid.UUID:
    row = _get(db, invoice_id)
    if row.credit_code:
        raise Conflict("This invoice has a credit note", code="credited")
    if body.amount + body.tds == 0:
        raise Invalid("Enter an amount", code="nothing_received")
    if body.received_on > seller_today(db):
        raise Invalid("The date is in the future", code="date_ahead")
    before = [p for p in repo.payments(db, [row.id]) if p.void_at is None]
    if body.tds + sum(p.tds for p in before) > row.taxable:
        raise Invalid("TDS cannot be more than the amount before GST", code="tds_too_high")
    if body.amount + body.tds > _outstanding(row, before):
        raise Conflict("This is more than what is still to come", code="too_much")
    made = Payment(
        id=uuid.uuid4(), tenant_id=db.tenant_id, invoice_id=row.id, recorded_by_ref=who.actor_ref,
        **body.model_dump(),
    )  # fmt: skip
    db.add(made)
    _event(db, who, row, "paid", amount=made.amount, tds=made.tds)
    return made.id


def strike(db: TenantSession, who: Principal, payment_id: uuid.UUID, body: s.PaymentVoid) -> None:
    found = rows.one(db, Payment, payment_id)
    if found is None:
        raise NotFound("Payment not found")
    invoice = _get(db, found.invoice_id)
    row = rows.one(db, Payment, payment_id, lock=True)
    if row is None or row.row_version != body.row_version or row.void_at:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    row.void_at, row.void_by_ref, row.void_reason = utcnow(), who.actor_ref, body.reason
    _event(db, who, invoice, "payment_struck", amount=row.amount, tds=row.tds)


# ---------------------------------------------------------------------------- reading


def _get(db: TenantSession, invoice_id: uuid.UUID, version: int | None = None) -> Invoice:
    """Locked. Every change of the invoice and its payments goes through here."""
    row = rows.one(db, Invoice, invoice_id, lock=True)
    if row is None:
        raise NotFound("Invoice not found")
    if version is not None and row.row_version != version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    return row


def _outstanding(row: Invoice, payments: Sequence[Payment]) -> int:
    if row.credit_code:
        return 0
    return row.total - sum(p.amount + p.tds for p in payments if p.void_at is None)


def open_sums(db: TenantSession) -> list[tuple[Invoice, int]]:
    """Every invoice with what is still to come."""
    found = repo.invoices(db)
    paid: dict[uuid.UUID, list[Payment]] = {i.id: [] for i in found}
    for p in repo.payments(db, list(paid)):
        paid[p.invoice_id].append(p)
    return [(i, _outstanding(i, paid[i.id])) for i in found]


def _listed(row: Invoice, left: int, now: date) -> dict[str, Any]:
    late = max(0, (now - row.due_on).days) if left else 0
    status = "credited" if row.credit_code else "paid" if not left else "open"
    return {
        **{c: getattr(row, c) for c in s.InvoiceListed.model_fields if hasattr(row, c)},
        "outstanding": left, "days_late": late, "status": "overdue" if late else status,
    }  # fmt: skip


def listing(db: TenantSession) -> list[s.InvoiceListed]:
    now = seller_today(db)
    return [s.InvoiceListed.model_validate(_listed(i, left, now)) for i, left in open_sums(db)]


def shown(db: TenantSession, who: Principal, invoice_id: uuid.UUID) -> s.InvoiceOut:
    row = rows.one(db, Invoice, invoice_id)
    if row is None:
        raise NotFound("Invoice not found")
    manage = Cap.INVOICE_MANAGE in who.caps
    paid = repo.payments(db, [row.id])
    return s.InvoiceOut.model_validate(
        {
            **{c: getattr(row, c) for c in s.InvoiceOut.model_fields if hasattr(row, c)},
            **_listed(row, _outstanding(row, paid), seller_today(db)),
            "seller_state": gst.STATES[row.seller["state"]],
            "place_of_supply": gst.STATES[row.buyer["state"]],
            "state_tax": gst.state_tax(row.seller["state"]),
            "has_file": row.file_key is not None,
            "has_credit_file": row.credit_key is not None,
            # A line that was struck out is Swift's own correction.
            "payments": [p for p in paid if manage or p.void_at is None],
            "may_change": manage and row.credit_code is None,
        }
    )


def link(db: TenantSession, invoice_id: uuid.UUID, *, credit_note: bool) -> str:
    row = rows.one(db, Invoice, invoice_id)
    if row is None:
        raise NotFound("Invoice not found")
    key = row.credit_key if credit_note else row.file_key
    if key is None:
        raise NotFound("This file is not ready")
    code = (row.credit_code if credit_note else row.code) or ""
    return private_storage().presign_download(key, f"{code.replace('/', '-')}.pdf")
