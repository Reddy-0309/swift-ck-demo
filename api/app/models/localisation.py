"""String tables, the glossary, cultural checks and voice-over."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Index, PrimaryKeyConstraint, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TenantMixin, TimeMixin, VersionMixin
from app.models.knowledge import CODES, REF, _in, _to

TABLE_KINDS = ("course", "captions", "manual")
#: "Not started" is a string without a row.
STRING_STATES = ("in_progress", "in_review", "approved", "outdated")
VOICE_STATES = ("queued", "recorded", "checked", "rejected")


class GlossaryTerm(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "glossary_terms"
    __table_args__ = (
        UniqueConstraint("tenant_id", "source_language", "language", "term"),
        CheckConstraint("NOT locked OR locked_by_ref IS NOT NULL", name="locked_by_someone"),
        CheckConstraint("locked_by_ref IS DISTINCT FROM created_by_ref", name="not_self_locked"),
    )

    source_language: Mapped[str] = mapped_column(String(8))
    language: Mapped[str] = mapped_column(String(8))
    term: Mapped[str] = mapped_column(String(200))
    translation: Mapped[str] = mapped_column(String(200))
    note: Mapped[str] = mapped_column(String(500))
    #: Only a locked term stops an approval, and nobody can change it while it is locked.
    locked: Mapped[bool] = mapped_column(default=False)
    locked_by_ref: Mapped[str | None] = mapped_column(REF)
    #: Whoever wrote the present wording.
    created_by_ref: Mapped[str] = mapped_column(REF)


class StringTable(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "string_tables"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("courses", "course_id"),
        _to("videos", "video_id"),
        CheckConstraint(_in("kind", TABLE_KINDS), name="kind"),
        CheckConstraint(
            "(kind = 'course') = (course_id IS NOT NULL)"
            " AND (kind = 'captions') = (video_id IS NOT NULL)",
            name="source",
        ),
    )

    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(16))
    source_language: Mapped[str] = mapped_column(String(8))
    languages: Mapped[list[str]] = mapped_column(CODES)
    course_id: Mapped[uuid.UUID | None]
    video_id: Mapped[uuid.UUID | None]
    created_by_ref: Mapped[str] = mapped_column(REF)


class StringEntry(Keyed, Base):
    __tablename__ = "string_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "table_id", "key", deferrable=True, initially="DEFERRED"),
        _to("string_tables", "table_id", ondelete="CASCADE"),
    )

    table_id: Mapped[uuid.UUID]
    key: Mapped[str] = mapped_column(String(200))
    position: Mapped[int]
    context: Mapped[str] = mapped_column(String(300))
    text: Mapped[str] = mapped_column(Text)
    #: A warning or prohibition. The listening check asks about it separately.
    hazard: Mapped[bool]


class StringTranslation(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "string_translations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "entry_id", "language"),
        _to("string_entries", "entry_id", ondelete="CASCADE"),
        CheckConstraint(_in("state", STRING_STATES), name="state"),
        CheckConstraint(
            "state <> 'approved' OR (reviewed_by_ref IS NOT NULL"
            " AND NOT (reviewed_by_ref = ANY (translator_refs)))",
            name="not_self_approved",
        ),
    )

    entry_id: Mapped[uuid.UUID]
    language: Mapped[str] = mapped_column(String(8))
    text: Mapped[str] = mapped_column(Text)
    #: The words that were translated. When the source moves on, this shows what changed.
    source_text: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(String(1000), default="")
    translator_refs: Mapped[list[str]] = mapped_column(ARRAY(REF))
    reviewed_by_ref: Mapped[str | None] = mapped_column(REF)
    reviewed_at: Mapped[datetime | None]


class TableOutput(TenantMixin, Base):
    """The course that holds one language of a course table."""

    __tablename__ = "table_outputs"
    __table_args__ = (
        PrimaryKeyConstraint("table_id", "language"),
        _to("string_tables", "table_id", ondelete="CASCADE"),
        _to("courses", "course_id"),
    )

    table_id: Mapped[uuid.UUID]
    language: Mapped[str] = mapped_column(String(8))
    course_id: Mapped[uuid.UUID]
    #: Step of the original to step here, so that learners keep their progress. And its banks.
    step_keys: Mapped[dict[str, Any]] = mapped_column(JSONB)
    bank_ids: Mapped[dict[str, Any]] = mapped_column(JSONB)
    applied_at: Mapped[datetime]


class CultureCheck(TenantMixin, Base):
    __tablename__ = "culture_checks"
    __table_args__ = (
        PrimaryKeyConstraint("table_id", "language", "code"),
        _to("string_tables", "table_id", ondelete="CASCADE"),
        CheckConstraint(_in("state", ("ok", "issue")), name="state"),
        CheckConstraint("state <> 'issue' OR note <> ''", name="issue_is_described"),
    )

    table_id: Mapped[uuid.UUID]
    language: Mapped[str] = mapped_column(String(8))
    code: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(String(1000))
    by_ref: Mapped[str] = mapped_column(REF)
    at: Mapped[datetime]


class VoiceItem(Keyed, TimeMixin, VersionMixin, Base):
    """One approved string to be spoken. A new wording needs a new recording."""

    __tablename__ = "voice_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("string_translations", "translation_id", ondelete="CASCADE"),
        _to("uploads", "upload_id"),
        _to("rights_records", "rights_id"),
        CheckConstraint(_in("state", VOICE_STATES), name="state"),
        CheckConstraint(
            "(state = 'queued') = (upload_id IS NULL) AND (upload_id IS NULL) ="
            " (recorded_by_ref IS NULL)",
            name="recorded",
        ),
        CheckConstraint(
            "state <> 'checked' OR (checked_by_ref IS NOT NULL"
            " AND checked_by_ref <> recorded_by_ref)",
            name="not_self_checked",
        ),
        Index("ix_voice_items_translation", "tenant_id", "translation_id"),
    )

    translation_id: Mapped[uuid.UUID]
    text: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16))
    #: Who speaks, or the name of the synthetic voice.
    voice: Mapped[str] = mapped_column(String(200), default="")
    synthetic: Mapped[bool] = mapped_column(default=False)
    upload_id: Mapped[uuid.UUID | None]
    #: The speaker's release, or the licence of the synthetic voice.
    rights_id: Mapped[uuid.UUID | None]
    #: What the listener confirmed, one by one.
    heard: Mapped[list[str]] = mapped_column(ARRAY(Text))
    note: Mapped[str] = mapped_column(String(1000), default="")
    recorded_by_ref: Mapped[str | None] = mapped_column(REF)
    checked_by_ref: Mapped[str | None] = mapped_column(REF)
