"""Impact: surveys, observations, business figures and nudges."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TenantMixin, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to


class Survey(Keyed, TimeMixin, VersionMixin, Base):
    """What people are asked after a course. One for each course."""

    __tablename__ = "surveys"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "course_id"),
        _to("courses", "course_id"),
    )

    course_id: Mapped[uuid.UUID]
    open: Mapped[bool]
    #: Key, kind (rating or text) and words. New words get a new key, so that answers never move
    #: to a question that nobody was asked.
    questions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)


class SurveyAnswer(Keyed, Base):
    """Answers without a person or a time. Nothing links them to who gave them."""

    __tablename__ = "survey_answers"
    __table_args__ = (
        _to("surveys", "survey_id", ondelete="CASCADE"),
        Index("ix_survey_answers_released", "tenant_id", "survey_id", "released_on"),
    )

    survey_id: Mapped[uuid.UUID]
    answers: Mapped[dict[str, Any]] = mapped_column(JSONB)
    #: Answers join the figures several at a time, on one day, so that no change in a figure
    #: shows what one person said. Null: waiting for others.
    released_on: Mapped[date | None]


class SurveyReceipt(TenantMixin, Base):
    """That somebody answered, so that they answer once. It says neither when nor what."""

    __tablename__ = "survey_receipts"
    __table_args__ = (
        PrimaryKeyConstraint("survey_id", "user_id"),
        _to("surveys", "survey_id", ondelete="CASCADE"),
        _to("users", "user_id", ondelete="CASCADE"),
    )

    survey_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]


class Checklist(Keyed, TimeMixin, VersionMixin, Base):
    """What a manager looks for at work."""

    __tablename__ = "checklists"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        ForeignKeyConstraint(
            ["tenant_id", "course_id"], ["core.courses.tenant_id", "core.courses.id"]
        ),
    )

    title: Mapped[str] = mapped_column(String(200))
    language: Mapped[str] = mapped_column(String(8))
    course_id: Mapped[uuid.UUID | None]
    #: Key and words. New words get a new key, so results never move to another meaning.
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    archived_at: Mapped[datetime | None]


class Observation(Keyed, Base):
    """What one manager saw one person do. It is added, never changed."""

    __tablename__ = "observations"
    __table_args__ = (
        _to("checklists", "checklist_id"),
        _to("users", "user_id"),
        CheckConstraint("observer_ref <> subject_ref", name="not_oneself"),
        Index("ix_observations_checklist", "tenant_id", "checklist_id", "day"),
        Index("ix_observations_user", "tenant_id", "user_id"),
    )

    checklist_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    subject_ref: Mapped[str] = mapped_column(REF)
    observer_ref: Mapped[str] = mapped_column(REF)
    day: Mapped[date]
    #: Item key to yes, no or na.
    results: Mapped[dict[str, str]] = mapped_column(JSONB)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime]


class Kpi(Keyed, TimeMixin, VersionMixin, Base):
    """A business figure that the client measures itself."""

    __tablename__ = "kpis"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "code"),
        ForeignKeyConstraint(
            ["tenant_id", "course_id"], ["core.courses.tenant_id", "core.courses.id"]
        ),
        CheckConstraint(_in("better", ("up", "down")), name="better"),
    )

    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    unit: Mapped[str] = mapped_column(String(40))
    better: Mapped[str] = mapped_column(String(8))
    course_id: Mapped[uuid.UUID | None]


class KpiValue(TenantMixin, Base):
    __tablename__ = "kpi_values"
    __table_args__ = (
        PrimaryKeyConstraint("kpi_id", "month"),
        _to("kpis", "kpi_id", ondelete="CASCADE"),
        CheckConstraint("extract(day FROM month) = 1", name="first_of_month"),
        CheckConstraint("value NOT IN ('NaN', 'Infinity', '-Infinity')", name="a_number"),
    )

    kpi_id: Mapped[uuid.UUID]
    month: Mapped[date]
    value: Mapped[float]


class Nudge(Keyed, Base):
    """A manager asked somebody to go on with a course."""

    __tablename__ = "nudges"
    __table_args__ = (
        _to("enrolments", "enrolment_id", ondelete="CASCADE"),
        Index("ix_nudges_enrolment", "tenant_id", "enrolment_id", text("at DESC")),
    )

    enrolment_id: Mapped[uuid.UUID]
    by_ref: Mapped[str] = mapped_column(REF)
    at: Mapped[datetime]


class Report(Keyed, TimeMixin, Base):
    """A quarterly report as a PDF. The figures stay as they were when it was made."""

    __tablename__ = "reports"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint("quarter ~ '^[0-9]{4}-Q[1-4]$'", name="quarter"),
        CheckConstraint("(object_key IS NULL) = (finished_at IS NULL)", name="finished"),
        # The scheduled report of a quarter is made and sent once, also when two workers run.
        Index(
            "uq_reports_scheduled", "tenant_id", "quarter", unique=True,
            postgresql_where=text("scheduled"),
        ),
        Index("ix_reports_created", "tenant_id", text("created_at DESC")),
    )  # fmt: skip

    quarter: Mapped[str] = mapped_column(String(7))
    scheduled: Mapped[bool]
    #: Empty for a scheduled report.
    by_ref: Mapped[str] = mapped_column(String(36))
    object_key: Mapped[str | None] = mapped_column(String(300))
    size: Mapped[int | None]
    finished_at: Mapped[datetime | None]


class ReportReader(TenantMixin, Base):
    """Who gets a message when the scheduled report is ready. Nobody listed: no schedule."""

    __tablename__ = "report_readers"
    __table_args__ = (PrimaryKeyConstraint("tenant_id", "user_id"), _to("users", "user_id"))

    user_id: Mapped[uuid.UUID]
