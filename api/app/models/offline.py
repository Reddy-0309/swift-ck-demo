"""Which phones hold a copy of which guides. The texts themselves are only on the phone."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Index, PrimaryKeyConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin
from app.models.knowledge import _to


class OfflinePhone(IdMixin, TenantMixin, Base):
    """The id is that of the session, which survives when a browser deletes its storage."""

    __tablename__ = "offline_phones"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("users", "user_id", ondelete="CASCADE"),
        Index("ix_offline_phones_user", "tenant_id", "user_id"),
    )

    user_id: Mapped[uuid.UUID]
    language: Mapped[str] = mapped_column(String(8))
    #: The last time this phone compared its copy with what is allowed.
    synced_at: Mapped[datetime]


class OfflineCopy(TenantMixin, Base):
    __tablename__ = "offline_copies"
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "phone_id", "version_id"),
        _to("offline_phones", "phone_id", ondelete="CASCADE"),
        _to("guide_versions", "version_id", ondelete="CASCADE"),
        Index("ix_offline_copies_version", "tenant_id", "version_id"),
    )

    phone_id: Mapped[uuid.UUID]
    version_id: Mapped[uuid.UUID]
