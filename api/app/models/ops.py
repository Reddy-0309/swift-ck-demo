from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    ForeignKeyConstraint,
    Index,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin


class AuditHead(TenantMixin, Base):
    __tablename__ = "audit_heads"
    __table_args__ = (PrimaryKeyConstraint("tenant_id"),)

    seq: Mapped[int] = mapped_column(BigInteger)
    entry_hash: Mapped[str] = mapped_column(String(64))


class AuditEntry(TenantMixin, Base):
    __tablename__ = "audit_entries"
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "seq"),
        Index("ix_audit_entries_entity", "tenant_id", "entity_type", "entity_id"),
        Index("ix_audit_entries_action", "tenant_id", "action", "seq"),
    )

    seq: Mapped[int] = mapped_column(BigInteger)
    at: Mapped[datetime]
    actor_ref: Mapped[str | None] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB)
    prev_hash: Mapped[str] = mapped_column(String(64))
    entry_hash: Mapped[str] = mapped_column(String(64))


class Counter(TenantMixin, Base):
    """Numbers people see (certificates, tickets, projects). Locked while a number is taken."""

    __tablename__ = "counters"
    __table_args__ = (PrimaryKeyConstraint("tenant_id", "name"),)

    name: Mapped[str] = mapped_column(String(64))
    value: Mapped[int] = mapped_column(BigInteger)


class Upload(IdMixin, TenantMixin, Base):
    __tablename__ = "uploads"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        ForeignKeyConstraint(
            ["tenant_id", "created_by"], ["core.users.tenant_id", "core.users.id"]
        ),
        Index("ix_uploads_status", "tenant_id", "status", "created_at"),
    )

    #: Null when Swift staff uploaded while working in a client organisation.
    created_by: Mapped[uuid.UUID | None]
    created_by_ref: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(16))
    filename: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))  # pending, checking, ready, rejected, expired
    reason: Mapped[str | None] = mapped_column(String(64))
    multipart_id: Mapped[str] = mapped_column(Text)
    quarantine_key: Mapped[str] = mapped_column(String(255))
    object_key: Mapped[str | None] = mapped_column(String(255))
    media_type: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime]


class MailMessage(IdMixin, TenantMixin, Base):
    __tablename__ = "mail_messages"
    __table_args__ = (Index("ix_mail_messages_created", "tenant_id", "created_at"),)

    template: Mapped[str] = mapped_column(String(64))
    #: Address, subject and body, sealed. Cleared once the message is sent.
    sealed_message: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))  # queued, sent
    created_at: Mapped[datetime]
    sent_at: Mapped[datetime | None]


# ---------------------------------------------------------------- tables without a tenant


class RateLimitBucket(Base):
    __tablename__ = "rate_limit_buckets"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    slot: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    count: Mapped[int]
    expires_at: Mapped[datetime] = mapped_column(index=True)


class LoginThrottle(Base):
    __tablename__ = "login_throttles"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    failures: Mapped[int]
    last_failure_at: Mapped[datetime] = mapped_column(index=True)
    locked_until: Mapped[datetime | None]


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    at: Mapped[datetime]


#: Tables that may exist without row-level security, each with its reason.
RLS_EXEMPT_TABLES: dict[str, str] = {
    "core.rate_limit_buckets": "Hashed counters read before the tenant is known",
    "core.login_throttles": "Hashed counters read before the tenant is known",
    "core.signing_keys": "Public keys that every host may read; holds no tenant data",
    "core.worker_heartbeats": "Process health; holds no tenant data",
    "public.alembic_version": "Migration bookkeeping",
    "public.procrastinate_jobs": "Queue; arguments hold ids only",
    "public.procrastinate_events": "Queue bookkeeping",
    "public.procrastinate_periodic_defers": "Queue bookkeeping",
    "public.procrastinate_workers": "Queue bookkeeping",
}
