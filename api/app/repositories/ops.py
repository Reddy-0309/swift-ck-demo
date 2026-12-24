from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select, text

from app.core.db import TenantSession
from app.models import AuditEntry, MailMessage, Upload, WorkerHeartbeat


def audit_page(
    db: TenantSession, *, before: int | None, action: str | None, limit: int
) -> Sequence[AuditEntry]:
    q = select(AuditEntry).where(AuditEntry.tenant_id == db.tenant_id)
    if before:
        q = q.where(AuditEntry.seq < before)
    if action:
        q = q.where(AuditEntry.action == action)
    return db.scalars(q.order_by(AuditEntry.seq.desc()).limit(limit)).all()


def upload(db: TenantSession, upload_id: uuid.UUID, *, lock: bool = False) -> Upload | None:
    q = select(Upload).where(Upload.tenant_id == db.tenant_id, Upload.id == upload_id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def abandoned_uploads(db: TenantSession, before: datetime) -> Sequence[Upload]:
    return db.scalars(
        select(Upload)
        .where(
            Upload.tenant_id == db.tenant_id,
            Upload.status == "pending",
            Upload.created_at < before,
        )
        .limit(500)
    ).all()


def mail(db: TenantSession, message_id: uuid.UUID) -> MailMessage | None:
    return db.scalars(
        select(MailMessage)
        .where(MailMessage.tenant_id == db.tenant_id, MailMessage.id == message_id)
        .with_for_update()
    ).one_or_none()


def heartbeat(db: TenantSession, name: str) -> datetime | None:
    row = db.get(WorkerHeartbeat, name)
    return row.at if row else None


def next_number(db: TenantSession, name: str) -> int:
    """Take the next number. The row stays locked until commit, so numbers have no gaps."""
    value = db.scalar(
        text(
            "INSERT INTO core.counters (tenant_id, name, value) VALUES (:t, :n, 1) "
            "ON CONFLICT (tenant_id, name) DO UPDATE SET value = core.counters.value + 1 "
            "RETURNING value"
        ),
        {"t": db.tenant_id, "n": name},
    )
    assert value is not None
    return int(value)
