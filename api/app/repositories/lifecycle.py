from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select

from app.core.db import TenantSession
from app.models import Enquiry, Nda, NdaSignature, NdaTemplate, PurchaseOrder, Quotation


def enquiries(db: TenantSession) -> Sequence[Enquiry]:
    return db.scalars(
        select(Enquiry)
        .where(Enquiry.tenant_id == db.tenant_id)
        .order_by(Enquiry.number.desc())
        .limit(500)
    ).all()


def templates(db: TenantSession) -> Sequence[NdaTemplate]:
    return db.scalars(
        select(NdaTemplate)
        .where(NdaTemplate.tenant_id == db.tenant_id)
        .order_by(NdaTemplate.number.desc())
        .limit(200)
    ).all()


def approved_template(db: TenantSession) -> NdaTemplate | None:
    """The newest wording that was approved."""
    return db.scalars(
        select(NdaTemplate)
        .where(NdaTemplate.tenant_id == db.tenant_id, NdaTemplate.approved_at.is_not(None))
        .order_by(NdaTemplate.number.desc())
        .limit(1)
    ).one_or_none()


def ndas(db: TenantSession) -> Sequence[Nda]:
    return db.scalars(
        select(Nda).where(Nda.tenant_id == db.tenant_id).order_by(Nda.number.desc()).limit(200)
    ).all()


def open_nda(db: TenantSession) -> Nda | None:
    return db.scalars(
        select(Nda).where(Nda.tenant_id == db.tenant_id, Nda.state == "sent")
    ).one_or_none()


def signatures(db: TenantSession, nda_ids: Sequence[uuid.UUID]) -> Sequence[NdaSignature]:
    return db.scalars(
        select(NdaSignature)
        .where(NdaSignature.tenant_id == db.tenant_id, NdaSignature.nda_id.in_(nda_ids))
        .order_by(NdaSignature.at)
    ).all()


def quotations(db: TenantSession, *, drafts: bool) -> Sequence[Quotation]:
    q = select(Quotation).where(Quotation.tenant_id == db.tenant_id)
    if not drafts:
        q = q.where(Quotation.state != "draft")
    return db.scalars(q.order_by(Quotation.created_at.desc()).limit(300)).all()


def orders(db: TenantSession, quotation_ids: Sequence[uuid.UUID]) -> Sequence[PurchaseOrder]:
    """Newest first."""
    return db.scalars(
        select(PurchaseOrder)
        .where(
            PurchaseOrder.tenant_id == db.tenant_id, PurchaseOrder.quotation_id.in_(quotation_ids)
        )
        .order_by(PurchaseOrder.created_at.desc())
    ).all()


def reference_used(db: TenantSession, reference: str) -> bool:
    q = select(PurchaseOrder.id).where(
        PurchaseOrder.tenant_id == db.tenant_id,
        PurchaseOrder.reference == reference,
        PurchaseOrder.state != "returned",
    )
    return db.scalars(q.limit(1)).first() is not None


def verified_orders(db: TenantSession) -> Sequence[tuple[PurchaseOrder, int, str]]:
    found = db.execute(
        select(PurchaseOrder, Quotation.number, Quotation.title)
        .join(
            Quotation,
            (Quotation.tenant_id == PurchaseOrder.tenant_id)
            & (Quotation.id == PurchaseOrder.quotation_id),
        )
        .where(PurchaseOrder.tenant_id == db.tenant_id, PurchaseOrder.state == "verified")
        .order_by(PurchaseOrder.created_at.desc())
    )
    return [(order, number or 0, title) for order, number, title in found]


def signed_nda(db: TenantSession) -> bool:
    q = select(Nda.id).where(Nda.tenant_id == db.tenant_id, Nda.state == "signed")
    return db.scalars(q.limit(1)).first() is not None
