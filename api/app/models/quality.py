"""Tests and defects of a deliverable, always tied to one exact build (docs/CLIENT_LIFECYCLE.md)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Keyed, TimeMixin, VersionMixin
from app.models.knowledge import REF, _in, _to

OUTCOMES = ("passed", "failed", "blocked")
#: The first two block a release.
SEVERITIES = ("critical", "major", "minor", "trivial")
SERIOUS = ("critical", "major")
DEFECT_STATES = ("open", "fixed", "closed")
CLOSED_AS = ("retested", "not_a_defect")
DEFECT_ENTRIES = (
    "reported", "fixed", "retested", "seen_again", "not_a_defect", "reopened", "severity",
    "task", "note",
)  # fmt: skip


class TestCase(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "test_cases"
    __test__ = False
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "deliverable_id", "number"),
        _to("deliverables", "deliverable_id", ondelete="CASCADE"),
        CheckConstraint("number >= 1 AND revision >= 1", name="numbers"),
    )

    deliverable_id: Mapped[uuid.UUID]
    number: Mapped[int]
    title: Mapped[str] = mapped_column(String(200))
    steps: Mapped[str] = mapped_column(Text)
    expected: Mapped[str] = mapped_column(Text)
    #: Goes up with every new wording. A result counts only for the wording that was tested.
    revision: Mapped[int] = mapped_column(default=1)
    retired_at: Mapped[datetime | None]


class TestRun(Keyed, Base):
    """One person, one device, one build. After it is finished nothing in it changes."""

    __tablename__ = "test_runs"
    __test__ = False
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("builds", "build_id", ondelete="CASCADE"),
        CheckConstraint("finished_at >= started_at", name="period"),
        Index("ix_test_runs_build", "tenant_id", "build_id"),
        # Nobody loses results in a second run that was started by accident.
        Index(
            "uq_test_runs_open", "tenant_id", "build_id", "by_ref", unique=True,
            postgresql_where=text("finished_at IS NULL"),
        ),
    )  # fmt: skip

    build_id: Mapped[uuid.UUID]
    device: Mapped[str] = mapped_column(String(200))
    by_ref: Mapped[str] = mapped_column(REF)
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]


class Defect(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "defects"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "number"),
        _to("deliverables", "deliverable_id", ondelete="CASCADE"),
        _to("builds", "build_id"),
        _to("builds", "seen_build_id"),
        _to("builds", "closed_build_id"),
        _to("project_tasks", "task_id", ondelete="SET NULL (task_id)"),
        CheckConstraint(_in("severity", SEVERITIES), name="severity"),
        CheckConstraint(_in("state", DEFECT_STATES), name="state"),
        CheckConstraint(_in("closed_as", CLOSED_AS), name="closed_as"),
        CheckConstraint(
            "(state = 'closed') = (closed_as IS NOT NULL)"
            " AND (closed_as IS NULL) = (closed_by_ref IS NULL)"
            " AND (closed_as IS NULL) = (closed_build_id IS NULL)",
            name="closed",
        ),
        CheckConstraint(
            "(state <> 'fixed' OR fixed_by_ref IS NOT NULL)"
            " AND (state <> 'open' OR fixed_by_ref IS NULL)"
            " AND (closed_as IS DISTINCT FROM 'retested' OR fixed_by_ref IS NOT NULL)",
            name="fixed",
        ),
        CheckConstraint("closed_by_ref <> fixed_by_ref", name="second_person"),
        Index("ix_defects_deliverable", "tenant_id", "deliverable_id"),
    )

    number: Mapped[int]
    deliverable_id: Mapped[uuid.UUID]
    #: Where it was found first, and where it was seen last. A retest needs a newer build.
    build_id: Mapped[uuid.UUID]
    seen_build_id: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16), default="open")
    reported_by_ref: Mapped[str] = mapped_column(REF)
    fixed_by_ref: Mapped[str | None] = mapped_column(REF)
    closed_as: Mapped[str | None] = mapped_column(String(16))
    closed_by_ref: Mapped[str | None] = mapped_column(REF)
    closed_build_id: Mapped[uuid.UUID | None]
    task_id: Mapped[uuid.UUID | None]


class TestResult(Keyed, Base):
    __tablename__ = "test_results"
    __test__ = False
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "run_id", "case_id"),
        _to("test_runs", "run_id", ondelete="CASCADE"),
        _to("test_cases", "case_id", ondelete="CASCADE"),
        _to("defects", "defect_id"),
        CheckConstraint(_in("outcome", OUTCOMES), name="outcome"),
        CheckConstraint("outcome = 'passed' OR note <> ''", name="explained"),
        CheckConstraint("(outcome = 'failed') = (defect_id IS NOT NULL)", name="has_defect"),
    )

    run_id: Mapped[uuid.UUID]
    case_id: Mapped[uuid.UUID]
    #: The words that were tested.
    revision: Mapped[int]
    title: Mapped[str] = mapped_column(String(200))
    steps: Mapped[str] = mapped_column(Text)
    expected: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(Text, default="")
    defect_id: Mapped[uuid.UUID | None]
    at: Mapped[datetime]


class DefectPicture(Keyed, Base):
    __tablename__ = "defect_pictures"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "defect_id", "upload_id"),
        _to("defects", "defect_id", ondelete="CASCADE"),
        _to("uploads", "upload_id"),
    )

    defect_id: Mapped[uuid.UUID]
    upload_id: Mapped[uuid.UUID]


class DefectEntry(Keyed, Base):
    """What was written and done, in order."""

    __tablename__ = "defect_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("defects", "defect_id", ondelete="CASCADE"),
        _to("builds", "build_id"),
        CheckConstraint(_in("kind", DEFECT_ENTRIES), name="kind"),
        CheckConstraint(_in("severity", SEVERITIES), name="severity"),
        Index("ix_defect_entries_defect", "tenant_id", "defect_id", "at"),
    )

    defect_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text, default="")
    #: The build that was looked at, and the new severity, where the kind has one.
    build_id: Mapped[uuid.UUID | None]
    severity: Mapped[str | None] = mapped_column(String(16))
    by_ref: Mapped[str] = mapped_column(REF)
    at: Mapped[datetime]
