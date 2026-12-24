"""Complaints, their two clocks, and who answered."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TenantMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

TOPICS = ("privacy", "wrong_guidance", "access", "conduct", "other")
#: ``waiting`` is shown to people. It stops no clock.
STATES = ("received", "acknowledged", "waiting", "resolved")
OUTCOMES = ("upheld", "partly_upheld", "not_upheld")
#: ``receipt`` is automatic and answers nothing. ``note`` is for staff only.
ENTRIES = ("receipt", "answer", "reply", "note")


class Grievance(Keyed, Base):
    __tablename__ = "grievances"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "number"),
        UniqueConstraint("tenant_id", "code_hash"),
        _to("users", "user_id"),
        CheckConstraint(_in("topic", TOPICS), name="topic"),
        CheckConstraint(_in("state", STATES), name="state"),
        CheckConstraint(_in("outcome", OUTCOMES), name="outcome"),
        CheckConstraint(
            "(state = 'received') = (acknowledged_at IS NULL)"
            " AND (acknowledged_at IS NULL) = (acknowledged_by_ref IS NULL)",
            name="acknowledged",
        ),
        CheckConstraint(
            "(state = 'resolved') = (resolved_at IS NOT NULL)"
            " AND (resolved_at IS NULL) = (resolved_by_ref IS NULL)"
            " AND (resolved_at IS NULL) = (outcome IS NULL)",
            name="resolved",
        ),
        # Nobody answers their own complaint.
        CheckConstraint(
            "filed_by_ref IS NULL OR (acknowledged_by_ref IS DISTINCT FROM filed_by_ref"
            " AND resolved_by_ref IS DISTINCT FROM filed_by_ref)",
            name="second_person",
        ),
        # A late answer cannot be stored without the record that it was late.
        CheckConstraint(
            "acknowledged_at IS NULL OR acknowledged_at <= acknowledge_by"
            " OR acknowledge_missed_at IS NOT NULL",
            name="late_acknowledgement",
        ),
        CheckConstraint(
            "resolved_at IS NULL OR resolved_at <= resolve_by OR resolve_missed_at IS NOT NULL",
            name="late_resolution",
        ),
        Index("ix_grievances_user", "tenant_id", "user_id"),
        Index(
            "ix_grievances_running", "tenant_id", "received_at",
            postgresql_where=text("resolved_at IS NULL"),
        ),
    )  # fmt: skip

    number: Mapped[int]
    #: Somebody without an account proves with this code that the complaint is theirs.
    code_hash: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[uuid.UUID | None]
    filed_by_ref: Mapped[str | None] = mapped_column(REF)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(254))
    language: Mapped[str] = mapped_column(String(8))
    topic: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16))
    received_at: Mapped[datetime]
    acknowledge_by: Mapped[datetime]
    acknowledged_at: Mapped[datetime | None]
    acknowledged_by_ref: Mapped[str | None] = mapped_column(REF)
    acknowledge_missed_at: Mapped[datetime | None]
    resolve_by: Mapped[datetime]
    resolved_at: Mapped[datetime | None]
    resolved_by_ref: Mapped[str | None] = mapped_column(REF)
    resolve_missed_at: Mapped[datetime | None]
    outcome: Mapped[str | None] = mapped_column(String(16))
    #: How many hours were left at the last warning, per clock.
    acknowledge_warned: Mapped[int | None]
    resolve_warned: Mapped[int | None]


class GrievanceEntry(Keyed, Base):
    """What was said, by whom and when. Entries are never changed."""

    __tablename__ = "grievance_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("grievances", "grievance_id", ondelete="CASCADE"),
        CheckConstraint(_in("kind", ENTRIES), name="kind"),
        CheckConstraint("kind NOT IN ('answer', 'note') OR by_ref IS NOT NULL", name="named"),
        Index("ix_grievance_entries_grievance", "tenant_id", "grievance_id", "at"),
    )

    grievance_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(16))
    by_ref: Mapped[str | None] = mapped_column(REF)
    #: The name the person was given. Kept, because staff may leave.
    by_name: Mapped[str] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime]


class GrievanceOfficer(TenantMixin, VersionMixin, Base):
    """The person who answers for complaints here. Their name is public."""

    __tablename__ = "grievance_officers"

    tenant_id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254))
