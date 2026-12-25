"""Quotations: a draft, then one fixed offer that the client accepts or declines."""

from __future__ import annotations

import json
import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from app.core import audit
from app.core.capabilities import ADMIN_ROLE, Cap
from app.core.config import SWIFT_TENANT
from app.core.db import TenantSession, tenant_scope
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.models import PurchaseOrder, Quotation
from app.repositories import identity, ops, rows
from app.repositories import lifecycle as repo
from app.schemas import lifecycle as s
from app.services import auth, mail, orgs


def code(tenant_id: str, number: int) -> str:
    return f"{tenant_id.upper()}-Q{number:04d}"


def today(db: TenantSession) -> date:
    return utcnow().astimezone(ZoneInfo(orgs.current(db).timezone)).date()


# ---------------------------------------------------------------------------- sums


def _paise(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def share(total: int, hundredths: int) -> int:
    """A part of a sum. ``hundredths`` of a percent: 1800 is 18%."""
    return _paise(Decimal(total) * hundredths / 10_000)


def _sums(body: s.QuotationIn) -> dict[str, Any]:
    """The steps add up to the total to the last paisa: the final one takes what rounding left."""
    lines: list[dict[str, Any]] = [
        {
            "text": x.text, "quantity": f"{x.quantity:f}", "unit": x.unit, "price": x.price,
            "amount": _paise(x.quantity * x.price),
        }
        for x in body.lines
    ]  # fmt: skip
    total = sum(x["amount"] for x in lines)
    if total > s.MOST:
        raise Invalid("This sum is too large", code="sum_too_large")
    if sum(x.percent for x in body.milestones) != 100:
        raise Invalid("The payments must add up to 100 percent", code="steps_not_100")
    if body.amc_hours and not body.amc_rate:
        raise Invalid("Hours belong to a yearly price", code="hours_without_amc")
    amounts = [total * x.percent // 100 for x in body.milestones]
    amounts[-1] += total - sum(amounts)
    steps = [
        {"title": x.title, "percent": x.percent, "amount": a}
        for x, a in zip(body.milestones, amounts, strict=True)
    ]
    return {"lines": lines, "milestones": steps, "total": total}


def _fingerprint(row: Quotation, name: str) -> str:
    fixed = {
        "code": name, "title": row.title, "scope": row.scope, "lines": row.lines,
        "milestones": row.milestones, "total": row.total, "payment_days": row.payment_days,
        "valid_until": row.valid_until.isoformat(), "warranty_days": row.warranty_days,
        "amc_rate": row.amc_rate, "amc_hours": row.amc_hours,
    }  # fmt: skip
    return sha256_hex(json.dumps(fixed, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


# ---------------------------------------------------------------------------- reading


def _event(db: TenantSession, who: Principal, row: Quotation, what: str, **details: Any) -> None:
    db.flush()
    audit.record(
        db, f"quotation.{what}", entity_type="quotation", entity_id=str(row.id),
        actor_ref=who.actor_ref, **details,
    )  # fmt: skip


def _expired(row: Quotation, now: date) -> bool:
    return row.state == "sent" and row.valid_until < now


def _listed(db: TenantSession, row: Quotation, placed: list[PurchaseOrder], now: date) -> Any:
    return {
        "id": row.id, "title": row.title, "total": row.total, "state": row.state,
        "code": code(db.tenant_id, row.number) if row.number else None,
        "valid_until": row.valid_until, "expired": _expired(row, now),
        "order_state": placed[0].state if placed else None,
    }  # fmt: skip


def listing(db: TenantSession, who: Principal) -> list[s.QuotationListed]:
    found = repo.quotations(db, drafts=Cap.QUOTE_MANAGE in who.caps)
    placed: dict[uuid.UUID, list[PurchaseOrder]] = {q.id: [] for q in found}
    for o in repo.orders(db, list(placed)):
        placed[o.quotation_id].append(o)
    now = today(db)
    return [s.QuotationListed.model_validate(_listed(db, q, placed[q.id], now)) for q in found]


def get(
    db: TenantSession, who: Principal, quotation_id: uuid.UUID, *, lock: bool = False
) -> Quotation:
    row = rows.one(db, Quotation, quotation_id, lock=lock)
    # A draft is Swift's own paper. For everybody else it does not exist yet.
    if row is None or (row.state == "draft" and Cap.QUOTE_MANAGE not in who.caps):
        raise NotFound("Quotation not found")
    return row


def may_check(who: Principal, quotation: Quotation, order: PurchaseOrder) -> bool:
    return (
        order.state == "placed"
        and Cap.ORDER_VERIFY in who.caps
        and who.actor_ref not in (quotation.author_ref, quotation.sent_by_ref, order.placed_by_ref)
    )


def shown(db: TenantSession, who: Principal, quotation_id: uuid.UUID) -> s.QuotationOut:
    row = get(db, who, quotation_id)
    placed, now = list(repo.orders(db, [row.id])), today(db)
    names = identity.names_by_ref(db, {o.placed_by_ref for o in placed})
    waiting = row.state == "sent" and not _expired(row, now)
    return s.QuotationOut.model_validate(
        {
            **{c: getattr(row, c) for c in s.QuotationOut.model_fields if hasattr(row, c)},
            **_listed(db, row, placed, now),
            "amc_amount": None if row.amc_rate is None else share(row.total, row.amc_rate),
            "orders": [
                {
                    **{c: getattr(o, c) for c in s.OrderOut.model_fields if hasattr(o, c)},
                    "has_file": o.upload_id is not None,
                    "placed_by": names.get(o.placed_by_ref),
                    "may_check": may_check(who, row, o),
                }
                for o in placed
            ],
            "may_decide": waiting and Cap.QUOTE_ACCEPT in who.caps,
            "may_order": row.state == "accepted"
            and Cap.ORDER_PLACE in who.caps
            and all(o.state == "returned" for o in placed),
        }
    )


# ---------------------------------------------------------------------------- Swift's side


def _draft(db: TenantSession, who: Principal, quotation_id: uuid.UUID, version: int) -> Quotation:
    row = get(db, who, quotation_id, lock=True)
    if row.state != "draft":
        raise Conflict("A sent quotation never changes. Make a copy.", code="immutable")
    if row.row_version != version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    return row


def write(db: TenantSession, who: Principal, body: s.QuotationIn) -> uuid.UUID:
    if db.tenant_id == SWIFT_TENANT:
        raise Conflict("Open the client first", code="client_only")
    row = Quotation(
        id=uuid.uuid4(), tenant_id=db.tenant_id, author_ref=who.actor_ref, state="draft",
        **{**body.model_dump(), **_sums(body)},
    )  # fmt: skip
    db.add(row)
    _event(db, who, row, "written", total=row.total)
    return row.id


def rewrite(
    db: TenantSession, who: Principal, quotation_id: uuid.UUID, body: s.QuotationChange
) -> None:
    row = _draft(db, who, quotation_id, body.row_version)
    for key, value in {**body.model_dump(exclude={"row_version"}), **_sums(body)}.items():
        setattr(row, key, value)
    row.author_ref = who.actor_ref
    _event(db, who, row, "written", total=row.total)


def drop(db: TenantSession, who: Principal, quotation_id: uuid.UUID, row_version: int) -> None:
    row = _draft(db, who, quotation_id, row_version)
    _event(db, who, row, "dropped")
    db.delete(row)


def copy(db: TenantSession, who: Principal, quotation_id: uuid.UUID) -> uuid.UUID:
    """How an offer changes after it was sent: a new draft, and later a new number."""
    old = get(db, who, quotation_id)
    keep = (
        "title", "scope", "lines", "milestones", "total", "payment_days", "valid_until",
        "warranty_days", "amc_rate", "amc_hours",
    )  # fmt: skip
    row = Quotation(
        id=uuid.uuid4(), tenant_id=db.tenant_id, author_ref=who.actor_ref, state="draft",
        **{k: getattr(old, k) for k in keep},
    )  # fmt: skip
    db.add(row)
    _event(db, who, row, "written", total=row.total)
    return row.id


def _tell(db: TenantSession, template: str, role: str, row: Quotation, name: str) -> None:
    org = orgs.current(db)
    for person in identity.with_role(db, role):
        if person.email:
            mail.queue(
                db, to=person.email, template=template, org=org, path="/quotations",
                name=person.display_name, code=name,
            )  # fmt: skip


def send(db: TenantSession, who: Principal, quotation_id: uuid.UUID, body: s.QuotationSend) -> None:
    row = _draft(db, who, quotation_id, body.row_version)
    if row.valid_until < today(db):
        raise Invalid("The last day of the offer has passed", code="already_over")
    if row.total == 0:
        raise Invalid("The total is zero", code="nothing_to_pay")
    row.number = ops.next_number(db, "quotation")
    name = code(db.tenant_id, row.number)
    row.state, row.sent_by_ref, row.sent_at = "sent", who.actor_ref, utcnow()
    row.sha256 = _fingerprint(row, name)
    _event(db, who, row, "sent", number=row.number, total=row.total, sha256=row.sha256)
    _tell(db, "quotation_sent", ADMIN_ROLE["client"], row, name)


def _close(row: Quotation, who: Principal, state: str, reason: str) -> None:
    row.state, row.reason = state, reason
    row.decided_by_ref, row.decided_at = who.actor_ref, utcnow()


def withdraw(
    db: TenantSession, who: Principal, quotation_id: uuid.UUID, body: s.QuotationWithdraw
) -> None:
    row = get(db, who, quotation_id, lock=True)
    if row.state != "sent":
        raise Conflict("Only an offer without an answer can be withdrawn", code="wrong_state")
    _close(row, who, "withdrawn", body.reason)
    _event(db, who, row, "withdrawn", number=row.number)


# ---------------------------------------------------------------------------- the client's side


def decide(
    db: TenantSession, who: Principal, quotation_id: uuid.UUID, body: s.QuotationDecision
) -> None:
    if who.is_swift:
        raise Forbidden("Only the client can answer this", code="client_decides")
    row = get(db, who, quotation_id, lock=True)
    if row.state != "sent":
        raise Conflict("This quotation is no longer waiting", code="wrong_state")
    if body.sha256 != row.sha256:
        raise Conflict("This is not the offer you read. Reload it.", code="stale")
    if body.accept:
        if _expired(row, today(db)):
            raise Conflict("The last day of the offer has passed", code="already_over")
        auth.require_recent(who)
    elif not body.reason:
        raise Invalid("Say why", code="reason_needed")
    _close(row, who, "accepted" if body.accept else "declined", body.reason)
    row.decided_by_name = who.display_name
    _event(db, who, row, row.state, number=row.number, total=row.total, sha256=row.sha256)
    assert row.number
    name = code(db.tenant_id, row.number)
    template = "quotation_accepted" if body.accept else "quotation_declined"
    org = orgs.current(db)
    with tenant_scope(db, SWIFT_TENANT):
        seller = identity.active_by_ref(db, str(row.sent_by_ref))
    if seller and seller.email:
        mail.queue(
            db, to=seller.email, template=template, org=org, path="/quotations",
            name=seller.display_name, code=name, client=org.name,
        )  # fmt: skip
