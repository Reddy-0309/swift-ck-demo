"""The invoice and the credit note as a tagged PDF (PDF/UA-1). The worker makes them once.

Text reaches Typst as JSON data and is never read as markup, so it cannot run anything.
"""

from __future__ import annotations

import json
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from app.adapters.storage import private_storage
from app.core import gst
from app.core.db import TenantSession
from app.models import Invoice
from app.repositories import rows

HERE = Path(__file__).parent
FONTS = HERE.parent / "impact" / "fonts"


def rupees(paise: int) -> str:
    """12,34,567.80: the last three digits, then pairs."""
    whole, rest = divmod(paise, 100)
    head, tail = f"{whole}"[:-3], f"{whole}"[-3:]
    pairs: list[str] = []
    while head:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return f"{','.join([*pairs, tail])}.{rest:02d}"


def _day(day: date | None) -> str:
    return f"{day.day} {day:%B %Y}" if day else ""


def data(row: Invoice, *, credit: bool) -> dict[str, Any]:
    half = f"{row.rate / 200:g}%"
    taxes = [("IGST", f"{row.rate / 100:g}%", row.igst)]
    if row.seller["state"] == row.buyer["state"]:
        state_tax = gst.state_tax(row.seller["state"])
        taxes = [("CGST", half, row.cgst), (state_tax, half, row.sgst)]
    period = f"{_day(row.period_start)} to {_day(row.period_end)}" if row.period_start else ""
    return {
        "title": "Credit note" if credit else "Tax invoice",
        "code": row.credit_code if credit else row.code,
        "date": _day(row.credited_on if credit else row.issued_on),
        "due": "" if credit else _day(row.due_on),
        "for_invoice": f"{row.code} of {_day(row.issued_on)}" if credit else "",
        "reason": row.credit_reason if credit else "",
        "seller": {**row.seller, "state": f"{gst.STATES[row.seller['state']]} "
                                          f"({row.seller['state']})"},
        "buyer": {**row.buyer, "state": f"{gst.STATES[row.buyer['state']]} "
                                        f"({row.buyer['state']})"},
        "order": row.order_reference, "quotation": row.quotation,
        "description": row.description, "period": period, "sac": row.sac,
        "taxable": rupees(row.taxable), "total": rupees(row.total),
        "taxes": [(name, share, rupees(x)) for name, share, x in taxes],
    }  # fmt: skip


def render(found: dict[str, Any]) -> bytes:
    # Loaded here: only the worker needs it.
    import typst

    made: bytes | list[bytes] = typst.compile(
        str(HERE / "invoice.typ"), root=str(HERE), font_paths=[str(FONTS)],
        ignore_system_fonts=True, format="pdf", sys_inputs={"data": json.dumps(found)},
        pdf_standards=["ua-1"],
    )  # fmt: skip
    return made if isinstance(made, bytes) else made[0]


def begin(db: TenantSession, invoice_id: uuid.UUID, *, credit: bool) -> dict[str, Any] | None:
    row = rows.one(db, Invoice, invoice_id)
    if row is None or (row.credit_key if credit else row.file_key):
        return None
    if credit and row.credit_code is None:
        return None
    return data(row, credit=credit)


def finish(db: TenantSession, invoice_id: uuid.UUID, pdf: bytes, *, credit: bool) -> None:
    row = rows.one(db, Invoice, invoice_id, lock=True)
    if row is None or (row.credit_key if credit else row.file_key):
        return
    key = f"{db.tenant_id}/invoices/{row.id}{'-credit' if credit else ''}.pdf"
    private_storage().put(key, pdf, "application/pdf")
    if credit:
        row.credit_key = key
    else:
        row.file_key = key
