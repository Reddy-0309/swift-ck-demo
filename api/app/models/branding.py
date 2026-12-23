"""How a client's portal looks and speaks. The brand colour itself is on the organisation."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, TimeMixin, VersionMixin
from app.models.knowledge import _to


class Branding(TenantMixin, TimeMixin, VersionMixin, Base):
    __tablename__ = "brandings"
    __table_args__ = (_to("uploads", "logo_upload_id"),)

    tenant_id: Mapped[str] = mapped_column(primary_key=True)
    accent_colour: Mapped[str | None] = mapped_column(String(7))
    logo_upload_id: Mapped[uuid.UUID | None]
    #: The name beside the address in mail.
    sender_name: Mapped[str] = mapped_column(String(80), default="")
    #: Language to heading, welcome and help.
    words: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
