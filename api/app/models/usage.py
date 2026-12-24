"""What a client's plan includes, and the warnings that were sent about it."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import CheckConstraint, PrimaryKeyConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, VersionMixin
from app.models.knowledge import _in

#: Counted as they happen, and added up over the month.
SUMS = ("video_minutes", "ai_credits")
#: Measured once a day or more. The month shows its highest day.
PEAKS = ("seats", "storage_gb", "languages")


class UsageLimit(TenantMixin, VersionMixin, Base):
    """What is included each calendar month. Nothing stops above it; Swift is told."""

    __tablename__ = "usage_limits"
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "meter"),
        CheckConstraint(_in("meter", (*PEAKS, *SUMS)), name="meter"),
        CheckConstraint("included > 0 AND included < 1e9", name="included"),
    )

    meter: Mapped[str] = mapped_column(String(32))
    included: Mapped[float]


class UsageAlert(TenantMixin, Base):
    """One warning for each level, meter and month."""

    __tablename__ = "usage_alerts"
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "month", "meter", "level"),
        CheckConstraint("level IN (80, 100)", name="level"),
    )

    month: Mapped[date]
    meter: Mapped[str] = mapped_column(String(32))
    level: Mapped[int]
    at: Mapped[datetime]
