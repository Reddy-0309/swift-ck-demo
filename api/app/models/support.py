"""After delivery: warranty, yearly maintenance, and the tickets that they cover."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

TICKET_KINDS = ("danger", "fault", "question", "change")
TICKET_STATES = ("new", "open", "waiting", "solved", "moved")
COVERS = ("danger", "warranty", "maintenance", "outside")
ENTRY_KINDS = ("message", "note", "checked", "solved", "moved", "reopened")


class CareContract(Keyed, TimeMixin, VersionMixin, Base):
    """The work of one checked order was delivered. Its warranty runs, and years can follow."""

    __tablename__ = "care_contracts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "order_id"),
        _to("purchase_orders", "order_id"),
        CheckConstraint("warranty_until >= delivered_on", name="warranty"),
    )

    order_id: Mapped[uuid.UUID]
    delivered_on: Mapped[date]
    #: The last day.
    warranty_until: Mapped[date]
    recorded_by_ref: Mapped[str] = mapped_column(REF)
    #: The last reminder that went out for the cover that runs now: 60, 30, 7 or 0 days.
    reminded_days: Mapped[int | None]


class CareYear(Keyed, Base):
    """One year of maintenance as the client ordered it. Never changed and never removed."""

    __tablename__ = "care_years"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "contract_id", "number"),
        _to("care_contracts", "contract_id"),
        CheckConstraint("number >= 1", name="number"),
        CheckConstraint("ends_on > starts_on", name="period"),
        CheckConstraint("amount > 0", name="amount"),
        CheckConstraint("hours BETWEEN 0 AND 2000", name="hours"),
    )

    contract_id: Mapped[uuid.UUID]
    #: From 1. An invoice names the year with it.
    number: Mapped[int]
    starts_on: Mapped[date]
    ends_on: Mapped[date]
    #: Whole paise, without GST.
    amount: Mapped[int] = mapped_column(BigInteger)
    #: Hours of small changes that this year includes.
    hours: Mapped[int]
    ordered_by_ref: Mapped[str] = mapped_column(REF)
    ordered_at: Mapped[datetime]


class Ticket(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "tickets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "number"),
        _to("care_contracts", "contract_id"),
        _to("care_years", "year_id"),
        _to("change_requests", "change_id"),
        CheckConstraint(_in("asked_kind", TICKET_KINDS), name="asked_kind"),
        CheckConstraint(_in("kind", TICKET_KINDS), name="kind"),
        CheckConstraint(_in("state", TICKET_STATES), name="state"),
        CheckConstraint(_in("cover", COVERS), name="cover"),
        # Only a danger is reported without a contract.
        CheckConstraint("contract_id IS NOT NULL OR asked_kind = 'danger'", name="contract"),
        CheckConstraint(
            "(cover IS NULL) = (checked_at IS NULL)"
            " AND (cover IS NULL) = (checked_by_ref IS NULL)"
            " AND (cover IS NOT NULL OR state IN ('new', 'waiting'))",
            name="checked",
        ),
        CheckConstraint(
            "(year_id IS NOT NULL) = (cover IS NOT DISTINCT FROM 'maintenance')", name="year"
        ),
        CheckConstraint("(state = 'moved') = (change_id IS NOT NULL)", name="moved"),
        # Work inside the plan never becomes a bill.
        CheckConstraint("change_id IS NULL OR cover = 'outside'", name="billable"),
        CheckConstraint("(state = 'solved') = (solved_at IS NOT NULL)", name="solved"),
        CheckConstraint("hours BETWEEN 0 AND 2000", name="hours"),
        Index("ix_tickets_year", "tenant_id", "year_id", postgresql_where=text("hours > 0")),
    )

    number: Mapped[int]
    contract_id: Mapped[uuid.UUID | None]
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    #: What the client called it. ``kind`` is what the project manager found.
    asked_kind: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16), default="new")
    raised_by_ref: Mapped[str] = mapped_column(REF)
    #: The day that decides about the cover.
    raised_on: Mapped[date]
    cover: Mapped[str | None] = mapped_column(String(16))
    year_id: Mapped[uuid.UUID | None]
    #: Estimated, for a change. They count against the hours of the year.
    hours: Mapped[float] = mapped_column(Numeric(7, 2, asdecimal=False), default=0)
    checked_by_ref: Mapped[str | None] = mapped_column(REF)
    checked_at: Mapped[datetime | None]
    solved_at: Mapped[datetime | None]
    change_id: Mapped[uuid.UUID | None]


class TicketEntry(Keyed, Base):
    """What was written and done, in order. A note is for Swift only."""

    __tablename__ = "ticket_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("tickets", "ticket_id"),
        CheckConstraint(_in("kind", ENTRY_KINDS), name="kind"),
        Index("ix_ticket_entries_ticket", "tenant_id", "ticket_id", "at"),
    )

    ticket_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    by_ref: Mapped[str] = mapped_column(REF)
    at: Mapped[datetime]
