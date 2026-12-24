"""Connections to a client's learning system (LTI 1.3) and to anything that listens (webhooks)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

#: The most that somebody can get from a launch (docs/SECURITY.md §5).
STAFF_ROLES = ("instructor", "learning_lead")


class LtiPlatform(Keyed, TimeMixin, VersionMixin, Base):
    """A client's learning system that opens courses here."""

    __tablename__ = "lti_platforms"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "issuer", "client_id"),
        CheckConstraint(_in("staff_role", STAFF_ROLES), name="staff_role"),
    )

    name: Mapped[str] = mapped_column(String(120))
    issuer: Mapped[str] = mapped_column(String(500))
    client_id: Mapped[str] = mapped_column(String(200))
    auth_url: Mapped[str] = mapped_column(String(500))
    token_url: Mapped[str] = mapped_column(String(500))
    keys_url: Mapped[str] = mapped_column(String(500))
    deployments: Mapped[list[str]] = mapped_column(ARRAY(String(255)))
    #: For people whom the learning system calls teachers. None: everybody starts as a worker.
    staff_role: Mapped[str | None] = mapped_column(String(32))
    enabled: Mapped[bool] = mapped_column(default=True)
    sealed_key: Mapped[str]
    public_key: Mapped[dict[str, Any]] = mapped_column(JSONB)


class LtiGrade(Keyed, Base):
    """Where to report that somebody finished a course."""

    __tablename__ = "lti_grades"
    __table_args__ = (
        UniqueConstraint("tenant_id", "enrolment_id", "line_item"),
        _to("enrolments", "enrolment_id", ondelete="CASCADE"),
        _to("lti_platforms", "platform_id", ondelete="CASCADE"),
    )

    enrolment_id: Mapped[uuid.UUID]
    platform_id: Mapped[uuid.UUID]
    line_item: Mapped[str] = mapped_column(String(1000))
    subject: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime]
    sent_at: Mapped[datetime | None]
    problem: Mapped[str | None] = mapped_column(String(40))


class LtiRoster(Keyed, Base):
    """A class in the learning system whose people can be put on a course here."""

    __tablename__ = "lti_rosters"
    __table_args__ = (
        UniqueConstraint("tenant_id", "platform_id", "context_id", "course_id"),
        _to("lti_platforms", "platform_id", ondelete="CASCADE"),
        _to("courses", "course_id", ondelete="CASCADE"),
    )

    platform_id: Mapped[uuid.UUID]
    course_id: Mapped[uuid.UUID]
    context_id: Mapped[str] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(String(200))
    members_url: Mapped[str] = mapped_column(String(1000))
    synced_at: Mapped[datetime | None]
    found: Mapped[int] = mapped_column(default=0)
    added: Mapped[int] = mapped_column(default=0)
    problem: Mapped[str | None] = mapped_column(String(40))


class Webhook(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "webhooks"
    __table_args__ = (UniqueConstraint("tenant_id", "id"),)

    name: Mapped[str] = mapped_column(String(120))
    url: Mapped[str] = mapped_column(String(1000))
    #: The adapter that writes the request.
    style: Mapped[str] = mapped_column(String(32), default="signed")
    events: Mapped[list[str]] = mapped_column(ARRAY(String(40)))
    enabled: Mapped[bool] = mapped_column(default=True)
    sealed_secret: Mapped[str]
    created_by_ref: Mapped[str] = mapped_column(REF)


class WebhookDelivery(Keyed, Base):
    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        _to("webhooks", "webhook_id", ondelete="CASCADE"),
        Index("ix_webhook_deliveries_webhook", "tenant_id", "webhook_id", "created_at"),
    )

    webhook_id: Mapped[uuid.UUID]
    event: Mapped[str] = mapped_column(String(40))
    #: Ids and references only. No names and no addresses.
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime]
    attempts: Mapped[int] = mapped_column(default=0)
    status: Mapped[int | None]
    problem: Mapped[str | None] = mapped_column(String(40))
    delivered_at: Mapped[datetime | None]
    gave_up_at: Mapped[datetime | None]
