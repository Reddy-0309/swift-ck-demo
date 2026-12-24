"""Optional extras: points, a team leaderboard, short cards and questions about a course."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import CheckConstraint, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TenantMixin, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

POINT_KINDS = ("step", "course", "card")
CARD_STATES = ("draft", "published", "archived")
QUESTION_STATES = ("waiting", "shown", "hidden")


class EngagementSettings(TenantMixin, TimeMixin, VersionMixin, Base):
    """No row means that everything is off."""

    __tablename__ = "engagement_settings"

    tenant_id: Mapped[str] = mapped_column(primary_key=True)
    rewards: Mapped[bool] = mapped_column(default=False)
    leaderboard: Mapped[bool] = mapped_column(default=False)
    feed: Mapped[bool] = mapped_column(default=False)
    questions: Mapped[bool] = mapped_column(default=False)


class LeaderboardMember(TenantMixin, Base):
    """Somebody who chose to be on their team's list. Deleted when they leave it."""

    __tablename__ = "leaderboard_members"
    __table_args__ = (_to("users", "user_id", ondelete="CASCADE"),)

    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    joined_at: Mapped[datetime]


class PointEntry(Keyed, Base):
    """Points for one thing, once."""

    __tablename__ = "point_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "user_id", "kind", "ref"),
        _to("users", "user_id", ondelete="CASCADE"),
        CheckConstraint(_in("kind", POINT_KINDS), name="kind"),
        Index("ix_point_entries_day", "tenant_id", "day"),
    )

    user_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(16))
    ref: Mapped[uuid.UUID]
    points: Mapped[int]
    #: The calendar day where the organisation is.
    day: Mapped[date]


class FeedCard(Keyed, TimeMixin, VersionMixin, Base):
    """One idea that takes a minute. A published card never changes."""

    __tablename__ = "feed_cards"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("guides", "guide_id"),
        CheckConstraint(_in("state", CARD_STATES), name="state"),
        Index("ix_feed_cards_published", "tenant_id", "published_at"),
    )

    title: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(String(600))
    language: Mapped[str] = mapped_column(String(8))
    #: The approved guide that the card is about.
    guide_id: Mapped[uuid.UUID | None]
    #: At most one question, in the form that quizzes use.
    question: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    state: Mapped[str] = mapped_column(String(16), default="draft")
    published_at: Mapped[datetime | None]
    created_by_ref: Mapped[str] = mapped_column(REF)


class FeedSeen(TenantMixin, Base):
    __tablename__ = "feed_seen"
    __table_args__ = (
        _to("feed_cards", "card_id", ondelete="CASCADE"),
        _to("users", "user_id", ondelete="CASCADE"),
    )

    card_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    at: Mapped[datetime]
    right: Mapped[bool | None]


class CourseQuestion(Keyed, Base):
    """A learner's question. Others see it only after somebody has checked it."""

    __tablename__ = "course_questions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("courses", "course_id", ondelete="CASCADE"),
        _to("users", "user_id", ondelete="CASCADE"),
        CheckConstraint(_in("state", QUESTION_STATES), name="state"),
        CheckConstraint("state <> 'shown' OR answer <> ''", name="shown_has_answer"),
        CheckConstraint("answered_by_ref IS NULL OR answered_by_ref <> user_ref", name="not_own"),
        Index("ix_course_questions_course", "tenant_id", "course_id", "state"),
    )

    course_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    user_ref: Mapped[str] = mapped_column(REF)
    text: Mapped[str] = mapped_column(String(1000))
    state: Mapped[str] = mapped_column(String(16), default="waiting")
    answer: Mapped[str] = mapped_column(String(4000), default="")
    answered_by_ref: Mapped[str | None] = mapped_column(REF)
    asked_at: Mapped[datetime]
    answered_at: Mapped[datetime | None]
