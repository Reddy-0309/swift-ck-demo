"""How a project team works together: messages, meetings, hours, files and lessons
(docs/CLIENT_LIFECYCLE.md §10)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

AUDIENCES = ("team", "client")


class ProjectMessage(Keyed, Base):
    """Rows are never changed or removed. The audience is part of the message."""

    __tablename__ = "project_messages"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("projects", "project_id", ondelete="CASCADE"),
        CheckConstraint(_in("audience", AUDIENCES), name="audience"),
        CheckConstraint(
            "audience = 'client' OR (NOT from_client)", name="client_writes_to_both_sides"
        ),
        CheckConstraint(
            "audience = 'team' OR cardinality(told_refs) = 0", name="team_names_stay_inside"
        ),
        Index("ix_project_messages_project", "tenant_id", "project_id", "audience", "at"),
    )

    project_id: Mapped[uuid.UUID]
    audience: Mapped[str] = mapped_column(String(8))
    from_client: Mapped[bool]
    text: Mapped[str] = mapped_column(Text)
    #: Who got a mail about it.
    told_refs: Mapped[list[str]] = mapped_column(ARRAY(Text))
    by_ref: Mapped[str] = mapped_column(REF)
    at: Mapped[datetime]


class ProjectMeeting(Keyed, TimeMixin, VersionMixin, Base):
    """Notes of a meeting. Once the client has them, they stay as they are."""

    __tablename__ = "project_meetings"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("projects", "project_id", ondelete="CASCADE"),
        CheckConstraint("(shared_at IS NULL) = (shared_by_ref IS NULL)", name="shared"),
        Index("ix_project_meetings_project", "tenant_id", "project_id", "held_on"),
    )

    project_id: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(String(200))
    held_on: Mapped[date]
    #: Who was there, also people without an account.
    present: Mapped[str] = mapped_column(String(1000))
    notes: Mapped[str] = mapped_column(Text)
    by_ref: Mapped[str] = mapped_column(REF)
    shared_at: Mapped[datetime | None]
    shared_by_ref: Mapped[str | None] = mapped_column(REF)


class TaskLink(Keyed, Base):
    """``task_id`` waits until ``needs_id`` is finished."""

    __tablename__ = "task_links"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "task_id", "needs_id"),
        _to("project_tasks", "task_id", ondelete="CASCADE"),
        _to("project_tasks", "needs_id", ondelete="CASCADE"),
        CheckConstraint("task_id <> needs_id", name="not_itself"),
        Index("ix_task_links_needs", "tenant_id", "needs_id"),
    )

    task_id: Mapped[uuid.UUID]
    needs_id: Mapped[uuid.UUID]


class TaskFile(Keyed, Base):
    __tablename__ = "task_files"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "task_id", "upload_id"),
        _to("project_tasks", "task_id", ondelete="CASCADE"),
        _to("uploads", "upload_id"),
    )

    task_id: Mapped[uuid.UUID]
    upload_id: Mapped[uuid.UUID]
    by_ref: Mapped[str] = mapped_column(REF)
    at: Mapped[datetime]


class TimeEntry(Keyed, TimeMixin, VersionMixin, Base):
    """Hours that somebody wrote down for themselves."""

    __tablename__ = "time_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("projects", "project_id"),
        # No action: a task with hours cannot be removed, so closed hours keep their meaning.
        _to("project_tasks", "task_id"),
        CheckConstraint("hours > 0 AND hours <= 24", name="hours"),
        Index("ix_time_entries_project", "tenant_id", "project_id", "day"),
        Index("ix_time_entries_person", "tenant_id", "by_ref", "day"),
        Index("ix_time_entries_task", "tenant_id", "task_id"),
    )

    project_id: Mapped[uuid.UUID]
    task_id: Mapped[uuid.UUID | None]
    by_ref: Mapped[str] = mapped_column(REF)
    day: Mapped[date]
    hours: Mapped[float] = mapped_column(Numeric(4, 2, asdecimal=False))
    note: Mapped[str] = mapped_column(String(500))


class Lesson(Keyed, TimeMixin, VersionMixin, Base):
    """What a team learned in a project. It belongs to the client, as everything in the project."""

    __tablename__ = "lessons"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("projects", "project_id", ondelete="CASCADE"),
        CheckConstraint("(shared_at IS NULL) = (shared_by_ref IS NULL)", name="shared"),
        CheckConstraint("shared_by_ref <> by_ref", name="second_person"),
        Index("ix_lessons_project", "tenant_id", "project_id"),
    )

    project_id: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(String(200))
    happened: Mapped[str] = mapped_column(Text)
    advice: Mapped[str] = mapped_column(Text)
    by_ref: Mapped[str] = mapped_column(REF)
    #: When a second person copied it into Swift's own collection.
    shared_at: Mapped[datetime | None]
    shared_by_ref: Mapped[str | None] = mapped_column(REF)


class SharedLesson(Keyed, Base):
    """Swift's own collection. A row does not say which client or project it comes from."""

    __tablename__ = "shared_lessons"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint("written_by_ref <> checked_by_ref", name="second_person"),
        CheckConstraint("(withdrawn_at IS NULL) = (withdrawn_by_ref IS NULL)", name="withdrawn"),
    )

    title: Mapped[str] = mapped_column(String(200))
    happened: Mapped[str] = mapped_column(Text)
    advice: Mapped[str] = mapped_column(Text)
    written_by_ref: Mapped[str] = mapped_column(REF)
    checked_by_ref: Mapped[str] = mapped_column(REF)
    at: Mapped[datetime]
    withdrawn_at: Mapped[datetime | None]
    withdrawn_by_ref: Mapped[str | None] = mapped_column(REF)
