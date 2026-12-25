"""What is covered on which day: the warranty first, then the years that the client ordered."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.core import audit
from app.core.capabilities import Cap
from app.core.config import SWIFT_TENANT
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import CareContract, CareYear, Quotation
from app.repositories import identity, rows
from app.repositories import support as repo
from app.schemas import support as s
from app.services import auth, mail
from app.services.knowledge import people
from app.services.lifecycle import orders, quotations

#: Days before the end of the cover. 0: it has ended.
STEPS = (0, 7, 30, 60)
#: These people deal with prices. A project manager and a learning lead do not.
PRICES = frozenset({Cap.ORDER_PLACE, Cap.QUOTE_MANAGE, Cap.ORDER_VERIFY, Cap.INVOICE_MANAGE})


@dataclass(frozen=True)
class Care:
    contract: CareContract
    years: Sequence[CareYear]

    @property
    def until(self) -> date:
        """The last day of everything that is ordered."""
        return self.years[-1].ends_on if self.years else self.contract.warranty_until

    def on(self, day: date) -> tuple[str | None, CareYear | None]:
        if self.contract.delivered_on <= day <= self.contract.warranty_until:
            return "warranty", None
        year = next((y for y in self.years if y.starts_on <= day <= y.ends_on), None)
        return ("maintenance", year) if year else (None, None)


def all_care(db: TenantSession) -> dict[uuid.UUID, Care]:
    """By contract."""
    found = repo.contracts(db)
    years: dict[uuid.UUID, list[CareYear]] = {c.id: [] for c in found}
    for y in repo.years(db, list(years)):
        years[y.contract_id].append(y)
    return {c.id: Care(c, years[c.id]) for c in found}


def care(db: TenantSession, contract_id: uuid.UUID, *, lock: bool = False) -> Care:
    row = rows.one(db, CareContract, contract_id, lock=lock)
    if row is None:
        raise NotFound("Contract not found")
    return Care(row, repo.years(db, [row.id]))


def years_by_order(db: TenantSession) -> dict[uuid.UUID, Sequence[CareYear]]:
    """For the invoices."""
    return {c.contract.order_id: c.years for c in all_care(db).values()}


def _year_after(day: date) -> date:
    """The last day of a year that starts on ``day``."""
    try:
        return day.replace(year=day.year + 1) - timedelta(days=1)
    except ValueError:  # 29 February
        return day.replace(year=day.year + 1, day=28) - timedelta(days=1)


def _next(found: Care, quote: Quotation, now: date) -> s.NextYear | None:
    amount = quotations.share(quote.total, quote.amc_rate or 0)
    if not amount or (found.years and found.years[-1].starts_on > now):
        return None
    # Nobody pays for days that had no cover.
    start = max(found.until + timedelta(days=1), now)
    return s.NextYear(
        number=len(found.years) + 1, starts_on=start, ends_on=_year_after(start), amount=amount,
        hours=quote.amc_hours,
    )  # fmt: skip


def listing(db: TenantSession, who: Principal) -> list[s.ContractOut]:
    known = {c.contract.order_id: c for c in all_care(db).values()}
    used, now, prices = repo.hours_used(db), quotations.today(db), bool(PRICES & who.caps)
    out = []
    for deal in orders.deals(db):
        quote, found = deal.quotation, known.get(deal.order.id)
        following = _next(found, quote, now) if found else None
        if following and not prices:
            following = following.model_copy(update={"amount": None})
        out.append(
            s.ContractOut.model_validate(
                {
                    "id": found.contract.id if found else None,
                    "order_id": deal.order.id, "quotation": deal.code, "title": quote.title,
                    "reference": deal.order.reference, "warranty_days": quote.warranty_days,
                    "delivered_on": found.contract.delivered_on if found else None,
                    "warranty_until": found.contract.warranty_until if found else None,
                    "cover": found.on(now)[0] if found else None,
                    "covered_until": found.until if found else None,
                    "years": [
                        {
                            "number": y.number, "starts_on": y.starts_on, "ends_on": y.ends_on,
                            "amount": y.amount if prices else None, "hours": y.hours,
                            "hours_used": used.get(y.id, 0),
                        }
                        for y in (found.years if found else ())
                    ],
                    "next_year": following,
                    "offered": quotations.share(quote.total, quote.amc_rate or 0) > 0,
                    "row_version": found.contract.row_version if found else 0,
                }
            )
        )  # fmt: skip
    return out


def _event(db: TenantSession, who: Principal, row: CareContract, what: str, **more: Any) -> None:
    db.flush()
    audit.record(
        db, f"care.{what}", entity_type="care_contract", entity_id=str(row.id),
        actor_ref=who.actor_ref, **more,
    )  # fmt: skip


def _warranty(db: TenantSession, day: date, quote: Quotation) -> date:
    if day > quotations.today(db):
        raise Invalid("The date is in the future", code="date_ahead")
    return day + timedelta(days=quote.warranty_days)


def deliver(db: TenantSession, who: Principal, body: s.DeliveryIn) -> uuid.UUID:
    deal = orders.deal(db, body.order_id, lock=True)
    if any(c.order_id == deal.order.id for c in repo.contracts(db)):
        raise Conflict("The delivery is recorded already", code="delivered_already")
    row = CareContract(
        id=uuid.uuid4(), tenant_id=db.tenant_id, order_id=deal.order.id,
        delivered_on=body.delivered_on, recorded_by_ref=who.actor_ref,
        warranty_until=_warranty(db, body.delivered_on, deal.quotation),
    )  # fmt: skip
    db.add(row)
    _event(db, who, row, "delivered", day=str(row.delivered_on), until=str(row.warranty_until))
    return row.id


def correct(
    db: TenantSession, who: Principal, contract_id: uuid.UUID, body: s.DeliveryChange
) -> None:
    found = care(db, contract_id, lock=True)
    row = found.contract
    if row.row_version != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if found.years:
        raise Conflict("The client has ordered maintenance after this date", code="year_ordered")
    quote = orders.deal(db, row.order_id, lock=False).quotation
    row.warranty_until = _warranty(db, body.delivered_on, quote)
    row.delivered_on, row.reminded_days = body.delivered_on, None
    _event(db, who, row, "corrected", day=str(row.delivered_on), until=str(row.warranty_until))


def order_year(
    db: TenantSession, who: Principal, contract_id: uuid.UUID, body: s.YearIn
) -> uuid.UUID:
    if who.is_swift:
        raise Forbidden("Only the client can order this", code="client_decides")
    found = care(db, contract_id, lock=True)
    deal = orders.deal(db, found.contract.order_id, lock=False)
    offer = _next(found, deal.quotation, quotations.today(db))
    if offer is None:
        raise Conflict("There is no further year to order now", code="no_year")
    if (offer.number, offer.starts_on, offer.amount) != (body.number, body.starts_on, body.amount):
        raise Conflict("The details changed since you looked. Look again.", code="stale")
    auth.require_recent(who)
    row = CareYear(
        id=uuid.uuid4(), tenant_id=db.tenant_id, contract_id=found.contract.id,
        ordered_by_ref=who.actor_ref, ordered_at=utcnow(), **offer.model_dump(),
    )  # fmt: skip
    db.add(row)
    found.contract.reminded_days = None
    _event(db, who, found.contract, "year_ordered", year=row.number, amount=row.amount)
    _tell(
        db, "care_ordered", people.holders(db, Cap.INVOICE_MANAGE, Cap.TICKET_MANAGE),
        work=deal.quotation.title, start=row.starts_on, end=row.ends_on,
    )  # fmt: skip
    return row.id


# ---------------------------------------------------------------------------- reminders


def _tell(db: TenantSession, template: str, to: list[tuple[str, str]], **values: object) -> None:
    org = identity.organisation(db)
    assert org is not None
    for name, email in to:
        mail.queue(
            db, to=email, template=template, org=org, path="/support", name=name, client=org.name,
            **values,
        )  # fmt: skip


def remind(db: TenantSession, now: datetime | None = None) -> int:
    """Worker, hourly: one message as the cover comes to 60, 30 and 7 days, and when it ended."""
    now = now or utcnow()
    org = identity.organisation(db)
    if org is None or not org.active or org.id == SWIFT_TENANT:
        return 0
    local = now.astimezone(ZoneInfo(org.timezone))
    if not 8 <= local.hour < 20:
        return 0
    due = []
    for found in all_care(db).values():
        left = (found.until - local.date()).days
        reached = 0 if left < 0 else next((d for d in STEPS if d and left <= d), None)
        last = found.contract.reminded_days
        if reached is not None and (last is None or reached < last):
            due.append((found, reached))
    if not due:
        return 0
    titles = {d.order.id: d.quotation.title for d in orders.deals(db)}
    to = people.holders(db, Cap.ORDER_PLACE, Cap.QUOTE_MANAGE, Cap.TICKET_MANAGE)
    for found, reached in due:
        repo.reminded(db, found.contract.id, reached)
        _tell(
            db, "care_ending" if reached else "care_ended", to,
            work=titles[found.contract.order_id], when=found.until, days=reached,
        )  # fmt: skip
    return len(due)
