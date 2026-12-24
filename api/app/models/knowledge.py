"""Sources, guides, approvals, translations and media (docs/ARCHITECTURE.md §5)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin, TimeMixin, VersionMixin

BLOCK_TYPES = ("step", "warning", "prohibition", "condition", "exception", "escalation", "note")
HAZARD_TYPES = frozenset({"warning", "prohibition", "escalation"})
RISKS = ("LOW", "MEDIUM", "HIGH")
VERSION_STATES = ("draft", "in_review", "published", "superseded", "withdrawn", "suspended")
TRANSLATION_STATES = ("draft", "bilingual_review", "hazard_check", "approved", "withdrawn")
MEDIA_KINDS = ("slides", "audio", "diagram")
MEDIA_STATES = (
    "building",
    "failed",
    "draft",
    "approved",
    "minor_revision_pending",
    "stale",
    "withdrawn",
)

REF = String(36)
CODES = ARRAY(String(64))


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _to(table: str, column: str, **kw: Any) -> ForeignKeyConstraint:
    """A composite key: PostgreSQL does not apply row-level security to foreign-key checks."""
    return ForeignKeyConstraint(
        ["tenant_id", column], [f"core.{table}.tenant_id", f"core.{table}.id"], **kw
    )


class Source(IdMixin, TenantMixin, TimeMixin, Base):
    """One revision of a client document. The bytes stay in object storage."""

    __tablename__ = "sources"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "sha256"),
        UniqueConstraint("tenant_id", "document_key", "revision"),
        _to("sources", "superseded_by"),
        CheckConstraint(_in("status", ("processing", "ready", "failed")), name="status"),
    )

    document_key: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int]
    title: Mapped[str] = mapped_column(String(300))
    language: Mapped[str] = mapped_column(String(8))
    filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(100))
    object_key: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(64))
    superseded_by: Mapped[uuid.UUID | None]
    #: Instruction-like, hidden or tiny text found while reading. A warning, not a barrier.
    findings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    created_by_ref: Mapped[str] = mapped_column(REF)


class SourcePage(TenantMixin, Base):
    __tablename__ = "source_pages"
    __table_args__ = (
        PrimaryKeyConstraint("source_id", "number"),
        _to("sources", "source_id", ondelete="CASCADE"),
    )

    source_id: Mapped[uuid.UUID]
    number: Mapped[int]
    text: Mapped[str] = mapped_column(Text)
    #: Where this page starts in the text of the whole document.
    position: Mapped[int]
    #: Lines as {s, e, box, conf, size}; boxes are fractions of the page.
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    ocr: Mapped[bool]
    confidence: Mapped[int | None]
    image_key: Mapped[str | None] = mapped_column(String(255))


class ExtractionRun(IdMixin, TenantMixin, Base):
    """Where a draft came from: the engine, model, prompt and exact input."""

    __tablename__ = "extraction_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("sources", "source_id"),
        CheckConstraint(_in("status", ("queued", "done", "failed")), name="status"),
        Index("ix_extraction_runs_source", "tenant_id", "source_id", "created_at"),
    )

    source_id: Mapped[uuid.UUID]
    requested_engine: Mapped[str] = mapped_column(String(16))
    engine: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(16))
    input_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(64))
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    created_by_ref: Mapped[str] = mapped_column(REF)
    created_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]


class Guide(IdMixin, TenantMixin, TimeMixin, Base):
    __tablename__ = "guides"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "key"),
        CheckConstraint("key ~ '^[a-z0-9][a-z0-9.-]{0,119}$'", name="key_format"),
    )

    key: Mapped[str] = mapped_column(String(120))
    #: A newer revision of the source exists and nobody has checked this guide against it yet.
    source_changed: Mapped[bool] = mapped_column(default=False)
    created_by_ref: Mapped[str] = mapped_column(REF)


class GuideVersion(IdMixin, TenantMixin, TimeMixin, VersionMixin, Base):
    __tablename__ = "guide_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "guide_id", "number"),
        _to("guides", "guide_id"),
        _to("guide_versions", "based_on_id"),
        _to("sources", "source_id"),
        _to("extraction_runs", "run_id"),
        CheckConstraint(_in("state", VERSION_STATES), name="state"),
        CheckConstraint(_in("risk", RISKS), name="risk"),
        CheckConstraint("cardinality(editor_refs) > 0", name="has_author"),
        CheckConstraint(
            "state NOT IN ('withdrawn', 'suspended') OR stop_reason IS NOT NULL",
            name="stop_has_reason",
        ),
        CheckConstraint("state = 'draft' OR content_hash IS NOT NULL", name="frozen_has_hash"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from", name="effective_order"
        ),
        Index(
            "uq_guide_versions_open",
            "tenant_id",
            "guide_id",
            unique=True,
            postgresql_where=text("state IN ('draft', 'in_review')"),
        ),
        Index("ix_guide_versions_state", "tenant_id", "state"),
    )

    guide_id: Mapped[uuid.UUID]
    number: Mapped[int]
    state: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(300))
    language: Mapped[str] = mapped_column(String(8))
    risk: Mapped[str] = mapped_column(String(8))
    escalation_route: Mapped[str | None] = mapped_column(String(300))
    #: Work roles that may read it. Empty means everyone in the organisation.
    audience: Mapped[list[str]] = mapped_column(CODES, default=list)
    task_ids: Mapped[list[str]] = mapped_column(CODES, default=list)
    situation_codes: Mapped[list[str]] = mapped_column(CODES, default=list)
    equipment_models: Mapped[list[str]] = mapped_column(CODES, default=list)
    asset_ids: Mapped[list[str]] = mapped_column(CODES, default=list)
    zone_ids: Mapped[list[str]] = mapped_column(CODES, default=list)
    workflow_states: Mapped[list[str]] = mapped_column(CODES, default=list)
    screen_ids: Mapped[list[str]] = mapped_column(CODES, default=list)
    source_id: Mapped[uuid.UUID | None]
    section: Mapped[str | None] = mapped_column(String(300))
    run_id: Mapped[uuid.UUID | None]
    based_on_id: Mapped[uuid.UUID | None]
    #: Everyone who edited it. None of them may approve or publish it.
    editor_refs: Mapped[list[str]] = mapped_column(ARRAY(REF))
    minor: Mapped[bool] = mapped_column(default=False)
    #: Goes up with each submission. Approvals count only in the round they were given in.
    round: Mapped[int] = mapped_column(default=0)
    hazard_check_required: Mapped[bool] = mapped_column(default=True)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    hazard_hash: Mapped[str | None] = mapped_column(String(64))
    effective_from: Mapped[datetime | None]
    effective_to: Mapped[datetime | None]
    published_at: Mapped[datetime | None]
    published_by_ref: Mapped[str | None] = mapped_column(REF)
    stopped_at: Mapped[datetime | None]
    stop_reason: Mapped[str | None] = mapped_column(String(500))


class GuideBlock(TenantMixin, Base):
    __tablename__ = "guide_blocks"
    __table_args__ = (
        PrimaryKeyConstraint("version_id", "key"),
        UniqueConstraint(
            "tenant_id", "version_id", "position", deferrable=True, initially="DEFERRED"
        ),
        _to("guide_versions", "version_id", ondelete="CASCADE"),
        _to("sources", "source_id"),
        CheckConstraint(_in("type", BLOCK_TYPES), name="type"),
        CheckConstraint(_in("origin", ("extracted", "edited", "written")), name="origin"),
        CheckConstraint("length(btrim(text)) > 0", name="has_text"),
        CheckConstraint(
            "(source_id IS NULL) = (page IS NULL) AND (page IS NULL) = (excerpt IS NULL)",
            name="citation_complete",
        ),
    )

    version_id: Mapped[uuid.UUID]
    #: Stays the same from version to version, so versions and translations line up.
    key: Mapped[uuid.UUID] = mapped_column(default=uuid.uuid4)
    position: Mapped[int]
    type: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(16))
    #: A note for the reviewer when the wording or its reading is doubtful.
    doubt: Mapped[str | None] = mapped_column(String(300))
    source_id: Mapped[uuid.UUID | None]
    page: Mapped[int | None]
    span_start: Mapped[int | None]
    span_end: Mapped[int | None]
    excerpt: Mapped[str | None] = mapped_column(Text)
    uncited_reason: Mapped[str | None] = mapped_column(String(300))


class Translation(IdMixin, TenantMixin, TimeMixin, VersionMixin, Base):
    __tablename__ = "translations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "version_id", "language", "revision"),
        _to("guide_versions", "version_id", ondelete="CASCADE"),
        CheckConstraint(_in("state", TRANSLATION_STATES), name="state"),
        CheckConstraint(_in("origin", ("person", "copied", "sample")), name="origin"),
        CheckConstraint("cardinality(translator_refs) > 0", name="has_translator"),
        CheckConstraint("state = 'draft' OR content_hash IS NOT NULL", name="frozen_has_hash"),
        CheckConstraint("state <> 'withdrawn' OR stop_reason IS NOT NULL", name="stop_has_reason"),
        Index(
            "uq_translations_open",
            "tenant_id",
            "version_id",
            "language",
            unique=True,
            postgresql_where=text("state IN ('draft', 'bilingual_review', 'hazard_check')"),
        ),
        Index(
            "uq_translations_approved",
            "tenant_id",
            "version_id",
            "language",
            unique=True,
            postgresql_where=text("state = 'approved'"),
        ),
    )

    version_id: Mapped[uuid.UUID]
    language: Mapped[str] = mapped_column(String(8))
    revision: Mapped[int] = mapped_column(default=1)
    state: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    escalation_route: Mapped[str | None] = mapped_column(String(300))
    origin: Mapped[str] = mapped_column(String(16))
    translator_refs: Mapped[list[str]] = mapped_column(ARRAY(REF))
    round: Mapped[int] = mapped_column(default=0)
    hazard_check_required: Mapped[bool] = mapped_column(default=True)
    #: Covers the source content hash too, so an approval is for one exact pair of texts.
    content_hash: Mapped[str | None] = mapped_column(String(64))
    hazard_hash: Mapped[str | None] = mapped_column(String(64))
    approved_at: Mapped[datetime | None]
    stop_reason: Mapped[str | None] = mapped_column(String(500))


class TranslationBlock(TenantMixin, Base):
    __tablename__ = "translation_blocks"
    __table_args__ = (
        PrimaryKeyConstraint("translation_id", "block_key"),
        _to("translations", "translation_id", ondelete="CASCADE"),
    )

    translation_id: Mapped[uuid.UUID]
    block_key: Mapped[uuid.UUID]
    text: Mapped[str] = mapped_column(Text)


class Approval(IdMixin, TenantMixin, Base):
    """One decision by one person on one exact text. Never changed or removed."""

    __tablename__ = "approvals"
    __table_args__ = (
        _to("guide_versions", "version_id"),
        _to("translations", "translation_id"),
        CheckConstraint(_in("kind", ("sme", "bilingual", "hazard")), name="kind"),
        CheckConstraint(_in("decision", ("approved", "returned")), name="decision"),
        CheckConstraint(
            "decision = 'approved' OR length(btrim(note)) > 0", name="return_has_reason"
        ),
        CheckConstraint(
            "(kind = 'sme' AND translation_id IS NULL) OR kind = 'hazard' "
            "OR (kind = 'bilingual' AND translation_id IS NOT NULL)",
            name="kind_fits",
        ),
        Index("ix_approvals_version", "tenant_id", "version_id", "translation_id"),
        Index(
            "uq_approvals_one_per_kind",
            "tenant_id",
            "version_id",
            text("coalesce(translation_id, version_id)"),
            "round",
            "kind",
            unique=True,
        ),
    )

    version_id: Mapped[uuid.UUID]
    translation_id: Mapped[uuid.UUID | None]
    round: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    decision: Mapped[str] = mapped_column(String(16))
    language: Mapped[str] = mapped_column(String(8))
    content_hash: Mapped[str] = mapped_column(String(64))
    hazard_hash: Mapped[str] = mapped_column(String(64))
    actor_ref: Mapped[str] = mapped_column(REF)
    note: Mapped[str | None] = mapped_column(String(1000))
    at: Mapped[datetime]


class GuideComment(IdMixin, TenantMixin, Base):
    __tablename__ = "guide_comments"
    __table_args__ = (
        _to("guide_versions", "version_id", ondelete="CASCADE"),
        Index("ix_guide_comments_version", "tenant_id", "version_id", "created_at"),
        CheckConstraint("length(btrim(body)) > 0", name="has_text"),
    )

    version_id: Mapped[uuid.UUID]
    block_key: Mapped[uuid.UUID | None]
    language: Mapped[str] = mapped_column(String(8))
    body: Mapped[str] = mapped_column(String(2000))
    actor_ref: Mapped[str] = mapped_column(REF)
    created_at: Mapped[datetime]
    resolved_at: Mapped[datetime | None]
    resolved_by_ref: Mapped[str | None] = mapped_column(REF)


RIGHTS_KINDS = ("licence", "voice_release", "own_work")


class RightsRecord(IdMixin, TenantMixin, TimeMixin, VersionMixin, Base):
    """Permission to use a voice, photo, template or drawing."""

    # A voice release is a person's own permission to use their voice.

    __tablename__ = "rights_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint(_in("kind", RIGHTS_KINDS), name="kind"),
    )

    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(16), server_default="licence")
    holder: Mapped[str] = mapped_column(String(200))
    licence: Mapped[str] = mapped_column(String(500))
    expires_at: Mapped[datetime | None]
    #: The last warning that went out, in days before the end. A new date starts again.
    alerted_days: Mapped[int | None]
    created_by_ref: Mapped[str] = mapped_column(REF)


class SlideTemplate(IdMixin, TenantMixin, Base):
    __tablename__ = "slide_templates"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "sha256"),
    )

    name: Mapped[str] = mapped_column(String(200))
    object_key: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    created_by_ref: Mapped[str] = mapped_column(REF)
    created_at: Mapped[datetime]


class MediaAsset(IdMixin, TenantMixin, TimeMixin, VersionMixin, Base):
    __tablename__ = "media_assets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("guides", "guide_id"),
        _to("guide_versions", "version_id"),
        _to("guide_versions", "plays_with_id"),
        _to("translations", "translation_id"),
        _to("rights_records", "rights_id"),
        _to("slide_templates", "template_id"),
        CheckConstraint(_in("kind", MEDIA_KINDS), name="kind"),
        CheckConstraint(_in("state", MEDIA_STATES), name="state"),
        CheckConstraint("approved_by_ref <> created_by_ref", name="not_self_approved"),
        CheckConstraint("checked_by_ref <> created_by_ref", name="not_self_checked"),
        CheckConstraint(
            "state NOT IN ('approved', 'minor_revision_pending') OR (approved_by_ref IS NOT NULL "
            "AND object_key IS NOT NULL AND (kind <> 'audio' OR checked_by_ref IS NOT NULL))",
            name="approved_is_complete",
        ),
        Index("ix_media_assets_guide", "tenant_id", "guide_id", "language", "state"),
    )

    guide_id: Mapped[uuid.UUID]
    #: The exact version and text it was made from. Never changes.
    version_id: Mapped[uuid.UUID]
    translation_id: Mapped[uuid.UUID | None]
    text_hash: Mapped[str] = mapped_column(String(64))
    #: The version it is delivered with. Moves forward only for minor revisions.
    plays_with_id: Mapped[uuid.UUID]
    language: Mapped[str] = mapped_column(String(8))
    kind: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(300))
    state: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str | None] = mapped_column(String(64))
    rights_id: Mapped[uuid.UUID]
    template_id: Mapped[uuid.UUID | None]
    object_key: Mapped[str | None] = mapped_column(String(255))
    sha256: Mapped[str | None] = mapped_column(String(64))
    size: Mapped[int | None] = mapped_column(BigInteger)
    media_type: Mapped[str | None] = mapped_column(String(100))
    #: Diagram labels as {x, y, text, block_key}; x and y are fractions of the picture.
    labels: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    created_by_ref: Mapped[str] = mapped_column(REF)
    checked_by_ref: Mapped[str | None] = mapped_column(REF)
    checked_at: Mapped[datetime | None]
    approved_by_ref: Mapped[str | None] = mapped_column(REF)
    approved_at: Mapped[datetime | None]


class GuideDependent(IdMixin, TenantMixin, Base):
    """Something elsewhere that uses a guide: a course, an exported package or a host app.

    Phases 3 and 4 add the rows. Impact lists and withdrawal already read and mark them.
    """

    __tablename__ = "guide_dependents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "guide_id", "kind", "ref"),
        _to("guides", "guide_id"),
        _to("guide_versions", "version_id"),
        CheckConstraint(_in("kind", ("course", "package", "host")), name="kind"),
        CheckConstraint(_in("state", ("active", "withdrawn_content")), name="state"),
    )

    guide_id: Mapped[uuid.UUID]
    #: Set when the dependent holds a fixed copy of one version, as a package does.
    version_id: Mapped[uuid.UUID | None]
    kind: Mapped[str] = mapped_column(String(16))
    ref: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(300))
    state: Mapped[str] = mapped_column(String(24), default="active")
    created_at: Mapped[datetime]
