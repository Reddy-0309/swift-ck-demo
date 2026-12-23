"""Queries for the conversion workbench."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select

from app.core.db import TenantSession
from app.models import Conversion, ConversionItem


def conversions(db: TenantSession) -> Sequence[Conversion]:
    return db.scalars(
        select(Conversion)
        .where(Conversion.tenant_id == db.tenant_id)
        .order_by(Conversion.created_at.desc(), Conversion.id)
        .limit(200)
    ).all()


def running(db: TenantSession, source_id: uuid.UUID) -> bool:
    return bool(
        db.scalar(
            select(Conversion.id)
            .where(
                Conversion.tenant_id == db.tenant_id,
                Conversion.source_id == source_id,
                Conversion.status == "queued",
            )
            .limit(1)
        )
    )


def items(db: TenantSession, conversion_id: uuid.UUID) -> Sequence[ConversionItem]:
    return db.scalars(
        select(ConversionItem)
        .where(
            ConversionItem.tenant_id == db.tenant_id,
            ConversionItem.conversion_id == conversion_id,
        )
        .order_by(ConversionItem.position, ConversionItem.id)
    ).all()


def counts(db: TenantSession) -> dict[uuid.UUID, tuple[int, int]]:
    """All items, and those nobody has decided on yet."""
    rows = db.execute(
        select(
            ConversionItem.conversion_id,
            func.count(),
            func.count().filter(ConversionItem.state == "proposed"),
        )
        .where(ConversionItem.tenant_id == db.tenant_id)
        .group_by(ConversionItem.conversion_id)
    )
    return {i: (n, left) for i, n, left in rows}
