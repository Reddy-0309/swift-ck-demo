"""Answers at work: the search index, analytics events, host applications and packages."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    REAL,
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

from app.models.base import Base, IdMixin, TenantMixin, VersionMixin
from app.models.knowledge import CODES, REF, _in, _to


class SearchText(TenantMixin, Base):
    """One approved text in one language, as the search sees it. Never the text itself."""

    __tablename__ = "search_texts"
    __table_args__ = (
        PrimaryKeyConstraint("text_id"),
        UniqueConstraint("tenant_id", "text_id"),
        _to("guide_versions", "version_id", ondelete="CASCADE"),
        _to("translations", "translation_id", ondelete="CASCADE"),
        Index("ix_search_texts_version", "tenant_id", "version_id"),
    )

    #: The translation, or the version itself for the language it was written in.
    text_id: Mapped[uuid.UUID]
    version_id: Mapped[uuid.UUID]
    translation_id: Mapped[uuid.UUID | None]
    language: Mapped[str] = mapped_column(String(8))
    index_version: Mapped[int]
    length: Mapped[float] = mapped_column(REAL)
    embedding_model: Mapped[str | None] = mapped_column(String(100))
    embedding: Mapped[list[float] | None] = mapped_column(ARRAY(REAL))


class SearchTerm(TenantMixin, Base):
    __tablename__ = "search_terms"
    __table_args__ = (
        PrimaryKeyConstraint("text_id", "term"),
        ForeignKeyConstraint(
            ["tenant_id", "text_id"],
            ["core.search_texts.tenant_id", "core.search_texts.text_id"],
            ondelete="CASCADE",
        ),
        Index("ix_search_terms_sound", "tenant_id", text("left(sound, 1)"), "text_id"),
    )

    text_id: Mapped[uuid.UUID]
    term: Mapped[str] = mapped_column(String(80))
    sound: Mapped[str] = mapped_column(String(80))
    weight: Mapped[float] = mapped_column(REAL)


class KnowledgeEvent(TenantMixin, Base):
    """C5. One row for each request. Holds a pseudonym and never the question."""

    __tablename__ = "knowledge_events"
    __table_args__ = (
        PrimaryKeyConstraint("id"),
        Index("ix_knowledge_events_at", "tenant_id", "at"),
        Index("ix_knowledge_events_object", "tenant_id", "object_id", "at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(default=uuid.uuid4)
    schema_version: Mapped[str] = mapped_column(String(8))
    event_name: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(64))
    at: Mapped[datetime]
    channel: Mapped[str] = mapped_column(String(32))
    context: Mapped[dict[str, Any]] = mapped_column(JSONB)
    object_id: Mapped[str | None] = mapped_column(REF)
    object_version: Mapped[int | None]
    language: Mapped[str | None] = mapped_column(String(8))
    outcome: Mapped[str | None] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(32))
    reason_detail: Mapped[str | None] = mapped_column(String(64))


class KnowledgeNeed(IdMixin, TenantMixin, Base):
    """What somebody asked and got no answer to. It does not say who."""

    __tablename__ = "knowledge_needs"
    __table_args__ = (Index("ix_knowledge_needs_at", "tenant_id", "at"),)

    at: Mapped[datetime]
    language: Mapped[str] = mapped_column(String(8))
    channel: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(String(32))
    reason_detail: Mapped[str | None] = mapped_column(String(64))
    context: Mapped[dict[str, Any]] = mapped_column(JSONB)
    question: Mapped[str | None] = mapped_column(String(500))


# ---------------------------------------------------------------------------- hosts (Model B)


class HostApp(IdMixin, TenantMixin, VersionMixin, Base):
    __tablename__ = "host_apps"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "name"),
        CheckConstraint(_in("status", ("active", "disabled")), name="status"),
    )

    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default="active")
    #: Work roles this host may claim for its users. Others are ignored.
    work_roles: Mapped[list[str]] = mapped_column(CODES, default=list)
    created_by_ref: Mapped[str] = mapped_column(REF)
    created_at: Mapped[datetime]
    last_used_at: Mapped[datetime | None]


class HostKey(IdMixin, TenantMixin, Base):
    __tablename__ = "host_keys"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("host_apps", "host_app_id", ondelete="CASCADE"),
        Index(
            "uq_host_keys_live",
            "tenant_id",
            "host_app_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    host_app_id: Mapped[uuid.UUID]
    key_hash: Mapped[str] = mapped_column(String(64))
    sealed_secret: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]


class HostClaim(TenantMixin, Base):
    """Claims already used. A second one with the same id is a replay."""

    __tablename__ = "host_claims"
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "host_app_id", "jti"),
        _to("host_apps", "host_app_id", ondelete="CASCADE"),
        Index("ix_host_claims_expiry", "tenant_id", "expires_at"),
    )

    host_app_id: Mapped[uuid.UUID]
    jti: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime]


# ---------------------------------------------------------------------------- packages (Model A)


class Package(IdMixin, TenantMixin, Base):
    __tablename__ = "packages"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint("expires_at > issued_at", name="expires_later"),
        Index("ix_packages_issued", "tenant_id", "issued_at"),
    )

    name: Mapped[str] = mapped_column(String(200))
    languages: Mapped[list[str]] = mapped_column(ARRAY(String(8)))
    key_id: Mapped[str] = mapped_column(String(32))
    object_key: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int]
    issued_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    created_by_ref: Mapped[str] = mapped_column(REF)


class PackageItem(TenantMixin, Base):
    __tablename__ = "package_items"
    __table_args__ = (
        PrimaryKeyConstraint("package_id", "text_id"),
        _to("packages", "package_id", ondelete="CASCADE"),
        _to("guide_versions", "version_id"),
    )

    package_id: Mapped[uuid.UUID]
    version_id: Mapped[uuid.UUID]
    text_id: Mapped[uuid.UUID]
    language: Mapped[str] = mapped_column(String(8))


class HostDeployment(TenantMixin, Base):
    """Which package a host says it runs."""

    __tablename__ = "host_deployments"
    __table_args__ = (
        PrimaryKeyConstraint("host_app_id", "package_id"),
        _to("host_apps", "host_app_id", ondelete="CASCADE"),
        _to("packages", "package_id", ondelete="CASCADE"),
    )

    host_app_id: Mapped[uuid.UUID]
    package_id: Mapped[uuid.UUID]
    host_version: Mapped[str] = mapped_column(String(32))
    reported_at: Mapped[datetime]


class SigningKey(Base):
    """Public halves of the package signing keys, kept so that rotation breaks no package."""

    __tablename__ = "signing_keys"

    key_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    public_key: Mapped[str] = mapped_column(String(64))
    first_used_at: Mapped[datetime]
    #: Set by the operator after a leak. Packages signed with it are refused from then on.
    revoked_at: Mapped[datetime | None]
