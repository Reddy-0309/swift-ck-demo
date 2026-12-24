"""Courses, learners' progress, uploaded courseware, video, enrolment and its automation."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    REAL,
    BigInteger,
    CheckConstraint,
    Index,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, Keyed, TenantMixin, TimeMixin, VersionMixin
from app.models.knowledge import CODES, REF, _in, _to

TRACKS = ("general", "onboarding", "compliance", "sales", "university")
VISIBILITY = ("catalogue", "cohort", "private")
STEP_KINDS = ("lesson", "quiz", "video", "package", "link", "assignment", "session")
STANDARDS = ("scorm12", "scorm2004", "xapi", "cmi5")
QUESTION_KINDS = ("single", "multiple", "number")
FLAGS = ("too_fast", "time_exceeds_clock", "went_backwards", "impossible_score")
Json = dict[str, Any]


# ---------------------------------------------------------------------------- courses


class Course(IdMixin, TenantMixin, TimeMixin, VersionMixin, Base):
    __tablename__ = "courses"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "code"),
        CheckConstraint(_in("track", TRACKS), name="track"),
        CheckConstraint(_in("visibility", VISIBILITY), name="visibility"),
    )

    #: Short name that staff use in imports, for example FIRE-1.
    code: Mapped[str] = mapped_column(String(64))
    track: Mapped[str] = mapped_column(String(16), default="general")
    visibility: Mapped[str] = mapped_column(String(16), default="private")
    created_by_ref: Mapped[str] = mapped_column(REF)
    archived_at: Mapped[datetime | None]


class CourseVersion(IdMixin, TenantMixin, TimeMixin, VersionMixin, Base):
    __tablename__ = "course_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "course_id", "number"),
        _to("courses", "course_id"),
        CheckConstraint(_in("state", ("draft", "published", "superseded")), name="state"),
        *(
            Index(
                f"uq_course_versions_{state}",
                "tenant_id",
                "course_id",
                unique=True,
                postgresql_where=text(f"state = '{state}'"),
            )
            for state in ("draft", "published")
        ),
    )

    course_id: Mapped[uuid.UUID]
    number: Mapped[int]
    state: Mapped[str] = mapped_column(String(16), default="draft")
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(String(2000), default="")
    language: Mapped[str] = mapped_column(String(8))
    #: Each step waits for the required steps before it.
    ordered: Mapped[bool] = mapped_column(default=True)
    published_at: Mapped[datetime | None]
    published_by_ref: Mapped[str | None] = mapped_column(REF)
    #: Everybody who saved this version. None of them may sign it off for release.
    editor_refs: Mapped[list[str]] = mapped_column(ARRAY(REF), default=list, server_default="{}")


class CourseStep(IdMixin, TenantMixin, Base):
    __tablename__ = "course_steps"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "version_id", "key"),
        UniqueConstraint("tenant_id", "version_id", "position"),
        _to("course_versions", "version_id", ondelete="CASCADE"),
        _to("courseware", "courseware_id"),
        _to("videos", "video_id"),
        _to("question_banks", "bank_id"),
        CheckConstraint(_in("kind", STEP_KINDS), name="kind"),
    )

    version_id: Mapped[uuid.UUID]
    #: The same in every version, so finished work can follow a person to a new one.
    key: Mapped[uuid.UUID]
    position: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(200))
    required: Mapped[bool] = mapped_column(default=True)
    #: How long staff expect it to take. Much faster is flagged.
    minutes: Mapped[int] = mapped_column(default=0)
    body: Mapped[Json] = mapped_column(JSONB)
    #: The questions as they were when the version was published.
    frozen: Mapped[list[Json]] = mapped_column(JSONB, default=list)
    courseware_id: Mapped[uuid.UUID | None]
    video_id: Mapped[uuid.UUID | None]
    bank_id: Mapped[uuid.UUID | None]


class StepGuide(TenantMixin, Base):
    __tablename__ = "step_guides"
    __table_args__ = (
        PrimaryKeyConstraint("step_id", "guide_id"),
        _to("course_steps", "step_id", ondelete="CASCADE"),
        _to("guides", "guide_id"),
        Index("ix_step_guides_guide", "tenant_id", "guide_id"),
    )

    step_id: Mapped[uuid.UUID]
    guide_id: Mapped[uuid.UUID]


class CoursePrerequisite(TenantMixin, Base):
    __tablename__ = "course_prerequisites"
    __table_args__ = (
        PrimaryKeyConstraint("course_id", "requires_id"),
        _to("courses", "course_id", ondelete="CASCADE"),
        _to("courses", "requires_id", ondelete="CASCADE"),
        CheckConstraint("course_id <> requires_id", name="not_self"),
    )

    course_id: Mapped[uuid.UUID]
    requires_id: Mapped[uuid.UUID]


class CourseGroup(TenantMixin, Base):
    """Which groups see a cohort course."""

    __tablename__ = "course_groups"
    __table_args__ = (
        PrimaryKeyConstraint("course_id", "group_id"),
        _to("courses", "course_id", ondelete="CASCADE"),
        _to("groups", "group_id", ondelete="CASCADE"),
    )

    course_id: Mapped[uuid.UUID]
    group_id: Mapped[uuid.UUID]


# ---------------------------------------------------------------------------- questions


class QuestionBank(IdMixin, TenantMixin, TimeMixin, VersionMixin, Base):
    __tablename__ = "question_banks"
    __table_args__ = (UniqueConstraint("tenant_id", "id"),)

    title: Mapped[str] = mapped_column(String(200))
    language: Mapped[str] = mapped_column(String(8))
    created_by_ref: Mapped[str] = mapped_column(REF)


class Question(IdMixin, TenantMixin, Base):
    __tablename__ = "questions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("question_banks", "bank_id", ondelete="CASCADE"),
        CheckConstraint(_in("kind", QUESTION_KINDS), name="kind"),
        Index("ix_questions_bank", "tenant_id", "bank_id", "position"),
    )

    bank_id: Mapped[uuid.UUID]
    position: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    prompt: Mapped[str] = mapped_column(String(2000))
    #: Choices with their text and whether each is right. Learners never receive this column.
    choices: Mapped[list[Json]] = mapped_column(JSONB, default=list)
    answer: Mapped[float | None]
    tolerance: Mapped[float] = mapped_column(default=0)
    explanation: Mapped[str] = mapped_column(String(2000), default="")
    points: Mapped[int] = mapped_column(default=1)


# ---------------------------------------------------------------------------- uploaded courseware


class Courseware(IdMixin, TenantMixin, TimeMixin, Base):
    """A SCORM, xAPI or cmi5 package. Its files live in the content bucket."""

    __tablename__ = "courseware"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("label"),
        _to("uploads", "upload_id"),
        CheckConstraint(_in("status", ("processing", "ready", "failed")), name="status"),
    )

    upload_id: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="processing")
    reason: Mapped[str | None] = mapped_column(String(64))
    #: Its own host name, impossible to guess, so that packages cannot read each other's storage.
    label: Mapped[str] = mapped_column(String(63))
    standard: Mapped[str | None] = mapped_column(String(16))
    items: Mapped[list[Json]] = mapped_column(JSONB, default=list)
    warnings: Mapped[list[str]] = mapped_column(CODES, default=list)
    files: Mapped[int] = mapped_column(default=0)
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    created_by_ref: Mapped[str] = mapped_column(REF)


class CoursewareFile(TenantMixin, Base):
    __tablename__ = "courseware_files"
    __table_args__ = (
        PrimaryKeyConstraint("courseware_id", "path"),
        _to("courseware", "courseware_id", ondelete="CASCADE"),
        Index("ix_courseware_files_sha256", "tenant_id", "sha256"),
    )

    courseware_id: Mapped[uuid.UUID]
    path: Mapped[str] = mapped_column(String(500))
    size: Mapped[int] = mapped_column(BigInteger)
    media_type: Mapped[str] = mapped_column(String(100))
    #: Finds licensed files inside packages. Null for packages from before phase 5.
    sha256: Mapped[str | None] = mapped_column(String(64))


# ---------------------------------------------------------------------------- video


class Video(IdMixin, TenantMixin, TimeMixin, Base):
    __tablename__ = "videos"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("uploads", "upload_id"),
        CheckConstraint(_in("status", ("processing", "ready", "failed")), name="status"),
    )

    upload_id: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="processing")
    reason: Mapped[str | None] = mapped_column(String(64))
    seconds: Mapped[float] = mapped_column(REAL, default=0)
    width: Mapped[int] = mapped_column(default=0)
    height: Mapped[int] = mapped_column(default=0)
    #: Name, size, bandwidth and the length of each segment.
    renditions: Mapped[list[Json]] = mapped_column(JSONB, default=list)
    watermark: Mapped[bool] = mapped_column(default=False)
    created_by_ref: Mapped[str] = mapped_column(REF)


class VideoCaption(TenantMixin, Base):
    __tablename__ = "video_captions"
    __table_args__ = (
        PrimaryKeyConstraint("video_id", "language"),
        _to("videos", "video_id", ondelete="CASCADE"),
    )

    video_id: Mapped[uuid.UUID]
    language: Mapped[str] = mapped_column(String(8))
    #: Start, end and text of each cue, checked when they were added.
    cues: Mapped[list[Json]] = mapped_column(JSONB)
    added_by_ref: Mapped[str] = mapped_column(REF)
    updated_at: Mapped[datetime]


class PlaySession(IdMixin, TenantMixin, Base):
    """Somebody watching. One live session for each person."""

    __tablename__ = "play_sessions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("videos", "video_id"),
        _to("step_attempts", "attempt_id", ondelete="CASCADE"),
        Index(
            "uq_play_sessions_live",
            "tenant_id",
            "viewer_ref",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
    )

    viewer_ref: Mapped[str] = mapped_column(REF)
    video_id: Mapped[uuid.UUID]
    #: Null for a preview by staff.
    attempt_id: Mapped[uuid.UUID | None]
    started_at: Mapped[datetime]
    last_beat_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]


class UsageDay(TenantMixin, Base):
    """What is metered, by day in UTC."""

    __tablename__ = "usage_days"
    __table_args__ = (PrimaryKeyConstraint("tenant_id", "day", "meter"),)

    day: Mapped[date]
    meter: Mapped[str] = mapped_column(String(32))
    amount: Mapped[float]


# ---------------------------------------------------------------------------- people and progress


class Group(Keyed, TimeMixin, VersionMixin, Base):
    __tablename__ = "groups"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "name"))

    name: Mapped[str] = mapped_column(String(120))


class GroupMember(TenantMixin, Base):
    __tablename__ = "group_members"
    __table_args__ = (
        PrimaryKeyConstraint("group_id", "user_id"),
        _to("groups", "group_id", ondelete="CASCADE"),
        _to("users", "user_id", ondelete="CASCADE"),
        Index("ix_group_members_user", "tenant_id", "user_id"),
    )

    group_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    #: Teaches the group rather than learning in it.
    teaches: Mapped[bool] = mapped_column(default=False)


class LearningPath(IdMixin, TenantMixin, TimeMixin, VersionMixin, Base):
    __tablename__ = "learning_paths"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "code"))

    code: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(200))


class PathCourse(TenantMixin, Base):
    __tablename__ = "path_courses"
    __table_args__ = (
        PrimaryKeyConstraint("path_id", "course_id"),
        _to("learning_paths", "path_id", ondelete="CASCADE"),
        _to("courses", "course_id"),
    )

    path_id: Mapped[uuid.UUID]
    course_id: Mapped[uuid.UUID]
    position: Mapped[int]


class PathMember(TenantMixin, Base):
    __tablename__ = "path_members"
    __table_args__ = (
        PrimaryKeyConstraint("path_id", "user_id"),
        _to("learning_paths", "path_id", ondelete="CASCADE"),
        _to("users", "user_id", ondelete="CASCADE"),
        Index("ix_path_members_user", "tenant_id", "user_id"),
    )

    path_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    due_on: Mapped[date | None]


class EnrolmentRule(IdMixin, TenantMixin, TimeMixin, VersionMixin, Base):
    """A standing rule. An empty list means "any"."""

    __tablename__ = "enrolment_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("courses", "course_id"),
        _to("learning_paths", "path_id"),
        CheckConstraint("(course_id IS NULL) <> (path_id IS NULL)", name="one_target"),
    )

    name: Mapped[str] = mapped_column(String(120))
    active: Mapped[bool] = mapped_column(default=True)
    course_id: Mapped[uuid.UUID | None]
    path_id: Mapped[uuid.UUID | None]
    work_roles: Mapped[list[str]] = mapped_column(CODES, default=list)
    departments: Mapped[list[str]] = mapped_column(ARRAY(String(120)), default=list)
    locations: Mapped[list[str]] = mapped_column(ARRAY(String(120)), default=list)
    #: Only people hired on or after this date.
    hired_from: Mapped[date | None]
    #: Days from joining the course to its due date.
    due_days: Mapped[int | None]
    created_by_ref: Mapped[str] = mapped_column(REF)


class Enrolment(Keyed, TimeMixin, Base):
    __tablename__ = "enrolments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        # One round at a time. Taking a course again keeps the earlier round and its attempts.
        Index(
            "uq_enrolments_current",
            "tenant_id",
            "user_id",
            "course_id",
            unique=True,
            postgresql_where=text("replaced_at IS NULL"),
        ),
        _to("users", "user_id", ondelete="CASCADE"),
        _to("courses", "course_id"),
        _to("course_versions", "version_id"),
        CheckConstraint(
            _in("source", ("self", "staff", "group", "path", "rule", "import", "renewal", "lti")),
            name="source",
        ),
        CheckConstraint("(started_at IS NULL) = (version_id IS NULL)", name="version_when_started"),
        Index("ix_enrolments_course", "tenant_id", "course_id"),
        Index("ix_enrolments_due", "tenant_id", "due_on"),
    )

    user_id: Mapped[uuid.UUID]
    course_id: Mapped[uuid.UUID]
    #: Chosen when the person starts and kept from then on.
    version_id: Mapped[uuid.UUID | None]
    source: Mapped[str] = mapped_column(String(16))
    #: A calendar day in the organisation's own timezone.
    due_on: Mapped[date | None]
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    #: Kept, so that a standing rule does not add somebody whom staff took off the course.
    removed_at: Mapped[datetime | None]
    #: Set when the person takes the course again, for example before a certificate ends.
    replaced_at: Mapped[datetime | None]


class StepAttempt(IdMixin, TenantMixin, Base):
    __tablename__ = "step_attempts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "enrolment_id", "step_key", "number"),
        _to("enrolments", "enrolment_id", ondelete="CASCADE"),
        _to("course_steps", "step_id"),
        CheckConstraint("score IS NULL OR score BETWEEN 0 AND 1", name="score_range"),
        Index(
            "ix_step_attempts_changed",
            "tenant_id",
            postgresql_where=text("counted_at IS NULL"),
        ),
    )

    enrolment_id: Mapped[uuid.UUID]
    step_key: Mapped[uuid.UUID]
    step_id: Mapped[uuid.UUID]
    number: Mapped[int]
    completed: Mapped[bool] = mapped_column(default=False)
    passed: Mapped[bool | None]
    score: Mapped[float | None] = mapped_column(REAL)
    seconds: Mapped[int] = mapped_column(default=0)
    #: The drawn questions and answers, or what was watched.
    state: Mapped[Json] = mapped_column(JSONB, default=dict)
    started_at: Mapped[datetime]
    changed_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    #: When this attempt was last added to the person's progress. Null: not yet.
    counted_at: Mapped[datetime | None]


class StepProgress(TenantMixin, Base):
    __tablename__ = "step_progress"
    __table_args__ = (
        PrimaryKeyConstraint("enrolment_id", "step_key"),
        _to("enrolments", "enrolment_id", ondelete="CASCADE"),
    )

    enrolment_id: Mapped[uuid.UUID]
    step_key: Mapped[uuid.UUID]
    best_score: Mapped[float | None] = mapped_column(REAL)
    seconds: Mapped[int] = mapped_column(default=0)
    completed_at: Mapped[datetime | None]


class PackageState(TenantMixin, Base):
    """What one item of a package last reported in one attempt."""

    __tablename__ = "package_states"
    __table_args__ = (
        PrimaryKeyConstraint("attempt_id", "item_id"),
        _to("step_attempts", "attempt_id", ondelete="CASCADE"),
    )

    attempt_id: Mapped[uuid.UUID]
    item_id: Mapped[str] = mapped_column(String(255))
    values: Mapped[Json] = mapped_column(JSONB, default=dict)
    completed: Mapped[bool] = mapped_column(default=False)
    passed: Mapped[bool | None]
    score: Mapped[float | None] = mapped_column(REAL)
    seconds: Mapped[int] = mapped_column(default=0)
    #: Time from earlier launches; ``launch_id`` says which one is counting now.
    earlier_seconds: Mapped[int] = mapped_column(default=0)
    launch_id: Mapped[uuid.UUID]
    seq: Mapped[int] = mapped_column(default=0)


class AttemptFlag(IdMixin, TenantMixin, Base):
    """Something that looks wrong, for a person to check. Never a reason to refuse the result."""

    __tablename__ = "attempt_flags"
    __table_args__ = (
        UniqueConstraint("tenant_id", "attempt_id", "code"),
        _to("step_attempts", "attempt_id", ondelete="CASCADE"),
        CheckConstraint(_in("code", FLAGS), name="code"),
    )

    attempt_id: Mapped[uuid.UUID]
    code: Mapped[str] = mapped_column(String(32))
    at: Mapped[datetime]
    reviewed_at: Mapped[datetime | None]
    reviewed_by_ref: Mapped[str | None] = mapped_column(REF)


class LaunchSession(IdMixin, TenantMixin, Base):
    """One opened package on the content origin."""

    __tablename__ = "launch_sessions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _to("courseware", "courseware_id"),
        _to("step_attempts", "attempt_id", ondelete="CASCADE"),
        Index(
            "uq_launch_sessions_live",
            "tenant_id",
            "attempt_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL AND attempt_id IS NOT NULL"),
        ),
        Index("ix_launch_sessions_viewer", "tenant_id", "viewer_ref"),
    )

    courseware_id: Mapped[uuid.UUID]
    #: Null for a preview by staff, which is never tracked.
    attempt_id: Mapped[uuid.UUID | None]
    viewer_ref: Mapped[str] = mapped_column(REF)
    #: Packages show it on their own pages. Cleared when the session ends.
    viewer_name: Mapped[str] = mapped_column(String(120))
    language: Mapped[str] = mapped_column(String(8))
    expected_seconds: Mapped[int] = mapped_column(default=0)
    code_hash: Mapped[str] = mapped_column(String(64))
    code_expires_at: Mapped[datetime]
    cookie_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime]
    opened_at: Mapped[datetime | None]
    #: Moved forward only by the signed-in app.
    expires_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]


class Submission(IdMixin, TenantMixin, VersionMixin, Base):
    """Work that a learner hands in, and the grade."""

    __tablename__ = "submissions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "attempt_id"),
        _to("step_attempts", "attempt_id", ondelete="CASCADE"),
        _to("users", "user_id", ondelete="CASCADE"),
        _to("uploads", "upload_id"),
        CheckConstraint(_in("state", ("submitted", "passed", "returned")), name="state"),
        CheckConstraint("graded_by_ref IS NULL OR graded_by_ref <> user_ref", name="not_own_work"),
        Index("ix_submissions_state", "tenant_id", "state", "submitted_at"),
    )

    attempt_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    user_ref: Mapped[str] = mapped_column(REF)
    text: Mapped[str] = mapped_column(Text, default="")
    upload_id: Mapped[uuid.UUID | None]
    state: Mapped[str] = mapped_column(String(16), default="submitted")
    submitted_at: Mapped[datetime]
    #: Points for each criterion of the rubric.
    marks: Mapped[Json] = mapped_column(JSONB, default=dict)
    feedback: Mapped[str] = mapped_column(String(4000), default="")
    graded_by_ref: Mapped[str | None] = mapped_column(REF)
    graded_at: Mapped[datetime | None]


class Reminder(TenantMixin, Base):
    """Reminders already sent, so that each goes out once."""

    __tablename__ = "reminders"
    __table_args__ = (
        PrimaryKeyConstraint("enrolment_id", "kind", "due_on"),
        _to("enrolments", "enrolment_id", ondelete="CASCADE"),
        CheckConstraint(_in("kind", ("week", "day", "overdue")), name="kind"),
    )

    enrolment_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(16))
    due_on: Mapped[date]
    sent_at: Mapped[datetime]
