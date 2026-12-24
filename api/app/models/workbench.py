"""Turning a classroom deck or manual into a storyboard, one proposal at a time."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

ITEM_KINDS = ("objective", "gap", "module", "scene", "question")
ITEM_STATES = ("proposed", "accepted", "rejected")


class Conversion(Keyed, TimeMixin, VersionMixin, Base):
    """One pass over a source document. It never publishes: its result is another draft."""

    __tablename__ = "conversions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("sources", "source_id"),
        _to("deliverables", "deliverable_id"),
        CheckConstraint(_in("status", ("queued", "ready", "failed", "exported")), name="status"),
        CheckConstraint("status <> 'exported' OR exported_at IS NOT NULL", name="exported"),
        Index("ix_conversions_deliverable", "tenant_id", "deliverable_id"),
    )

    source_id: Mapped[uuid.UUID]
    deliverable_id: Mapped[uuid.UUID | None]
    title: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(64))
    requested_engine: Mapped[str] = mapped_column(String(16))
    engine: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(16))
    input_hash: Mapped[str | None] = mapped_column(String(64))
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    #: What it became. Plain values, because those drafts may be deleted later.
    exported: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    exported_at: Mapped[datetime | None]
    created_by_ref: Mapped[str] = mapped_column(REF)


class ConversionItem(Keyed, VersionMixin, Base):
    __tablename__ = "conversion_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("conversions", "conversion_id", ondelete="CASCADE"),
        _to("conversion_items", "module_id", ondelete="CASCADE"),
        CheckConstraint(_in("kind", ITEM_KINDS), name="kind"),
        CheckConstraint(_in("state", ITEM_STATES), name="state"),
        CheckConstraint("state = 'proposed' OR decided_by_ref IS NOT NULL", name="decided"),
        CheckConstraint(
            "state <> 'accepted' OR (page IS NOT NULL AND excerpt IS NOT NULL AND excerpt <> '')",
            name="accepted_is_cited",
        ),
        Index("ix_conversion_items_order", "tenant_id", "conversion_id", "position"),
    )

    conversion_id: Mapped[uuid.UUID]
    #: The module a scene, question or objective belongs to.
    module_id: Mapped[uuid.UUID | None]
    position: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    #: drafted by the tool, edited by a person, or written by a person
    origin: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16))
    page: Mapped[int | None]
    span_start: Mapped[int | None]
    span_end: Mapped[int | None]
    excerpt: Mapped[str | None] = mapped_column(Text)
    decided_by_ref: Mapped[str | None] = mapped_column(REF)
