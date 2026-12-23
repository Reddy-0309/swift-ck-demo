"""The asset library: what Swift may use, under which licence, and where it is used."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

ASSET_KINDS = (
    "brand_kit", "template", "character", "image", "icon", "audio", "music", "video", "font",
    "document",
)  # fmt: skip


class Asset(Keyed, TimeMixin, VersionMixin, Base):
    """A file or a brand kit, always with its rights. Usage is found by the hash of the file."""

    __tablename__ = "assets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "sha256"),
        _to("rights_records", "rights_id"),
        _to("uploads", "upload_id"),
        _to("assets", "kit_id"),
        CheckConstraint(_in("kind", ASSET_KINDS), name="kind"),
        CheckConstraint("(upload_id IS NULL) = (sha256 IS NULL)", name="file_has_hash"),
        CheckConstraint(
            "kind <> 'brand_kit' OR (upload_id IS NULL AND kit_id IS NULL)", name="kit_is_a_folder"
        ),
        Index("ix_assets_rights", "tenant_id", "rights_id"),
    )

    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(16))
    rights_id: Mapped[uuid.UUID]
    #: The brand kit it belongs to.
    kit_id: Mapped[uuid.UUID | None]
    #: Null for a kit, and for a font or a sound that is only named here.
    upload_id: Mapped[uuid.UUID | None]
    sha256: Mapped[str | None] = mapped_column(String(64))
    alt_text: Mapped[str] = mapped_column(String(500))
    note: Mapped[str] = mapped_column(String(2000))
    #: Brand kits only: {name, value, use}.
    colours: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    archived_at: Mapped[datetime | None]
    created_by_ref: Mapped[str] = mapped_column(REF)


class AssetUse(Keyed, Base):
    """Somebody says that a video or package contains an asset. No hash can see that."""

    __tablename__ = "asset_uses"
    __table_args__ = (
        UniqueConstraint("tenant_id", "asset_id", "video_id"),
        UniqueConstraint("tenant_id", "asset_id", "courseware_id"),
        _to("assets", "asset_id", ondelete="CASCADE"),
        _to("videos", "video_id"),
        _to("courseware", "courseware_id"),
        CheckConstraint("(video_id IS NULL) <> (courseware_id IS NULL)", name="one_target"),
    )

    asset_id: Mapped[uuid.UUID]
    video_id: Mapped[uuid.UUID | None]
    courseware_id: Mapped[uuid.UUID | None]
    by_ref: Mapped[str] = mapped_column(REF)
