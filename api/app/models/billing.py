"""Swift's invoices to its clients. Money is whole paise."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

INVOICE_KINDS = ("milestone", "amc")


class BillingSettings(Keyed, TimeMixin, VersionMixin, Base):
    """Swift's tax details and bank account, in its own organisation. Without an approved version
    nobody can issue an invoice. An approved version never changes."""

    __tablename__ = "billing_settings"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "number"),
        CheckConstraint("(approved_by_ref IS NULL) = (approved_at IS NULL)", name="approved"),
        # A changed bank account sends the money elsewhere, so a second person looks at it.
        CheckConstraint("approved_by_ref <> author_ref", name="second_person"),
    )

    number: Mapped[int]
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    author_ref: Mapped[str] = mapped_column(REF)
    approved_by_ref: Mapped[str | None] = mapped_column(REF)
    approved_at: Mapped[datetime | None]


class BillingProfile(Keyed, TimeMixin, VersionMixin, Base):
    """Whom the invoices of this client are made out to."""

    __tablename__ = "billing_profiles"
    __table_args__ = (UniqueConstraint("tenant_id"),)

    legal_name: Mapped[str] = mapped_column(String(200))
    address: Mapped[str] = mapped_column(String(500))
    #: Null: not registered for GST.
    gstin: Mapped[str | None] = mapped_column(String(15))
    #: Two digits. It decides between CGST with SGST, and IGST.
    state: Mapped[str] = mapped_column(String(2))


class Invoice(Keyed, TimeMixin, VersionMixin, Base):
    """Fixed from the moment it is issued. A mistake is corrected with a credit note for all of it.

    ``seller`` and ``buyer`` are copies, so later settings never change an old invoice.
    """

    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("purchase_orders", "order_id"),
        CheckConstraint(_in("kind", INVOICE_KINDS), name="kind"),
        CheckConstraint("taxable > 0 AND cgst >= 0 AND sgst = cgst AND igst >= 0", name="sums"),
        CheckConstraint("igst = 0 OR cgst = 0", name="one_tax"),
        CheckConstraint("total = taxable + cgst + sgst + igst", name="total"),
        CheckConstraint("rate BETWEEN 0 AND 10000", name="rate"),
        CheckConstraint(
            "(kind = 'amc') = (period_start IS NOT NULL)"
            " AND (period_start IS NULL) = (period_end IS NULL)",
            name="period",
        ),
        CheckConstraint(
            "(credit_code IS NULL) = (credited_on IS NULL)"
            " AND (credit_code IS NULL) = (credited_by_ref IS NULL)"
            " AND (credit_code IS NULL) = (credit_reason = '')",
            name="credited",
        ),
        # The series is Swift's, not the client's: one number for the whole country.
        Index("uq_invoices_code", "code", unique=True),
        Index("uq_invoices_credit_code", "credit_code", unique=True),
        Index(
            "uq_invoices_step", "tenant_id", "order_id", "kind", "step", unique=True,
            postgresql_where=text("credit_code IS NULL"),
        ),
        Index("ix_invoices_issued", "tenant_id", "issued_on"),
    )  # fmt: skip

    #: The law allows 16 characters.
    code: Mapped[str] = mapped_column(String(16))
    order_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(16))
    #: The payment step of the quotation, or the year of maintenance. From 1.
    step: Mapped[int]
    period_start: Mapped[date | None]
    period_end: Mapped[date | None]
    description: Mapped[str] = mapped_column(String(500))
    quotation: Mapped[str] = mapped_column(String(80))
    order_reference: Mapped[str] = mapped_column(String(60))
    seller: Mapped[dict[str, Any]] = mapped_column(JSONB)
    buyer: Mapped[dict[str, Any]] = mapped_column(JSONB)
    sac: Mapped[str] = mapped_column(String(8))
    #: Hundredths of a percent.
    rate: Mapped[int]
    taxable: Mapped[int] = mapped_column(BigInteger)
    cgst: Mapped[int] = mapped_column(BigInteger)
    sgst: Mapped[int] = mapped_column(BigInteger)
    igst: Mapped[int] = mapped_column(BigInteger)
    total: Mapped[int] = mapped_column(BigInteger)
    issued_on: Mapped[date]
    due_on: Mapped[date]
    issued_by_ref: Mapped[str] = mapped_column(REF)
    credit_code: Mapped[str | None] = mapped_column(String(16))
    credited_on: Mapped[date | None]
    credited_by_ref: Mapped[str | None] = mapped_column(REF)
    credit_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    #: The PDFs, once the worker has made them.
    file_key: Mapped[str | None] = mapped_column(String(300))
    credit_key: Mapped[str | None] = mapped_column(String(300))


class Payment(Keyed, TimeMixin, VersionMixin, Base):
    """What arrived for an invoice, and what the client kept back as TDS. A mistake is struck."""

    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("invoices", "invoice_id"),
        CheckConstraint("amount >= 0 AND tds >= 0 AND amount + tds > 0", name="amount"),
        CheckConstraint(
            "(void_at IS NULL) = (void_by_ref IS NULL) AND (void_at IS NULL) = (void_reason = '')",
            name="void",
        ),
        Index("ix_payments_invoice", "tenant_id", "invoice_id"),
        Index("ix_payments_received", "tenant_id", "received_on"),
    )

    invoice_id: Mapped[uuid.UUID]
    received_on: Mapped[date]
    amount: Mapped[int] = mapped_column(BigInteger)
    tds: Mapped[int] = mapped_column(BigInteger)
    #: Of the bank, such as a UTR.
    reference: Mapped[str] = mapped_column(String(60))
    recorded_by_ref: Mapped[str] = mapped_column(REF)
    void_at: Mapped[datetime | None]
    void_by_ref: Mapped[str | None] = mapped_column(REF)
    void_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
