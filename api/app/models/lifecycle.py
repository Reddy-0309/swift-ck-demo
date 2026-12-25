"""Before the first project: enquiries, and the confidentiality agreement (NDA)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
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


QUOTE_STATES = ("draft", "sent", "accepted", "declined", "withdrawn")
ORDER_STATES = ("placed", "verified", "returned")


class Quotation(Keyed, TimeMixin, VersionMixin, Base):
    """What Swift offers a client, without tax. Numbered when it is sent, and fixed from then on.

    Money is whole paise. ``lines`` and ``milestones`` are stored with their amounts, so that what
    the client accepted never depends on how a later version of this code rounds.
    """

    __tablename__ = "quotations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "number"),
        CheckConstraint(_in("state", QUOTE_STATES), name="state"),
        CheckConstraint(
            "(state = 'draft') = (number IS NULL) AND (state = 'draft') = (sha256 IS NULL)"
            " AND (state = 'draft') = (sent_by_ref IS NULL)",
            name="sent",
        ),
        CheckConstraint(
            "(state IN ('accepted', 'declined', 'withdrawn')) = (decided_at IS NOT NULL)",
            name="decided",
        ),
        CheckConstraint("total >= 0", name="total"),
        CheckConstraint("payment_days BETWEEN 0 AND 180", name="payment_days"),
        CheckConstraint("warranty_days BETWEEN 0 AND 3650", name="warranty_days"),
        CheckConstraint("amc_rate BETWEEN 0 AND 10000", name="amc_rate"),
        CheckConstraint("amc_hours BETWEEN 0 AND 2000", name="amc_hours"),
    )

    number: Mapped[int | None]
    title: Mapped[str] = mapped_column(String(200))
    scope: Mapped[str] = mapped_column(Text)
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    milestones: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    total: Mapped[int] = mapped_column(BigInteger)
    payment_days: Mapped[int]
    valid_until: Mapped[date]
    warranty_days: Mapped[int]
    #: Of the total, each year, in hundredths of a percent. Null: no maintenance offered.
    amc_rate: Mapped[int | None]
    #: Hours of small changes that a year of maintenance includes.
    amc_hours: Mapped[int] = mapped_column(default=0, server_default="0")
    state: Mapped[str] = mapped_column(String(16), default="draft")
    #: The last person who changed the draft.
    author_ref: Mapped[str] = mapped_column(REF)
    sent_by_ref: Mapped[str | None] = mapped_column(REF)
    sent_at: Mapped[datetime | None]
    sha256: Mapped[str | None] = mapped_column(String(64))
    decided_by_ref: Mapped[str | None] = mapped_column(REF)
    #: As it was on that day, like the name on an agreement.
    decided_by_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    decided_at: Mapped[datetime | None]
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")


class PurchaseOrder(Keyed, TimeMixin, VersionMixin, Base):
    """The client's order for an accepted quotation, checked by somebody who did not offer it."""

    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("quotations", "quotation_id"),
        _to("uploads", "upload_id"),
        CheckConstraint(_in("state", ORDER_STATES), name="state"),
        CheckConstraint("amount > 0", name="amount"),
        CheckConstraint(
            "(state = 'placed') = (checked_by_ref IS NULL)"
            " AND (state = 'placed') = (checked_at IS NULL)",
            name="checked",
        ),
        CheckConstraint("state <> 'returned' OR reason <> ''", name="returned"),
        CheckConstraint("checked_by_ref <> placed_by_ref", name="second_person"),
        Index(
            "uq_purchase_orders_quotation", "tenant_id", "quotation_id", unique=True,
            postgresql_where=text("state <> 'returned'"),
        ),
        Index(
            "uq_purchase_orders_reference", "tenant_id", "reference", unique=True,
            postgresql_where=text("state <> 'returned'"),
        ),
    )  # fmt: skip

    quotation_id: Mapped[uuid.UUID]
    #: The number that the client gave it.
    reference: Mapped[str] = mapped_column(String(60))
    ordered_on: Mapped[date]
    amount: Mapped[int] = mapped_column(BigInteger)
    upload_id: Mapped[uuid.UUID | None]
    state: Mapped[str] = mapped_column(String(16), default="placed")
    placed_by_ref: Mapped[str] = mapped_column(REF)
    checked_by_ref: Mapped[str | None] = mapped_column(REF)
    checked_at: Mapped[datetime | None]
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")
