"""Requests about personal data, consent, legal holds and what is deleted when."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Index,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TenantMixin, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

REQUESTS = ("access", "correction", "erasure")
REQUEST_STATES = ("open", "approved", "refused", "withdrawn", "done")
#: How somebody checked that the person who agreed is a parent or guardian.
METHODS = ("signed_form", "in_person", "video_call", "government_id")
CATEGORIES = ("events", "security", "usage", "people", "complaints", "enquiries")


class PrivacyRequest(Keyed, TimeMixin, Base):
    """What a person asked for about their own data, and what was answered."""

    __tablename__ = "privacy_requests"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("users", "user_id"),
        CheckConstraint(_in("kind", REQUESTS), name="kind"),
        CheckConstraint(_in("state", REQUEST_STATES), name="state"),
        CheckConstraint("state <> 'refused' OR reason <> ''", name="refusal_has_reason"),
        # An erasure cannot be undone, so two people take part, and never the person alone.
        CheckConstraint(
            "kind <> 'erasure' OR decided_by_ref IS NULL"
            " OR (decided_by_ref <> asked_by_ref AND decided_by_ref <> subject_ref)",
            name="second_person",
        ),
        CheckConstraint(
            "kind <> 'erasure' OR state NOT IN ('approved', 'done') OR decided_by_ref IS NOT NULL",
            name="erasure_was_decided",
        ),
        Index(
            "uq_privacy_requests_running", "tenant_id", "user_id", "kind", unique=True,
            postgresql_where=text("state IN ('open', 'approved')"),
        ),
        Index("ix_privacy_requests_user", "tenant_id", "user_id"),
    )  # fmt: skip

    user_id: Mapped[uuid.UUID]
    subject_ref: Mapped[str] = mapped_column(REF)
    kind: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(Text)
    asked_by_ref: Mapped[str] = mapped_column(REF)
    answer_by: Mapped[date]
    decided_by_ref: Mapped[str | None] = mapped_column(REF)
    decided_at: Mapped[datetime | None]
    #: Sent to the person when the answer is no.
    reason: Mapped[str] = mapped_column(Text)
    finished_at: Mapped[datetime | None]
    #: The file of an access request, until it expires.
    object_key: Mapped[str | None] = mapped_column(String(300))
    size: Mapped[int | None]
    expires_at: Mapped[datetime | None]


class LegalHold(Keyed, Base):
    """Nothing about this person, or about anybody here, may be deleted while it lasts."""

    __tablename__ = "legal_holds"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("users", "user_id"),
        CheckConstraint("(lifted_at IS NULL) = (lifted_by_ref IS NULL)", name="lifted"),
        Index("ix_legal_holds_open", "tenant_id", postgresql_where=text("lifted_at IS NULL")),
    )

    #: Empty: the whole organisation.
    user_id: Mapped[uuid.UUID | None]
    reason: Mapped[str] = mapped_column(Text)
    by_ref: Mapped[str] = mapped_column(REF)
    created_at: Mapped[datetime]
    lifted_at: Mapped[datetime | None]
    lifted_by_ref: Mapped[str | None] = mapped_column(REF)


class ConsentNotice(Keyed, Base):
    """What a parent agrees to. New words make a new version; earlier consents keep theirs."""

    __tablename__ = "consent_notices"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "version"),
    )

    version: Mapped[int]
    language: Mapped[str] = mapped_column(String(8))
    text: Mapped[str] = mapped_column(Text)
    by_ref: Mapped[str] = mapped_column(REF)
    created_at: Mapped[datetime]


class Consent(Keyed, Base):
    """One purpose, agreed to by or for one person. Taking it back keeps the row."""

    __tablename__ = "consents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("users", "user_id"),
        _to("consent_notices", "notice_id"),
        CheckConstraint("purpose IN ('parental', 'leaderboard')", name="purpose"),
        CheckConstraint(
            "purpose <> 'parental' OR (notice_id IS NOT NULL AND method IS NOT NULL)",
            name="parental_is_verified",
        ),
        CheckConstraint(f"method IS NULL OR {_in('method', METHODS)}", name="method"),
        Index(
            "uq_consents_open", "tenant_id", "user_id", "purpose", unique=True,
            postgresql_where=text("withdrawn_at IS NULL"),
        ),
        Index("ix_consents_user", "tenant_id", "user_id"),
    )  # fmt: skip

    user_id: Mapped[uuid.UUID]
    purpose: Mapped[str] = mapped_column(String(16))
    notice_id: Mapped[uuid.UUID | None]
    method: Mapped[str | None] = mapped_column(String(16))
    #: Where the proof is kept, for example the number of a form.
    evidence: Mapped[str] = mapped_column(String(200))
    by_ref: Mapped[str] = mapped_column(REF)
    given_at: Mapped[datetime]
    withdrawn_at: Mapped[datetime | None]
    withdrawn_by_ref: Mapped[str | None] = mapped_column(REF)


class RetentionSetting(TenantMixin, TimeMixin, VersionMixin, Base):
    """A period that differs from the default. Without a row, the default counts."""

    __tablename__ = "retention_settings"
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "category"),
        CheckConstraint(_in("category", CATEGORIES), name="category"),
    )

    category: Mapped[str] = mapped_column(String(16))
    years: Mapped[int]


class Purge(Keyed, Base):
    """A dry run, and the deletion that follows once a second person agreed."""

    __tablename__ = "purges"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint(_in("category", CATEGORIES), name="category"),
        CheckConstraint(
            "approved_by_ref IS NULL OR approved_by_ref <> planned_by_ref", name="second_person"
        ),
        CheckConstraint(
            "finished_at IS NULL OR approved_by_ref IS NOT NULL", name="was_approved"
        ),
        Index("ix_purges_category", "tenant_id", "category", text("created_at DESC")),
    )  # fmt: skip

    category: Mapped[str] = mapped_column(String(16))
    years: Mapped[int]
    #: Only what is older than this goes, also when the approval comes later.
    before: Mapped[datetime]
    counts: Mapped[dict[str, int]] = mapped_column(JSONB)
    planned_by_ref: Mapped[str] = mapped_column(REF)
    created_at: Mapped[datetime]
    approved_by_ref: Mapped[str | None] = mapped_column(REF)
    approved_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
