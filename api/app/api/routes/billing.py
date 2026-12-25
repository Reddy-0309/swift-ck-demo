"""Invoices and payments inside a client; settings, ageing and the export in Swift's own place."""

from __future__ import annotations

import uuid

from fastapi import APIRouter
from fastapi.responses import Response

from app.api.deps import DB, CurrentUser, HomeDB, needs
from app.core import gst
from app.core.capabilities import Cap
from app.schemas import billing as s
from app.schemas.learn import Made
from app.schemas.lifecycle import FileLink
from app.services.billing import invoices, register, settings

router = APIRouter(prefix="/api", tags=["billing"])

MANAGE = needs(Cap.INVOICE_MANAGE)
READ = needs(Cap.INVOICE_MANAGE, Cap.INVOICE_VIEW)
#: Swift's own papers for every client, from Swift's own organisation.
OFFICE = needs(Cap.INVOICE_MANAGE, home_only=True)


@router.get("/billing/states", dependencies=MANAGE)
def states() -> list[s.StateOut]:
    return [s.StateOut(code=code, name=name) for code, name in gst.STATES.items()]


@router.get(
    "/billing/settings",
    dependencies=needs(Cap.INVOICE_MANAGE, Cap.BILLING_APPROVE, home_only=True),
)
def billing_settings(who: CurrentUser, db: HomeDB) -> s.BillingSettingsOut:
    return settings.shown(db, who)


@router.put("/billing/settings", status_code=204, dependencies=OFFICE)
def write_billing_settings(body: s.SettingsChange, who: CurrentUser, db: HomeDB) -> None:
    settings.write(db, who, body)


@router.post(
    "/billing/settings/approve",
    status_code=204,
    dependencies=needs(Cap.BILLING_APPROVE, home_only=True),
)
def approve_billing_settings(body: s.SettingsApproval, who: CurrentUser, db: HomeDB) -> None:
    settings.approve(db, who, body)


@router.get("/billing/ageing", dependencies=OFFICE)
def ageing(db: HomeDB) -> s.Receivables:
    return register.ageing(db)


@router.post("/billing/register", dependencies=OFFICE, response_class=Response)
def accounting_file(body: s.RegisterAsk, who: CurrentUser, db: HomeDB) -> Response:
    return Response(
        register.export(db, who, body.month),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="invoices-{body.month}.csv"'},
    )


@router.get("/billing/profile", dependencies=MANAGE)
def billing_profile(db: DB) -> s.ProfileOut | None:
    return settings.profile(db)


@router.put("/billing/profile", status_code=204, dependencies=MANAGE)
def set_billing_profile(body: s.ProfileIn, who: CurrentUser, db: DB) -> None:
    settings.set_profile(db, who, body)


@router.get("/invoices", dependencies=READ)
def list_invoices(db: DB) -> list[s.InvoiceListed]:
    return invoices.listing(db)


@router.get("/invoices/open", dependencies=MANAGE)
def list_billable(db: DB) -> s.ToInvoice:
    return invoices.to_invoice(db)


@router.post("/invoices/preview", dependencies=MANAGE)
def preview_invoice(body: s.InvoiceAsk, db: DB) -> s.InvoicePreview:
    return invoices.preview(db, body)


@router.post("/invoices", status_code=201, dependencies=MANAGE)
def issue_invoice(body: s.InvoiceIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=invoices.issue(db, who, body))


@router.get("/invoices/{invoice_id}", dependencies=READ)
def get_invoice(invoice_id: uuid.UUID, who: CurrentUser, db: DB) -> s.InvoiceOut:
    return invoices.shown(db, who, invoice_id)


@router.get("/invoices/{invoice_id}/file", dependencies=READ)
def invoice_file(invoice_id: uuid.UUID, db: DB, credit_note: bool = False) -> FileLink:
    return FileLink(url=invoices.link(db, invoice_id, credit_note=credit_note))


@router.post("/invoices/{invoice_id}/credit", status_code=204, dependencies=MANAGE)
def credit_invoice(invoice_id: uuid.UUID, body: s.CreditIn, who: CurrentUser, db: DB) -> None:
    invoices.credit(db, who, invoice_id, body)


@router.post("/invoices/{invoice_id}/payments", status_code=201, dependencies=MANAGE)
def record_payment(invoice_id: uuid.UUID, body: s.PaymentIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=invoices.pay(db, who, invoice_id, body))


@router.post("/payments/{payment_id}/void", status_code=204, dependencies=MANAGE)
def strike_payment(payment_id: uuid.UUID, body: s.PaymentVoid, who: CurrentUser, db: DB) -> None:
    invoices.strike(db, who, payment_id, body)
