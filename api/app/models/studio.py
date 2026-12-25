"""Production: projects, stages, builds under review, change requests and release checks."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TenantMixin, TimeMixin, VersionMixin
from app.models.knowledge import CODES, REF, _in, _to

Json = dict[str, Any]
#: Text and not varchar: PostgreSQL cannot compare varchar arrays in a foreign key.
REFS = ARRAY(Text)

PROJECT_STATES = ("active", "on_hold", "closed")
GATES = ("none", "client", "release")
DELIVERABLE_KINDS = ("course", "guide", "video", "document", "application")
BUILD_KINDS = ("storyboard", "pdf", "video", "live", "course", "guide", "app")
PIN_STATES = ("open", "resolved", "verified")
PIN_CATEGORIES = ("content", "design", "language", "technical", "accessibility")
CHANGE_STATES = ("asked", "estimated", "approved", "declined", "started", "done")
BILLING = ("in_scope", "billable", "retainer")
#: Where the work stands. A finished task has ``done_at``, whatever its state was before.
TASK_STATES = ("todo", "doing", "held", "review", "rework")
PRIORITIES = ("low", "normal", "high", "urgent")
CHECK_STATES = ("pass", "fail", "not_applicable")


class ProjectBrief(Keyed, TimeMixin, VersionMixin, Base):
    """The training needs form. Saved as it is filled in, so nothing is lost."""

    __tablename__ = "project_briefs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("projects", "project_id"),
    )

    answers: Mapped[Json] = mapped_column(JSONB)
    created_by_ref: Mapped[str] = mapped_column(REF)
    project_id: Mapped[uuid.UUID | None]


class Project(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "number"),
        CheckConstraint(_in("state", PROJECT_STATES), name="state"),
        CheckConstraint("day_ends > day_starts", name="hours"),
        CheckConstraint(
            "cardinality(workdays) BETWEEN 1 AND 7 AND workdays <@ ARRAY[1,2,3,4,5,6,7]",
            name="workdays",
        ),
        CheckConstraint("retainer_hours BETWEEN 0 AND 10000", name="retainer"),
        _to("purchase_orders", "order_id"),
        CheckConstraint(
            "(waived_at IS NULL) = (waived_by_ref IS NULL)"
            " AND (waived_at IS NULL) = (waived_reason = '')",
            name="waived",
        ),
    )

    number: Mapped[int]
    title: Mapped[str] = mapped_column(String(200))
    goal: Mapped[str] = mapped_column(String(2000))
    audience: Mapped[str] = mapped_column(String(1000))
    devices: Mapped[list[str]] = mapped_column(CODES)
    languages: Mapped[list[str]] = mapped_column(CODES)
    tool: Mapped[str] = mapped_column(String(32))
    format: Mapped[str] = mapped_column(String(32))
    launch_on: Mapped[date | None]
    state: Mapped[str] = mapped_column(String(16), default="active")
    manager_ref: Mapped[str] = mapped_column(REF)
    timezone: Mapped[str] = mapped_column(String(64))
    #: ISO weekdays, 1 is Monday.
    workdays: Mapped[list[int]] = mapped_column(ARRAY(Integer))
    day_starts: Mapped[time]
    day_ends: Mapped[time]
    holidays: Mapped[list[date]] = mapped_column(ARRAY(Date), default=list)
    #: Hours each calendar month that change requests may use without a price.
    retainer_hours: Mapped[int] = mapped_column(default=0)
    #: False only for projects that were there before the start gate.
    gated: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    #: The checked purchase order that this work belongs to.
    order_id: Mapped[uuid.UUID | None]
    waived_by_ref: Mapped[str | None] = mapped_column(REF)
    waived_at: Mapped[datetime | None]
    waived_reason: Mapped[str] = mapped_column(String(2000), default="", server_default="")
    #: Hours up to and including this day never change.
    hours_closed_on: Mapped[date | None]


class ProjectStage(Keyed, Base):
    __tablename__ = "project_stages"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        # Deferred, so that stages can swap places in one transaction.
        UniqueConstraint(
            "tenant_id", "project_id", "position", deferrable=True, initially="DEFERRED"
        ),
        _to("projects", "project_id", ondelete="CASCADE"),
        CheckConstraint(_in("gate", GATES), name="gate"),
        CheckConstraint("days BETWEEN 0 AND 400", name="days"),
        CheckConstraint("rounds BETWEEN 0 AND 20", name="rounds"),
    )

    project_id: Mapped[uuid.UUID]
    position: Mapped[int]
    title: Mapped[str] = mapped_column(String(120))
    #: Working days a deliverable may spend here.
    days: Mapped[int]
    gate: Mapped[str] = mapped_column(String(16), default="none")
    #: Client review rounds that the price includes.
    rounds: Mapped[int] = mapped_column(default=0)


class Deliverable(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "deliverables"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("projects", "project_id"),
        _to("project_stages", "stage_id"),
        _to("courses", "course_id"),
        _to("guides", "guide_id"),
        CheckConstraint(_in("kind", DELIVERABLE_KINDS), name="kind"),
        CheckConstraint("course_id IS NULL OR guide_id IS NULL", name="one_result"),
        Index("ix_deliverables_project", "tenant_id", "project_id", "position"),
        Index("ix_deliverables_course", "tenant_id", "course_id"),
        Index("ix_deliverables_guide", "tenant_id", "guide_id"),
    )

    project_id: Mapped[uuid.UUID]
    position: Mapped[int]
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(16))
    stage_id: Mapped[uuid.UUID]
    entered_at: Mapped[datetime]
    due_at: Mapped[datetime]
    #: Set when it reaches the last stage.
    finished_at: Mapped[datetime | None]
    #: What it became on the platform, if it lives here.
    course_id: Mapped[uuid.UUID | None]
    guide_id: Mapped[uuid.UUID | None]


class ProjectTask(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "project_tasks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("deliverables", "deliverable_id", ondelete="CASCADE"),
        _to("project_stages", "stage_id"),
        _to("project_meetings", "meeting_id", ondelete="SET NULL (meeting_id)"),
        CheckConstraint("(done_at IS NULL) = (done_by_ref IS NULL)", name="done"),
        CheckConstraint(_in("state", TASK_STATES), name="state"),
        CheckConstraint(_in("priority", PRIORITIES), name="priority"),
        CheckConstraint("hours BETWEEN 0 AND 1000", name="hours"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress"),
        CheckConstraint("starts_on <= due_on", name="dates"),
        CheckConstraint(
            "reviewer_ref IS NULL OR (owner_ref IS NOT NULL AND owner_ref <> reviewer_ref)",
            name="second_person",
        ),
        CheckConstraint(
            "done_by_ref IS NULL OR reviewer_ref IS NULL OR done_by_ref = reviewer_ref",
            name="reviewer_approved",
        ),
        CheckConstraint(
            "state NOT IN ('review', 'rework') OR reviewer_ref IS NOT NULL", name="has_reviewer"
        ),
        Index("ix_project_tasks_deliverable", "tenant_id", "deliverable_id", "stage_id"),
        Index("ix_project_tasks_owner", "tenant_id", "owner_ref"),
        Index("ix_project_tasks_meeting", "tenant_id", "meeting_id"),
    )

    deliverable_id: Mapped[uuid.UUID]
    stage_id: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(String(300))
    #: The deliverable cannot leave the stage before this is done.
    required: Mapped[bool] = mapped_column(default=True)
    owner_ref: Mapped[str | None] = mapped_column(REF)
    #: If set, only this person can finish the task.
    reviewer_ref: Mapped[str | None] = mapped_column(REF)
    priority: Mapped[str] = mapped_column(String(8), default="normal", server_default="normal")
    state: Mapped[str] = mapped_column(String(8), default="todo", server_default="todo")
    progress: Mapped[int] = mapped_column(default=0, server_default="0")
    #: Estimated. Null when nobody estimated it.
    hours: Mapped[float | None] = mapped_column(Numeric(6, 2, asdecimal=False))
    starts_on: Mapped[date | None]
    due_on: Mapped[date | None]
    #: What was mailed about the due date: 0 nothing, 1 due soon, 2 overdue.
    alerted: Mapped[int] = mapped_column(default=0, server_default="0")
    #: The meeting in which it was agreed.
    meeting_id: Mapped[uuid.UUID | None]
    done_at: Mapped[datetime | None]
    done_by_ref: Mapped[str | None] = mapped_column(REF)


class ProjectEvent(Keyed, Base):
    """What happened, in words people can read. Rows are never changed."""

    __tablename__ = "project_events"
    __table_args__ = (
        _to("projects", "project_id"),
        _to("deliverables", "deliverable_id", ondelete="CASCADE"),
        _to("change_requests", "change_id"),
        Index("ix_project_events_project", "tenant_id", "project_id", "at"),
        Index("ix_project_events_change", "tenant_id", "change_id", "at"),
    )

    project_id: Mapped[uuid.UUID]
    deliverable_id: Mapped[uuid.UUID | None]
    change_id: Mapped[uuid.UUID | None]
    at: Mapped[datetime]
    by_ref: Mapped[str] = mapped_column(REF)
    kind: Mapped[str] = mapped_column(String(32))
    details: Mapped[Json] = mapped_column(JSONB, default=dict)
    note: Mapped[str] = mapped_column(String(2000), default="")


# ---------------------------------------------------------------------------- review


class Build(Keyed, Base):
    """A frozen copy that people look at. Only its sharing changes after it is ready."""

    __tablename__ = "builds"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "deliverable_id", "number"),
        # A sign-off points at all of these, so it can never stand for other content.
        UniqueConstraint(
            "tenant_id", "id", "stage_id", "sha256", "maker_refs", name="uq_builds_signed"
        ),
        _to("deliverables", "deliverable_id", ondelete="CASCADE"),
        _to("project_stages", "stage_id"),
        _to("uploads", "upload_id"),
        _to("videos", "video_id"),
        _to("courseware", "courseware_id"),
        _to("course_versions", "course_version_id", ondelete="SET NULL (course_version_id)"),
        _to("guide_versions", "guide_version_id", ondelete="SET NULL (guide_version_id)"),
        CheckConstraint(_in("kind", BUILD_KINDS), name="kind"),
        CheckConstraint(_in("status", ("processing", "ready", "failed")), name="status"),
        CheckConstraint("shared_at IS NULL OR status = 'ready'", name="shared_is_ready"),
        CheckConstraint("cardinality(maker_refs) > 0", name="makers"),
        CheckConstraint(
            "(kind = 'app') = (address IS NOT NULL) AND (kind = 'app') = (version IS NOT NULL)",
            name="app",
        ),
        CheckConstraint("address LIKE 'https://%'", name="address"),
        # Otherwise a defect could be "retested" on what was there before.
        UniqueConstraint("tenant_id", "deliverable_id", "version"),
    )

    deliverable_id: Mapped[uuid.UUID]
    stage_id: Mapped[uuid.UUID]
    number: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="ready")
    reason: Mapped[str | None] = mapped_column(String(64))
    sha256: Mapped[str] = mapped_column(String(64))
    #: What changed, written for the client.
    note: Mapped[str] = mapped_column(String(2000), default="")
    internal_note: Mapped[str] = mapped_column(String(2000), default="")
    #: Width and height of each page, for a PDF. The pictures are in private storage.
    pages: Mapped[list[Json]] = mapped_column(JSONB, default=list)
    #: Scenes of a storyboard, or the steps and blocks of a course or guide.
    scenes: Mapped[list[Json]] = mapped_column(JSONB, default=list)
    upload_id: Mapped[uuid.UUID | None]
    video_id: Mapped[uuid.UUID | None]
    courseware_id: Mapped[uuid.UUID | None]
    course_version_id: Mapped[uuid.UUID | None]
    guide_version_id: Mapped[uuid.UUID | None]
    #: Where an application can be tried, and which version runs there. Never opened by the server.
    address: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[str | None] = mapped_column(String(60))
    maker_refs: Mapped[list[str]] = mapped_column(REFS)
    created_by_ref: Mapped[str] = mapped_column(REF)
    created_at: Mapped[datetime]
    shared_at: Mapped[datetime | None]


class ReviewPin(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "review_pins"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("builds", "build_id", ondelete="CASCADE"),
        CheckConstraint(_in("state", PIN_STATES), name="state"),
        CheckConstraint(_in("category", PIN_CATEGORIES), name="category"),
        CheckConstraint("NOT (internal AND by_client)", name="internal_is_ours"),
        CheckConstraint("verified_by_ref <> resolved_by_ref", name="not_self_verified"),
        Index("ix_review_pins_build", "tenant_id", "build_id"),
    )

    build_id: Mapped[uuid.UUID]
    #: Never sent to a client.
    internal: Mapped[bool] = mapped_column(default=False)
    by_client: Mapped[bool]
    category: Mapped[str] = mapped_column(String(16))
    #: Where it is: page, x and y as fractions, seconds, or the key of a scene.
    anchor: Mapped[Json] = mapped_column(JSONB)
    body: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16), default="open")
    owner_ref: Mapped[str | None] = mapped_column(REF)
    author_ref: Mapped[str] = mapped_column(REF)
    resolved_by_ref: Mapped[str | None] = mapped_column(REF)
    verified_by_ref: Mapped[str | None] = mapped_column(REF)


class ReviewReply(Keyed, Base):
    __tablename__ = "review_replies"
    __table_args__ = (
        _to("review_pins", "pin_id", ondelete="CASCADE"),
        Index("ix_review_replies_pin", "tenant_id", "pin_id", "at"),
    )

    pin_id: Mapped[uuid.UUID]
    internal: Mapped[bool] = mapped_column(default=False)
    body: Mapped[str] = mapped_column(Text)
    author_ref: Mapped[str] = mapped_column(REF)
    at: Mapped[datetime]


class SignOff(Keyed, Base):
    """One decision about one exact build. Rows are never changed."""

    __tablename__ = "sign_offs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "build_id", "stage_id", "build_hash", "maker_refs"],
            [
                "core.builds.tenant_id", "core.builds.id", "core.builds.stage_id",
                "core.builds.sha256", "core.builds.maker_refs",
            ],
            name="fk_sign_offs_build",
            ondelete="CASCADE",
        ),
        CheckConstraint("kind IN ('client', 'release')", name="kind"),
        CheckConstraint("decision IN ('approved', 'changes')", name="decision"),
        CheckConstraint("NOT (by_ref = ANY (maker_refs))", name="not_own_work"),
        Index("ix_sign_offs_build", "tenant_id", "build_id", "at"),
    )  # fmt: skip

    build_id: Mapped[uuid.UUID]
    stage_id: Mapped[uuid.UUID]
    build_hash: Mapped[str] = mapped_column(String(64))
    maker_refs: Mapped[list[str]] = mapped_column(REFS)
    kind: Mapped[str] = mapped_column(String(16))
    decision: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(String(2000), default="")
    by_ref: Mapped[str] = mapped_column(REF)
    at: Mapped[datetime]


class ReleaseCheck(TenantMixin, Base):
    """One line of the release checklist for one build, with what shows that it is true."""

    __tablename__ = "release_checks"
    __table_args__ = (
        PrimaryKeyConstraint("build_id", "code"),
        _to("builds", "build_id", ondelete="CASCADE"),
        _to("uploads", "evidence_id"),
        CheckConstraint(_in("state", CHECK_STATES), name="state"),
        CheckConstraint("length(evidence) > 0", name="evidence"),
    )

    build_id: Mapped[uuid.UUID]
    code: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(16))
    evidence: Mapped[str] = mapped_column(String(2000))
    evidence_id: Mapped[uuid.UUID | None]
    by_ref: Mapped[str] = mapped_column(REF)
    at: Mapped[datetime]


# ---------------------------------------------------------------------------- changes


class ChangeRequest(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "change_requests"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "number"),
        _to("projects", "project_id"),
        _to("deliverables", "deliverable_id"),
        CheckConstraint(_in("state", CHANGE_STATES), name="state"),
        CheckConstraint(_in("billing", BILLING), name="billing"),
        CheckConstraint("hours BETWEEN 0 AND 10000 AND days BETWEEN 0 AND 400", name="size"),
        CheckConstraint("state = 'asked' OR billing IS NOT NULL", name="estimated"),
        CheckConstraint(
            "state NOT IN ('approved', 'started', 'done') OR billing = 'in_scope'"
            " OR decided_by_ref IS NOT NULL",
            name="paid_work_is_approved",
        ),
        CheckConstraint("decided_by_ref <> estimated_by_ref", name="not_self_approved"),
        Index("ix_change_requests_project", "tenant_id", "project_id"),
    )

    number: Mapped[int]
    project_id: Mapped[uuid.UUID]
    #: Null when it concerns the whole project.
    deliverable_id: Mapped[uuid.UUID | None]
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(4000))
    state: Mapped[str] = mapped_column(String(16), default="asked")
    billing: Mapped[str | None] = mapped_column(String(16))
    hours: Mapped[float] = mapped_column(Numeric(7, 2, asdecimal=False), default=0)
    #: Working days that the due dates move when it is accepted.
    days: Mapped[int] = mapped_column(default=0)
    asked_by_ref: Mapped[str] = mapped_column(REF)
    estimated_by_ref: Mapped[str | None] = mapped_column(REF)
    decided_by_ref: Mapped[str | None] = mapped_column(REF)
    decided_at: Mapped[datetime | None]
