"""Sessions that people attend, in a room or online."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

BOOKING_STATES = ("booked", "waiting", "cancelled")


class TrainingSession(Keyed, TimeMixin, VersionMixin, Base):
    """One date for a course step of the kind "session"."""

    __tablename__ = "training_sessions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("courses", "course_id"),
        _to("users", "instructor_id"),
        CheckConstraint("ends_at > starts_at", name="ends_after_start"),
        CheckConstraint("capacity BETWEEN 1 AND 1000", name="capacity"),
        Index("ix_training_sessions_step", "tenant_id", "course_id", "step_key", "starts_at"),
        Index("ix_training_sessions_start", "tenant_id", "starts_at"),
    )

    course_id: Mapped[uuid.UUID]
    #: The step's key, which stays the same in every version of the course.
    step_key: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(String(200))
    language: Mapped[str] = mapped_column(String(8))
    place: Mapped[str] = mapped_column(String(300), default="")
    #: Set when the session is online. Shown only to people with a seat.
    meeting_url: Mapped[str | None] = mapped_column(String(1000))
    instructor_id: Mapped[uuid.UUID | None]
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    capacity: Mapped[int]
    cancelled_at: Mapped[datetime | None]
    #: Makes the check-in codes. Sealed, and never sent to anybody.
    sealed_secret: Mapped[str] = mapped_column(Text)
    created_by_ref: Mapped[str] = mapped_column(REF)


class SessionBooking(Keyed, Base):
    __tablename__ = "session_bookings"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "session_id", "user_id"),
        _to("training_sessions", "session_id", ondelete="CASCADE"),
        _to("users", "user_id", ondelete="CASCADE"),
        CheckConstraint(_in("state", BOOKING_STATES), name="state"),
        CheckConstraint("rating IS NULL OR rating BETWEEN 1 AND 5", name="rating"),
        CheckConstraint("(attended IS NULL) = (marked_at IS NULL)", name="marked"),
        Index("ix_session_bookings_user", "tenant_id", "user_id"),
    )

    session_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    state: Mapped[str] = mapped_column(String(16))
    #: The waiting list is served in this order.
    asked_at: Mapped[datetime]
    attended: Mapped[bool | None]
    marked_at: Mapped[datetime | None]
    #: Null when the person checked in with the code.
    marked_by_ref: Mapped[str | None] = mapped_column(REF)
    rating: Mapped[int | None]
    comment: Mapped[str] = mapped_column(String(2000), default="")
    reminded_at: Mapped[datetime | None]
