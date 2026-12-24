"""Queries for complaints."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select

from app.core.db import TenantSession
from app.models import Grievance, GrievanceEntry, GrievanceOfficer


def running(db: TenantSession) -> Sequence[Grievance]:
    return db.scalars(
        select(Grievance)
        .where(Grievance.tenant_id == db.tenant_id, Grievance.resolved_at.is_(None))
        .order_by(Grievance.received_at)
        .with_for_update()
    ).all()


def listed(db: TenantSession, user_id: uuid.UUID | None = None) -> Sequence[Grievance]:
    q = select(Grievance).where(Grievance.tenant_id == db.tenant_id)
    if user_id:
        q = q.where(Grievance.user_id == user_id)
    # Open ones first, then the newest.
    return db.scalars(
        q.order_by(Grievance.resolved_at.desc().nulls_first(), Grievance.received_at).limit(500)
    ).all()


def by_code(db: TenantSession, code_hash: str, *, lock: bool = False) -> Grievance | None:
    q = select(Grievance).where(
        Grievance.tenant_id == db.tenant_id, Grievance.code_hash == code_hash
    )
    return db.scalars(q.with_for_update() if lock else q).one_or_none()


def entries(db: TenantSession, grievance_id: uuid.UUID) -> Sequence[GrievanceEntry]:
    return db.scalars(
        select(GrievanceEntry)
        .where(
            GrievanceEntry.tenant_id == db.tenant_id,
            GrievanceEntry.grievance_id == grievance_id,
        )
        .order_by(GrievanceEntry.at, GrievanceEntry.id)
    ).all()


def officer(db: TenantSession, *, lock: bool = False) -> GrievanceOfficer | None:
    q = select(GrievanceOfficer).where(GrievanceOfficer.tenant_id == db.tenant_id)
    return db.scalars(q.with_for_update() if lock else q).one_or_none()
