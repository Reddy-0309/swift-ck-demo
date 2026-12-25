from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date

from sqlalchemy import or_, select

from app.core.db import TenantSession
from app.models import BillingProfile, BillingSettings, Invoice, Payment


def settings(db: TenantSession, *, approved: bool, lock: bool = False) -> BillingSettings | None:
    """The newest approved version, or the one that waits."""
    q = select(BillingSettings).where(BillingSettings.tenant_id == db.tenant_id)
    known = BillingSettings.approved_at
    q = q.where(known.is_not(None) if approved else known.is_(None))
    q = q.order_by(BillingSettings.number.desc()).limit(1)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).first()


def profile(db: TenantSession) -> BillingProfile | None:
    q = select(BillingProfile).where(BillingProfile.tenant_id == db.tenant_id)
    return db.scalars(q).one_or_none()


def invoices(db: TenantSession, *, order_id: uuid.UUID | None = None) -> Sequence[Invoice]:
    q = select(Invoice).where(Invoice.tenant_id == db.tenant_id)
    if order_id:
        q = q.where(Invoice.order_id == order_id)
    return db.scalars(q.order_by(Invoice.issued_on.desc(), Invoice.code.desc())).all()


def dated(db: TenantSession, first: date, after: date) -> Sequence[Invoice]:
    """Issued or credited in this time."""
    return db.scalars(
        select(Invoice)
        .where(
            Invoice.tenant_id == db.tenant_id,
            or_(
                (Invoice.issued_on >= first) & (Invoice.issued_on < after),
                (Invoice.credited_on >= first) & (Invoice.credited_on < after),
            ),
        )
        .order_by(Invoice.code)
    ).all()


def payments(db: TenantSession, invoice_ids: Sequence[uuid.UUID]) -> Sequence[Payment]:
    return db.scalars(
        select(Payment)
        .where(Payment.tenant_id == db.tenant_id, Payment.invoice_id.in_(invoice_ids))
        .order_by(Payment.received_on, Payment.created_at)
    ).all()


def received(db: TenantSession, first: date, after: date) -> Sequence[tuple[Payment, Invoice]]:
    found = db.execute(
        select(Payment, Invoice)
        .join(
            Invoice,
            (Invoice.tenant_id == Payment.tenant_id) & (Invoice.id == Payment.invoice_id),
        )
        .where(
            Payment.tenant_id == db.tenant_id,
            Payment.void_at.is_(None),
            Payment.received_on >= first,
            Payment.received_on < after,
        )
        .order_by(Payment.received_on, Payment.id)
    )
    return [(p, i) for p, i in found]
