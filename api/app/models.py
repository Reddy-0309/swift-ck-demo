"""Persistent domain model.

Identifiers are UUID strings so the same schema runs on PostgreSQL and SQLite.
Published knowledge and approved language variants are immutable; the
``before_flush`` guard at the bottom of this module enforces it for every code path.
"""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    event,
    inspect,
)
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from app.core.db import Base


def new_id() -> str:
    return str(uuid.uuid4())


_CLOCK: dict[str, timedelta] = {"offset": timedelta(0)}


def utcnow() -> datetime:
    """Current UTC time. The seeder shifts the clock to build a realistic history; the offset
    is zero in normal operation."""
    return datetime.now(UTC) + _CLOCK["offset"]


def set_clock_offset(offset: timedelta) -> None:
    _CLOCK["offset"] = offset


def _enum(cls: type[enum.Enum]) -> Enum:
    return Enum(
        cls,
        native_enum=False,
        length=32,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
    )


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class TZDateTime(TypeDecorator):
    """Timezone-aware UTC datetimes that round-trip on SQLite as well as PostgreSQL."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, _dialect: Any) -> datetime | None:
        return as_utc(value)

    def process_result_value(self, value: datetime | None, _dialect: Any) -> datetime | None:
        return as_utc(value)


# --------------------------------------------------------------------------- enums


class VersionState(enum.StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    PUBLISHED = "published"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"
    SUSPENDED = "suspended"


IMMUTABLE_VERSION_STATES = {
    VersionState.PUBLISHED,
    VersionState.SUPERSEDED,
    VersionState.WITHDRAWN,
    VersionState.SUSPENDED,
}


class RiskClass(enum.StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class DistributionClass(enum.StrEnum):
    GENERAL = "general"
    RESTRICTED = "restricted"


class VariantState(enum.StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    WITHDRAWN = "withdrawn"


class BlockType(enum.StrEnum):
    STEP = "step"
    WARNING = "warning"
    PROHIBITION = "prohibition"
    CONDITION = "condition"
    EXCEPTION = "exception"
    ESCALATION = "escalation"
    NOTE = "note"


HAZARD_BLOCK_TYPES = {BlockType.WARNING, BlockType.PROHIBITION, BlockType.ESCALATION}


class MediaType(enum.StrEnum):
    SLIDE = "slide"
    NARRATION = "narration"
    SOURCE_FIGURE = "source_figure"
    ANNOTATED_DIAGRAM = "annotated_diagram"


class MediaState(enum.StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"


class SourceStatus(enum.StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"


class AttemptMode(enum.StrEnum):
    ASSISTED = "assisted"
    INDEPENDENT = "independent"


class ContextKind(enum.StrEnum):
    ROLE = "role"
    TASK = "task"
    ASSET = "asset"
    EQUIPMENT_MODEL = "equipment_model"
    SITUATION = "situation"
    WORKFLOW_STATE = "workflow_state"
    SCREEN = "screen"


# --------------------------------------------------------------------------- identity


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("tenant_id", "username"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    username: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(128))
    password_hash: Mapped[str] = mapped_column(String(128))
    roles: Mapped[list[str]] = mapped_column(JSON, default=list)
    work_role: Mapped[str | None] = mapped_column(String(64), nullable=True)
    email: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    external_id: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


class ContextCode(Base):
    """Catalogue of task, role, asset and other context identifiers for a tenant."""

    __tablename__ = "context_codes"
    __table_args__ = (UniqueConstraint("tenant_id", "kind", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[ContextKind] = mapped_column(_enum(ContextKind))
    code: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)


# --------------------------------------------------------------------------- sources


class SourceDocument(Base):
    __tablename__ = "source_documents"
    __table_args__ = (UniqueConstraint("tenant_id", "document_key", "revision"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    document_key: Mapped[str] = mapped_column(String(128), index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(300))
    filename: Mapped[str] = mapped_column(String(300))
    media_type: Mapped[str] = mapped_column(String(100))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    storage_path: Mapped[str] = mapped_column(String(500))
    language: Mapped[str] = mapped_column(String(8), default="en")
    rights_cleared: Mapped[bool] = mapped_column(Boolean, default=False)
    rights_note: Mapped[str] = mapped_column(Text, default="")
    synthetic: Mapped[bool] = mapped_column(Boolean, default=True)
    text: Mapped[str] = mapped_column(Text)
    sections: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    metadata_fields: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[SourceStatus] = mapped_column(_enum(SourceStatus), default=SourceStatus.ACTIVE)
    superseded_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("source_documents.id"), nullable=True
    )
    uploaded_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


# --------------------------------------------------------------------------- knowledge


class KnowledgeObject(Base):
    __tablename__ = "knowledge_objects"
    __table_args__ = (UniqueConstraint("tenant_id", "object_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    object_key: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(300))
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)

    versions: Mapped[list[ObjectVersion]] = relationship(
        back_populates="knowledge_object", order_by="ObjectVersion.version"
    )


class ObjectVersion(Base):
    __tablename__ = "object_versions"
    __table_args__ = (UniqueConstraint("object_id", "version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    object_id: Mapped[str] = mapped_column(ForeignKey("knowledge_objects.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    state: Mapped[VersionState] = mapped_column(
        _enum(VersionState), default=VersionState.DRAFT, index=True
    )
    risk_class: Mapped[RiskClass | None] = mapped_column(_enum(RiskClass), nullable=True)
    distribution_class: Mapped[DistributionClass | None] = mapped_column(
        _enum(DistributionClass), nullable=True
    )
    applicability: Mapped[dict[str, list[str]]] = mapped_column(JSON, default=dict)
    source_document_id: Mapped[str | None] = mapped_column(
        ForeignKey("source_documents.id"), nullable=True
    )
    source_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(100), default="manual")
    change_reason: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    approver_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    effective_from: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    effective_to: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    superseded_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("object_versions.id"), nullable=True
    )
    withdrawn_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    withdrawn_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    state_reason: Mapped[str] = mapped_column(Text, default="")
    review_started_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)

    knowledge_object: Mapped[KnowledgeObject] = relationship(back_populates="versions")
    variants: Mapped[list[LanguageVariant]] = relationship(
        back_populates="object_version", cascade="all, delete-orphan"
    )
    source_document: Mapped[SourceDocument | None] = relationship()

    @property
    def effective_risk(self) -> RiskClass:
        """Unclassified or disputed content is treated as HIGH."""
        return self.risk_class or RiskClass.HIGH

    def variant(self, language: str) -> LanguageVariant | None:
        return next((v for v in self.variants if v.language == language), None)

    @property
    def source_variant(self) -> LanguageVariant | None:
        return next((v for v in self.variants if v.is_source), None)


class LanguageVariant(Base):
    __tablename__ = "language_variants"
    __table_args__ = (UniqueConstraint("version_id", "language"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    version_id: Mapped[str] = mapped_column(ForeignKey("object_versions.id"), index=True)
    language: Mapped[str] = mapped_column(String(8))
    is_source: Mapped[bool] = mapped_column(Boolean, default=False)
    title: Mapped[str] = mapped_column(String(300))
    blocks: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    state: Mapped[VariantState] = mapped_column(_enum(VariantState), default=VariantState.DRAFT)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    drafted_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    drafted_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    hazard_checker_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    hazard_checked_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    review_notes: Mapped[str] = mapped_column(Text, default="")

    object_version: Mapped[ObjectVersion] = relationship(back_populates="variants")

    @property
    def has_hazard_text(self) -> bool:
        return any(b.get("type") in {t.value for t in HAZARD_BLOCK_TYPES} for b in self.blocks)


# --------------------------------------------------------------------------- media


class MediaAsset(Base):
    """C4 asset/media reference plus the stored rendition."""

    __tablename__ = "media_assets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    version_id: Mapped[str] = mapped_column(ForeignKey("object_versions.id"), index=True)
    language_variant_id: Mapped[str | None] = mapped_column(
        ForeignKey("language_variants.id"), nullable=True
    )
    media_type: Mapped[MediaType] = mapped_column(_enum(MediaType))
    title: Mapped[str] = mapped_column(String(300))
    object_version_hash: Mapped[str] = mapped_column(String(64))
    language_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rights_id: Mapped[str] = mapped_column(String(128))
    license_note: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[MediaState] = mapped_column(_enum(MediaState), default=MediaState.DRAFT)
    stale: Mapped[bool] = mapped_column(Boolean, default=False)
    stale_reason: Mapped[str] = mapped_column(Text, default="")
    storage_path: Mapped[str] = mapped_column(String(500))
    mime_type: Mapped[str] = mapped_column(String(100))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    script_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    annotations: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    verification: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    source_figure_id: Mapped[str | None] = mapped_column(
        ForeignKey("media_assets.id"), nullable=True
    )
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)


# --------------------------------------------------------------------------- practice


class Scenario(Base):
    __tablename__ = "scenarios"
    __table_args__ = (UniqueConstraint("tenant_id", "scenario_key", "version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    scenario_key: Mapped[str] = mapped_column(String(128))
    version: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(300))
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    linked_object_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    synthetic: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


class ScenarioAttempt(Base):
    __tablename__ = "scenario_attempts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    scenario_id: Mapped[str] = mapped_column(ForeignKey("scenarios.id"), index=True)
    scenario_version: Mapped[int] = mapped_column(Integer)
    variant: Mapped[str] = mapped_column(String(32))
    mode: Mapped[AttemptMode] = mapped_column(_enum(AttemptMode))
    actor: Mapped[str] = mapped_column(String(64), index=True)
    choice_id: Mapped[str] = mapped_column(String(64))
    rule_results: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    correct: Mapped[bool] = mapped_column(Boolean)
    hints_used: Mapped[int] = mapped_column(Integer, default=0)
    knowledge_object_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)

    rule_rows: Mapped[list[ScenarioRuleResult]] = relationship(cascade="all, delete-orphan")


class ScenarioRuleResult(Base):
    """One row per rule per attempt, so rule-level accuracy is a plain SQL aggregate."""

    __tablename__ = "scenario_rule_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("scenario_attempts.id"), index=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    scenario_key: Mapped[str] = mapped_column(String(128))
    scenario_version: Mapped[int] = mapped_column(Integer)
    mode: Mapped[AttemptMode] = mapped_column(_enum(AttemptMode))
    rule_id: Mapped[str] = mapped_column(String(64))
    met: Mapped[bool] = mapped_column(Boolean)


# --------------------------------------------------------------------------- analytics


class AnalyticsEvent(Base):
    """C5 analytics event. ``event_id`` is the deduplication key."""

    __tablename__ = "analytics_events"
    __table_args__ = (UniqueConstraint("tenant_id", "event_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    event_id: Mapped[str] = mapped_column(String(64))
    event_name: Mapped[str] = mapped_column(String(64), index=True)
    schema_version: Mapped[str] = mapped_column(String(16))
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    actor: Mapped[str] = mapped_column(String(64), index=True)
    occurred_at: Mapped[datetime] = mapped_column(TZDateTime(), index=True)
    received_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    context: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    media_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    detail: Mapped[str | None] = mapped_column(String(64), nullable=True)
    object_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    object_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    channel: Mapped[str] = mapped_column(String(32))
    synthetic: Mapped[bool] = mapped_column(Boolean, default=True)


# --------------------------------------------------------------------------- audit


class AuditEntry(Base):
    """Append-only governance log. Updates and deletes are refused at flush time."""

    __tablename__ = "audit_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, index=True)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_name: Mapped[str] = mapped_column(String(128), default="system")
    action: Mapped[str] = mapped_column(String(64), index=True)
    entity_type: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[str] = mapped_column(String(36), index=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


# --------------------------------------------------------------------------- packages


class KnowledgePackage(Base):
    __tablename__ = "knowledge_packages"
    __table_args__ = (UniqueConstraint("tenant_id", "package_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    package_version: Mapped[int] = mapped_column(Integer)
    generated_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    generated_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_path: Mapped[str] = mapped_column(String(500))
    object_count: Mapped[int] = mapped_column(Integer)


# --------------------------------------------------------------------------- organisations


class OrgKind(enum.StrEnum):
    SWIFT = "swift"
    CLIENT = "client"


class Organisation(Base):
    """Swift itself or one of its client organisations. ``key`` is the tenant id used on every
    other table, so a client's data is always one filter away from being isolated."""

    __tablename__ = "organisations"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    short_name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[OrgKind] = mapped_column(_enum(OrgKind), default=OrgKind.CLIENT)
    industry: Mapped[str] = mapped_column(String(200), default="")
    location: Mapped[str] = mapped_column(String(200), default="")
    sponsor: Mapped[str] = mapped_column(String(200), default="")
    workforce: Mapped[int] = mapped_column(Integer, default=0)
    delivery_model: Mapped[str] = mapped_column(String(1), default="A")
    maturity: Mapped[str] = mapped_column(String(16), default="knowledge")
    delivery_note: Mapped[str] = mapped_column(Text, default="")
    colour: Mapped[str] = mapped_column(String(16), default="#2457a6")
    logo: Mapped[str | None] = mapped_column(Text, nullable=True)  # small image as a data URI
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # reminders and the like
    languages: Mapped[list[str]] = mapped_column(JSON, default=list)
    document_prefixes: Mapped[list[str]] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    synthetic: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


class Programme(Base):
    """An e-learning programme Swift builds for a client; knowledge objects hang off its
    modules so every approved procedure is delivered inside the course that teaches it."""

    __tablename__ = "programmes"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    code: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str] = mapped_column(Text, default="")
    lms_note: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)

    modules: Mapped[list[ProgrammeModule]] = relationship(
        back_populates="programme", order_by="ProgrammeModule.ordinal", cascade="all, delete-orphan"
    )


class ProgrammeModule(Base):
    __tablename__ = "programme_modules"
    __table_args__ = (UniqueConstraint("programme_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    programme_id: Mapped[str] = mapped_column(ForeignKey("programmes.id"), index=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    code: Mapped[str] = mapped_column(String(64))
    ordinal: Mapped[int] = mapped_column(Integer, default=0)
    titles: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    minutes: Mapped[int] = mapped_column(Integer, default=15)
    format: Mapped[str] = mapped_column(String(64), default="Interactive lesson")
    object_keys: Mapped[list[str]] = mapped_column(JSON, default=list)
    task_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    scenario_keys: Mapped[list[str]] = mapped_column(JSON, default=list)

    programme: Mapped[Programme] = relationship(back_populates="modules")


# --------------------------------------------------------------------------- hosts (Stage B/C)


class Host(Base):
    """A client application that embeds Swift knowledge (a Model A package, a Model B API
    or both). Its API key and signing secret never reach a browser."""

    __tablename__ = "hosts"
    __table_args__ = (UniqueConstraint("tenant_id", "host_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    host_key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(32), default="bank_help")
    delivery_model: Mapped[str] = mapped_column(String(1), default="A")
    key_prefix: Mapped[str] = mapped_column(String(24), index=True)
    key_hash: Mapped[str] = mapped_column(String(64))
    signing_secret: Mapped[str] = mapped_column(String(128))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)


class HostDeployment(Base):
    """What a host reports it is running, and how that compares with the latest package."""

    __tablename__ = "host_deployments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    host_id: Mapped[str] = mapped_column(ForeignKey("hosts.id"), index=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    package_version: Mapped[int] = mapped_column(Integer)
    package_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24))
    withdrawn_in_use: Mapped[list[str]] = mapped_column(JSON, default=list)
    reported_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, index=True)


class StorageBlob(Base):
    """Content-addressed file storage in the database (``SCK_STORAGE_BACKEND=db``)."""

    __tablename__ = "storage_blobs"

    path: Mapped[str] = mapped_column(String(500), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    size_bytes: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


# --------------------------------------------------------------------------- learning (LMS)


class LmsCourseStatus(enum.StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class LmsItemKind(enum.StrEnum):
    PACKAGE = "package"  # SCORM 1.2 / 2004, xAPI or cmi5 content hosted from an uploaded zip
    LESSON = "lesson"  # native: text, lists, callouts, embedded media
    QUIZ = "quiz"  # native: graded questions
    LINK = "link"  # external web page, video or document
    VIDEO = "video"  # a video file hosted here


class LmsPackage(Base):
    """An uploaded e-learning package. The zip is kept whole in storage and served file by file."""

    __tablename__ = "lms_packages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    standard: Mapped[str] = mapped_column(String(16))  # scorm12 | scorm2004 | xapi | cmi5
    title: Mapped[str] = mapped_column(String(300))
    launch_path: Mapped[str] = mapped_column(String(500))
    blob_path: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    file_count: Mapped[int] = mapped_column(Integer)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    uploaded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


class LmsCourse(Base):
    __tablename__ = "lms_courses"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    code: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(100), default="")
    status: Mapped[LmsCourseStatus] = mapped_column(
        _enum(LmsCourseStatus), default=LmsCourseStatus.DRAFT
    )
    pass_mark: Mapped[int] = mapped_column(Integer, default=80)
    certificate: Mapped[bool] = mapped_column(Boolean, default=True)
    sequential: Mapped[bool] = mapped_column(Boolean, default=False)
    self_enrol: Mapped[bool] = mapped_column(Boolean, default=False)
    prerequisite_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    valid_months: Mapped[int | None] = mapped_column(Integer, nullable=True)  # certificate life
    programme_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)

    items: Mapped[list[LmsItem]] = relationship(
        back_populates="course", order_by="LmsItem.ordinal", cascade="all, delete-orphan"
    )


class LmsItem(Base):
    """One step of a course. ``config`` holds what the kind needs (blocks, questions, url)."""

    __tablename__ = "lms_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_id: Mapped[str] = mapped_column(ForeignKey("lms_courses.id"), index=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    ordinal: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[LmsItemKind] = mapped_column(_enum(LmsItemKind))
    title: Mapped[str] = mapped_column(String(300))
    minutes: Mapped[int] = mapped_column(Integer, default=10)
    required: Mapped[bool] = mapped_column(Boolean, default=True)
    package_id: Mapped[str | None] = mapped_column(ForeignKey("lms_packages.id"), nullable=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # Links to the approved on-the-job guides that back this step.
    task_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    object_keys: Mapped[list[str]] = mapped_column(JSON, default=list)

    course: Mapped[LmsCourse] = relationship(back_populates="items")


class LmsAssignment(Base):
    """A standing rule: everyone matching the audience is enrolled, now and as people join."""

    __tablename__ = "lms_assignments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("lms_courses.id"), index=True)
    audience: Mapped[str] = mapped_column(String(16))  # all | role | group
    value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    due_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    path_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


class LmsEnrolment(Base):
    __tablename__ = "lms_enrolments"
    __table_args__ = (UniqueConstraint("course_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("lms_courses.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    source: Mapped[str] = mapped_column(String(16), default="manual")  # manual | rule | self
    preview: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="not_started")
    progress: Mapped[int] = mapped_column(Integer, default=0)  # percent of required steps done
    score: Mapped[float | None] = mapped_column(nullable=True)  # percent, mean of scored steps
    due_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    enrolled_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    last_activity_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    cycle: Mapped[int] = mapped_column(Integer, default=1)  # goes up each time it is renewed


class LmsAttempt(Base):
    """A learner's record on one step: SCORM data model, quiz answers or a simple completion."""

    __tablename__ = "lms_attempts"
    __table_args__ = (UniqueConstraint("enrolment_id", "item_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    enrolment_id: Mapped[str] = mapped_column(ForeignKey("lms_enrolments.id"), index=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("lms_items.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(String(16), default="not_attempted")
    score: Mapped[float | None] = mapped_column(nullable=True)  # percent
    passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    seconds: Mapped[int] = mapped_column(Integer, default=0)
    tries: Mapped[int] = mapped_column(Integer, default=0)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # cmi / state / answers
    started_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)


class LmsStatement(Base):
    """xAPI statements received from xAPI and cmi5 content (a small learning record store)."""

    __tablename__ = "lms_statements"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("lms_attempts.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    verb: Mapped[str] = mapped_column(String(300))
    object_id: Mapped[str] = mapped_column(String(500), default="")
    statement: Mapped[dict[str, Any]] = mapped_column(JSON)
    stored_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, index=True)


class LmsCertificate(Base):
    __tablename__ = "lms_certificates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    enrolment_id: Mapped[str] = mapped_column(ForeignKey("lms_enrolments.id"), index=True)
    cycle: Mapped[int] = mapped_column(Integer, default=1)
    expires_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    course_id: Mapped[str] = mapped_column(String(36))
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    number: Mapped[str] = mapped_column(String(32))
    verify_code: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    holder_name: Mapped[str] = mapped_column(String(128))
    course_title: Mapped[str] = mapped_column(String(300))
    org_name: Mapped[str] = mapped_column(String(200))
    score: Mapped[float | None] = mapped_column(nullable=True)
    issued_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


class LmsGroup(Base):
    """A named set of learners in one organisation, such as a store or a shift."""

    __tablename__ = "lms_groups"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


class LmsGroupMember(Base):
    __tablename__ = "lms_group_members"
    __table_args__ = (UniqueConstraint("group_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    group_id: Mapped[str] = mapped_column(ForeignKey("lms_groups.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)


class LmsPath(Base):
    """A learning path: courses taken together, optionally in order."""

    __tablename__ = "lms_paths"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    code: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str] = mapped_column(Text, default="")
    sequential: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


class LmsPathCourse(Base):
    __tablename__ = "lms_path_courses"
    __table_args__ = (UniqueConstraint("path_id", "course_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    path_id: Mapped[str] = mapped_column(ForeignKey("lms_paths.id"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("lms_courses.id"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer, default=0)


class LmsNotification(Base):
    """An email waiting to go, or sent. ``dedupe_key`` stops a reminder going out twice."""

    __tablename__ = "lms_notifications"
    __table_args__ = (UniqueConstraint("tenant_id", "dedupe_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(32))  # due_soon | overdue | expiring | digest | invite
    to_email: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    html: Mapped[str] = mapped_column(Text, default="")
    dedupe_key: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued | sent | failed
    error: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)


class LmsUpload(Base):
    """A large file arriving in pieces, because a serverless host limits each request."""

    __tablename__ = "lms_uploads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str] = mapped_column(String(36))
    filename: Mapped[str] = mapped_column(String(300))
    purpose: Mapped[str] = mapped_column(String(16))  # package | video
    total_bytes: Mapped[int] = mapped_column(Integer)
    chunks: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, index=True)


class LmsUploadChunk(Base):
    __tablename__ = "lms_upload_chunks"
    __table_args__ = (UniqueConstraint("upload_id", "idx"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    upload_id: Mapped[str] = mapped_column(ForeignKey("lms_uploads.id"), index=True)
    idx: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary)


class SsoConnection(Base):
    """An organisation's own identity provider (OpenID Connect)."""

    __tablename__ = "sso_connections"

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    issuer: Mapped[str] = mapped_column(String(300), default="")
    client_id: Mapped[str] = mapped_column(String(200), default="")
    client_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_domains: Mapped[list[str]] = mapped_column(JSON, default=list)
    default_role: Mapped[str] = mapped_column(String(32), default="worker")
    default_work_role: Mapped[str | None] = mapped_column(String(64), nullable=True)
    auto_provision: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


# --------------------------------------------------------------------------- guards

_VERSION_CONTENT_FIELDS = (
    "applicability",
    "risk_class",
    "distribution_class",
    "content_hash",
    "source_document_id",
    "source_hash",
    "version",
    "object_id",
    "effective_from",
)
_VARIANT_CONTENT_FIELDS = ("blocks", "title", "language", "content_hash", "version_id")


class ImmutableRecordError(RuntimeError):
    pass


def _changed(obj: Any, field: str) -> bool:
    return inspect(obj).attrs[field].history.has_changes()


def _was_immutable_version(obj: ObjectVersion) -> bool:
    hist = inspect(obj).attrs["state"].history
    previous = hist.deleted[0] if hist.deleted else obj.state
    return VersionState(previous) in IMMUTABLE_VERSION_STATES


def _was_approved_variant(obj: LanguageVariant) -> bool:
    hist = inspect(obj).attrs["state"].history
    previous = hist.deleted[0] if hist.deleted else obj.state
    return VariantState(previous) != VariantState.DRAFT


@event.listens_for(Session, "before_flush")
def _enforce_immutability(session: Session, _ctx: Any, _instances: Any) -> None:
    for obj in session.dirty:
        if isinstance(obj, ObjectVersion) and _was_immutable_version(obj):
            bad = [f for f in _VERSION_CONTENT_FIELDS if _changed(obj, f)]
            if bad:
                raise ImmutableRecordError(f"Published version is immutable: {bad}")
        elif isinstance(obj, LanguageVariant) and _was_approved_variant(obj):
            bad = [f for f in _VARIANT_CONTENT_FIELDS if _changed(obj, f)]
            if bad:
                raise ImmutableRecordError(f"Approved language variant is immutable: {bad}")
        elif isinstance(obj, AuditEntry) and session.is_modified(obj):
            raise ImmutableRecordError("Audit entries are append-only")
    for obj in session.deleted:
        if isinstance(obj, AuditEntry):
            raise ImmutableRecordError("Audit entries cannot be deleted")
        if isinstance(obj, ObjectVersion) and VersionState(obj.state) != VersionState.DRAFT:
            raise ImmutableRecordError("Only draft versions can be deleted")
