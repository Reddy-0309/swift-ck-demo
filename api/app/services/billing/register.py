"""Across all clients: what is still to come, and the file for the accounting software.

A tax return has to be complete. So finance sees Swift's own papers for every client here, also for
those that the person may not open.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from typing import Any

from app.core import audit, cells, gst
from app.core.db import TenantSession, tenant_scope
from app.core.principal import Principal
from app.models import Invoice
from app.repositories import billing as repo
from app.repositories import identity
from app.schemas import billing as s
from app.services import usage
from app.services.billing import invoices

BANDS = ((0, "not_due"), (30, "to_30"), (60, "to_60"), (90, "to_90"))


NOTHING = dict.fromkeys(s.Ageing.model_fields, 0)


def band(days_late: int) -> str:
    return next((name for most, name in BANDS if days_late <= most), "over_90")


def _clients(db: TenantSession) -> Iterator[Any]:
    for org in identity.org_directory(db, None):
        if org.kind == "client":
            with tenant_scope(db, org.id):
                yield org


def ageing(db: TenantSession) -> s.Receivables:
    now, total = invoices.seller_today(db), s.Ageing(**NOTHING)
    found = []
    for org in _clients(db):
        line = s.ClientAgeing(client=org.id, name=org.name, **NOTHING)
        for row, left in invoices.open_sums(db):
            name = band((now - row.due_on).days)
            for into in (line, total):
                setattr(into, name, getattr(into, name) + left)
                into.total += left
        if line.total:
            found.append(line)
    return s.Receivables(on=now, clients=found, sum=total)


HEAD = (
    "type", "number", "date", "for_invoice", "client", "client_name", "client_gstin",
    "place_of_supply", "sac", "rate_percent", "taxable", "cgst", "sgst_utgst", "igst", "total",
    "received", "tds", "reference",
)  # fmt: skip


def _rupees(paise: int) -> float:
    return paise / 100


def _document(client: str, row: Invoice, *, credit: bool) -> tuple[Any, ...]:
    sign = -1 if credit else 1
    sums = (row.taxable, row.cgst, row.sgst, row.igst, row.total)
    day = row.credited_on if credit else row.issued_on
    state = row.buyer["state"]
    return (
        "credit note" if credit else "invoice", row.credit_code if credit else row.code,
        str(day), row.code if credit else "", client, row.buyer["legal_name"],
        row.buyer["gstin"] or "", f"{state} {gst.STATES[state]}", row.sac, row.rate / 100,
        *(_rupees(sign * x) for x in sums), None, None, "",
    )  # fmt: skip


def export(db: TenantSession, who: Principal, month: str) -> str:
    """A CSV with every invoice, credit note and payment of a month. Credit notes are negative."""
    first, after = usage.bounds(date.fromisoformat(f"{month}-01"))
    papers: list[tuple[Any, ...]] = []
    paid: list[tuple[Any, ...]] = []
    for org in _clients(db):
        for row in repo.dated(db, first, after):
            if first <= row.issued_on < after:
                papers.append(_document(org.id, row, credit=False))
            if row.credited_on and first <= row.credited_on < after:
                papers.append(_document(org.id, row, credit=True))
        paid += [
            ("payment", "", str(p.received_on), i.code, org.id, i.buyer["legal_name"],
             i.buyer["gstin"] or "", "", "", None, None, None, None, None, None,
             _rupees(p.amount), _rupees(p.tds), p.reference)
            for p, i in repo.received(db, first, after)
        ]  # fmt: skip
    papers.sort(key=lambda r: (r[0] != "invoice", r[1]))
    audit.record(
        db, "invoice.exported", entity_type="organisation", entity_id=db.tenant_id,
        actor_ref=who.actor_ref, month=month, rows=len(papers) + len(paid),
    )  # fmt: skip
    return cells.write([HEAD, *papers, *paid])
