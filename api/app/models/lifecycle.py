"""Before the first project: enquiries, and the confidentiality agreement (NDA)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

ENQUIRY_STATES = ("open", "proposed", "client", "lost")
SOURCES = ("website", "referral", "event", "call", "tender", "existing", "other")
LOSSES = ("price", "timing", "competitor", "no_answer", "not_a_fit", "duplicate", "other")
SIDES = ("swift", "client")


class Enquiry(Keyed, TimeMixin, VersionMixin, Base):
    """Somebody asked for work. Kept in Swift's own organisation; no client exists yet."""

    __tablename__ = "enquiries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "number"),
        CheckConstraint(_in("state", ENQUIRY_STATES), name="state"),
        CheckConstraint(_in("source", SOURCES), name="source"),
        CheckConstraint(_in("lost_reason", LOSSES), name="lost_reason"),
        CheckConstraint("(state = 'lost') = (lost_reason IS NOT NULL)", name="lost"),
        CheckConstraint("(state IN ('client', 'lost')) = (closed_at IS NOT NULL)", name="closed"),
        CheckConstraint(
            "state NOT IN ('proposed', 'client')"
            " OR (proposed_by_ref IS NOT NULL AND client_id IS NOT NULL)",
            name="proposed",
        ),
        CheckConstraint("state <> 'client' OR decided_by_ref IS NOT NULL", name="decided"),
        # Whoever proposes a client never approves it.
        CheckConstraint("decided_by_ref <> proposed_by_ref", name="second_person"),
        Index("ix_enquiries_state", "tenant_id", "state", text("created_at DESC")),
    )

    number: Mapped[int]
    company: Mapped[str] = mapped_column(String(200))
    contact_name: Mapped[str] = mapped_column(String(120))
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_phone: Mapped[str] = mapped_column(String(40))
    need: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16), default="open")
    owner_ref: Mapped[str] = mapped_column(REF)
    #: The code that the client will sign in with, once it is approved.
    client_id: Mapped[str | None] = mapped_column(String(63))
    proposed_by_ref: Mapped[str | None] = mapped_column(REF)
    decided_by_ref: Mapped[str | None] = mapped_column(REF)
    #: Why an administrator sent the proposal back.
    note: Mapped[str] = mapped_column(Text, default="", server_default="")
    lost_reason: Mapped[str | None] = mapped_column(String(16))
    closed_at: Mapped[datetime | None]


class NdaTemplate(Keyed, TimeMixin, VersionMixin, Base):
    """Swift's own wording. An approved version never changes; an edit is a new version."""

    __tablename__ = "nda_templates"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "number"),
        CheckConstraint("(approved_by_ref IS NULL) = (approved_at IS NULL)", name="approved"),
        CheckConstraint("approved_by_ref <> author_ref", name="second_person"),
    )

    number: Mapped[int]
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    #: The last person who changed the words.
    author_ref: Mapped[str] = mapped_column(REF)
    approved_by_ref: Mapped[str | None] = mapped_column(REF)
    approved_at: Mapped[datetime | None]


class Nda(Keyed, TimeMixin, VersionMixin, Base):
    """One agreement with one client. It holds its own copy of the words, and their hash."""

    __tablename__ = "ndas"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "number"),
        CheckConstraint("state IN ('sent', 'signed', 'cancelled')", name="state"),
        CheckConstraint("(state = 'signed') = (signed_at IS NOT NULL)", name="signed"),
        CheckConstraint("(state = 'cancelled') = (cancelled_by_ref IS NOT NULL)", name="cancelled"),
        # Two open ones would leave people wondering which to sign.
        Index("uq_ndas_open", "tenant_id", unique=True, postgresql_where=text("state = 'sent'")),
    )

    number: Mapped[int]
    #: The template lives in Swift's organisation, so its number is kept and not a key.
    template_number: Mapped[int]
    legal_name: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16), default="sent")
    sent_by_ref: Mapped[str] = mapped_column(REF)
    signed_at: Mapped[datetime | None]
    cancelled_by_ref: Mapped[str | None] = mapped_column(REF)


class NdaSignature(Keyed, Base):
    """Who accepted which words, for which side and when. Never changed and never removed."""

    __tablename__ = "nda_signatures"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "nda_id", "side"),
        _to("ndas", "nda_id"),
        CheckConstraint(_in("side", SIDES), name="side"),
    )

    nda_id: Mapped[uuid.UUID]
    side: Mapped[str] = mapped_column(String(8))
    by_ref: Mapped[str] = mapped_column(REF)
    #: As it was on that day. It stays with the agreement, also after the account is erased.
    name: Mapped[str] = mapped_column(String(120))
    job_title: Mapped[str] = mapped_column(String(120))
    sha256: Mapped[str] = mapped_column(String(64))
    at: Mapped[datetime]
