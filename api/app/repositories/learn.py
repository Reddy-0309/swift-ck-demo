"""Queries for learning. Each filters by tenant as well as RLS."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy import and_, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert

from app.core.db import TenantSession
from app.models import (
    AttemptFlag,
    Course,
    CourseGroup,
    CoursePrerequisite,
    CourseStep,
    CourseVersion,
    Courseware,
    CoursewareFile,
    Enrolment,
    EnrolmentRule,
    Group,
    GroupMember,
    LaunchSession,
    LearningPath,
    PackageState,
    PathCourse,
    PathMember,
    PlaySession,
    Question,
    QuestionBank,
    Reminder,
    StepAttempt,
    StepGuide,
    StepProgress,
    Submission,
    UsageDay,
    User,
    Video,
    VideoCaption,
)


def one[
    Row: (
        AttemptFlag,
        Course,
        CourseStep,
        CourseVersion,
        Courseware,
        Enrolment,
        EnrolmentRule,
        Group,
        LaunchSession,
        LearningPath,
        PlaySession,
        QuestionBank,
        StepAttempt,
        Submission,
        Video,
    )
](db: TenantSession, model: type[Row], row_id: uuid.UUID, *, lock: bool = False) -> Row | None:
    q = select(model).where(model.tenant_id == db.tenant_id, model.id == row_id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def every[Row: (Course, Courseware, EnrolmentRule, Group, LearningPath, QuestionBank, Video)](
    db: TenantSession, model: type[Row], limit: int = 1000
) -> Sequence[Row]:
    return db.scalars(
        select(model)
        .where(model.tenant_id == db.tenant_id)
        .order_by(model.created_at.desc(), model.id)
        .limit(limit)
    ).all()


# ---------------------------------------------------------------------------- courses


def course_by_code(db: TenantSession, code: str) -> Course | None:
    return db.scalars(
        select(Course).where(Course.tenant_id == db.tenant_id, Course.code == code)
    ).one_or_none()


def courses_by_code(db: TenantSession, codes: set[str]) -> dict[str, Course]:
    rows = db.scalars(
        select(Course).where(Course.tenant_id == db.tenant_id, Course.code.in_(codes))
    )
    return {c.code: c for c in rows}


def versions(
    db: TenantSession, course_ids: Iterable[uuid.UUID] | None = None, *states: str
) -> Sequence[CourseVersion]:
    q = select(CourseVersion).where(CourseVersion.tenant_id == db.tenant_id)
    if course_ids is not None:
        q = q.where(CourseVersion.course_id.in_(list(course_ids)))
    if states:
        q = q.where(CourseVersion.state.in_(states))
    return db.scalars(q.order_by(CourseVersion.number.desc())).all()


def steps(db: TenantSession, version_ids: Iterable[uuid.UUID]) -> Sequence[CourseStep]:
    return db.scalars(
        select(CourseStep)
        .where(CourseStep.tenant_id == db.tenant_id, CourseStep.version_id.in_(list(version_ids)))
        .order_by(CourseStep.version_id, CourseStep.position)
    ).all()


def step_keys(db: TenantSession, course_id: uuid.UUID) -> set[uuid.UUID]:
    """Every key this course has ever used."""
    return set(
        db.scalars(
            select(CourseStep.key)
            .join(
                CourseVersion,
                and_(
                    CourseVersion.tenant_id == CourseStep.tenant_id,
                    CourseVersion.id == CourseStep.version_id,
                ),
            )
            .where(CourseStep.tenant_id == db.tenant_id, CourseVersion.course_id == course_id)
        )
    )


def replace_steps(
    db: TenantSession,
    version_id: uuid.UUID,
    rows: list[CourseStep],
    links: dict[uuid.UUID, list[uuid.UUID]],
) -> None:
    db.execute(
        delete(CourseStep).where(
            CourseStep.tenant_id == db.tenant_id, CourseStep.version_id == version_id
        )
    )
    db.add_all(rows)
    db.flush()
    db.add_all(
        StepGuide(tenant_id=db.tenant_id, step_id=step, guide_id=g)
        for step, guides in links.items()
        for g in guides
    )
    db.flush()


def step_guides(
    db: TenantSession, step_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    out: dict[uuid.UUID, list[uuid.UUID]] = {}
    for step, guide in db.execute(
        select(StepGuide.step_id, StepGuide.guide_id).where(
            StepGuide.tenant_id == db.tenant_id, StepGuide.step_id.in_(list(step_ids))
        )
    ):
        out.setdefault(step, []).append(guide)
    return out


def courses_linking(
    db: TenantSession, guide_id: uuid.UUID
) -> Sequence[tuple[Course, CourseVersion]]:
    """Live courses whose published version links this guide."""
    rows = db.execute(
        select(Course, CourseVersion)
        .join(
            CourseVersion,
            and_(CourseVersion.tenant_id == Course.tenant_id, CourseVersion.course_id == Course.id),
        )
        .where(
            Course.tenant_id == db.tenant_id,
            Course.archived_at.is_(None),
            CourseVersion.state == "published",
            CourseVersion.id.in_(
                select(CourseStep.version_id)
                .join(
                    StepGuide,
                    and_(
                        StepGuide.tenant_id == CourseStep.tenant_id,
                        StepGuide.step_id == CourseStep.id,
                    ),
                )
                .where(StepGuide.tenant_id == db.tenant_id, StepGuide.guide_id == guide_id)
            ),
        )
        .order_by(CourseVersion.title)
    ).all()
    return [(c, v) for c, v in rows]


def prerequisites(db: TenantSession) -> dict[uuid.UUID, set[uuid.UUID]]:
    out: dict[uuid.UUID, set[uuid.UUID]] = {}
    for course, needed in db.execute(
        select(CoursePrerequisite.course_id, CoursePrerequisite.requires_id).where(
            CoursePrerequisite.tenant_id == db.tenant_id
        )
    ):
        out.setdefault(course, set()).add(needed)
    return out


def replace_prerequisites(
    db: TenantSession, course_id: uuid.UUID, needed: Iterable[uuid.UUID]
) -> None:
    db.execute(
        delete(CoursePrerequisite).where(
            CoursePrerequisite.tenant_id == db.tenant_id, CoursePrerequisite.course_id == course_id
        )
    )
    db.add_all(
        CoursePrerequisite(tenant_id=db.tenant_id, course_id=course_id, requires_id=n)
        for n in needed
    )
    db.flush()


def course_groups(db: TenantSession) -> dict[uuid.UUID, set[uuid.UUID]]:
    out: dict[uuid.UUID, set[uuid.UUID]] = {}
    for course, group in db.execute(
        select(CourseGroup.course_id, CourseGroup.group_id).where(
            CourseGroup.tenant_id == db.tenant_id
        )
    ):
        out.setdefault(course, set()).add(group)
    return out


def replace_course_groups(
    db: TenantSession, course_id: uuid.UUID, groups: Iterable[uuid.UUID]
) -> None:
    db.execute(
        delete(CourseGroup).where(
            CourseGroup.tenant_id == db.tenant_id, CourseGroup.course_id == course_id
        )
    )
    db.add_all(CourseGroup(tenant_id=db.tenant_id, course_id=course_id, group_id=g) for g in groups)
    db.flush()


# ---------------------------------------------------------------------------- questions


def questions(db: TenantSession, bank_id: uuid.UUID) -> Sequence[Question]:
    return db.scalars(
        select(Question)
        .where(Question.tenant_id == db.tenant_id, Question.bank_id == bank_id)
        .order_by(Question.position)
    ).all()


def note_bank_editor(db: TenantSession, bank_id: uuid.UUID, ref: str) -> None:
    """Whoever changes a bank also changes the drafts that use it."""
    using = select(CourseStep.version_id).where(
        CourseStep.tenant_id == db.tenant_id, CourseStep.bank_id == bank_id
    )
    db.execute(
        update(CourseVersion)
        .where(
            CourseVersion.tenant_id == db.tenant_id,
            CourseVersion.state == "draft",
            CourseVersion.id.in_(using),
            ~CourseVersion.editor_refs.contains([ref]),
        )
        .values(editor_refs=func.array_append(CourseVersion.editor_refs, ref))
        .execution_options(synchronize_session=False)
    )


def question_counts(db: TenantSession) -> dict[uuid.UUID, int]:
    rows = db.execute(
        select(Question.bank_id, func.count())
        .where(Question.tenant_id == db.tenant_id)
        .group_by(Question.bank_id)
    )
    return {bank: n for bank, n in rows}


def replace_questions(db: TenantSession, bank_id: uuid.UUID, rows: list[Question]) -> None:
    db.execute(
        delete(Question).where(Question.tenant_id == db.tenant_id, Question.bank_id == bank_id)
    )
    db.add_all(rows)
    db.flush()


# ---------------------------------------------------------------------------- courseware


def replace_files(db: TenantSession, courseware_id: uuid.UUID, files: list[dict[str, Any]]) -> None:
    db.execute(
        delete(CoursewareFile).where(
            CoursewareFile.tenant_id == db.tenant_id, CoursewareFile.courseware_id == courseware_id
        )
    )
    if files:
        db.execute(
            insert(CoursewareFile),
            [
                {
                    "tenant_id": db.tenant_id,
                    "courseware_id": courseware_id,
                    "path": f["path"],
                    "size": f["size"],
                    "media_type": f["type"],
                    "sha256": f["sha256"],
                }
                for f in files
            ],
        )


def file(db: TenantSession, courseware_id: uuid.UUID, path: str) -> CoursewareFile | None:
    return db.scalars(
        select(CoursewareFile).where(
            CoursewareFile.tenant_id == db.tenant_id,
            CoursewareFile.courseware_id == courseware_id,
            CoursewareFile.path == path,
        )
    ).one_or_none()


def package_states(db: TenantSession, attempt_id: uuid.UUID) -> Sequence[PackageState]:
    return db.scalars(
        select(PackageState).where(
            PackageState.tenant_id == db.tenant_id, PackageState.attempt_id == attempt_id
        )
    ).all()


def add_flag(db: TenantSession, attempt_id: uuid.UUID, code: str, now: datetime) -> None:
    db.execute(
        insert(AttemptFlag)
        .values(id=uuid.uuid4(), tenant_id=db.tenant_id, attempt_id=attempt_id, code=code, at=now)
        .on_conflict_do_nothing()
    )


def flags(db: TenantSession, course_id: uuid.UUID) -> Sequence[tuple[AttemptFlag, uuid.UUID, str]]:
    """Flags nobody has checked yet, with the enrolment and the step's title."""
    rows = db.execute(
        select(AttemptFlag, StepAttempt.enrolment_id, CourseStep.title)
        .join(
            StepAttempt,
            and_(
                StepAttempt.tenant_id == AttemptFlag.tenant_id,
                StepAttempt.id == AttemptFlag.attempt_id,
            ),
        )
        .join(
            CourseStep,
            and_(
                CourseStep.tenant_id == StepAttempt.tenant_id, CourseStep.id == StepAttempt.step_id
            ),
        )
        .join(
            Enrolment,
            and_(
                Enrolment.tenant_id == StepAttempt.tenant_id,
                Enrolment.id == StepAttempt.enrolment_id,
            ),
        )
        .where(
            AttemptFlag.tenant_id == db.tenant_id,
            AttemptFlag.reviewed_at.is_(None),
            Enrolment.course_id == course_id,
        )
        .order_by(AttemptFlag.at)
        .limit(1000)
    ).all()
    return [(f, e, t) for f, e, t in rows]


def end_launches(
    db: TenantSession,
    now: datetime,
    *,
    viewer_ref: str | None = None,
    attempt_id: uuid.UUID | None = None,
    launch_id: uuid.UUID | None = None,
) -> None:
    q = update(LaunchSession).where(
        LaunchSession.tenant_id == db.tenant_id, LaunchSession.ended_at.is_(None)
    )
    if viewer_ref is not None:
        q = q.where(LaunchSession.viewer_ref == viewer_ref)
    if attempt_id is not None:
        q = q.where(LaunchSession.attempt_id == attempt_id)
    if launch_id is not None:
        q = q.where(LaunchSession.id == launch_id)
    db.execute(q.values(ended_at=now, viewer_name=""))


def forget_sessions(db: TenantSession, before: datetime) -> None:
    db.execute(
        delete(LaunchSession).where(
            LaunchSession.tenant_id == db.tenant_id, LaunchSession.expires_at < before
        )
    )
    db.execute(
        delete(PlaySession).where(
            PlaySession.tenant_id == db.tenant_id, PlaySession.last_beat_at < before
        )
    )


# ---------------------------------------------------------------------------- video


def captions(db: TenantSession, video_ids: Iterable[uuid.UUID]) -> Sequence[VideoCaption]:
    return db.scalars(
        select(VideoCaption)
        .where(VideoCaption.tenant_id == db.tenant_id, VideoCaption.video_id.in_(list(video_ids)))
        .order_by(VideoCaption.language)
    ).all()


def save_captions(db: TenantSession, row: dict[str, Any]) -> None:
    values = {"tenant_id": db.tenant_id, **row}
    db.execute(
        insert(VideoCaption)
        .values(**values)
        .on_conflict_do_update(
            index_elements=["video_id", "language"],
            set_={k: values[k] for k in ("cues", "added_by_ref", "updated_at")},
        )
    )


def end_plays(db: TenantSession, viewer_ref: str, now: datetime) -> None:
    db.execute(
        update(PlaySession)
        .where(
            PlaySession.tenant_id == db.tenant_id,
            PlaySession.viewer_ref == viewer_ref,
            PlaySession.ended_at.is_(None),
        )
        .values(ended_at=now)
    )


def meter(db: TenantSession, day: date, name: str, amount: float) -> None:
    row = insert(UsageDay).values(tenant_id=db.tenant_id, day=day, meter=name, amount=amount)
    db.execute(
        row.on_conflict_do_update(
            index_elements=["tenant_id", "day", "meter"],
            set_={"amount": UsageDay.amount + row.excluded.amount},
        )
    )


def usage(db: TenantSession, since: date) -> Sequence[UsageDay]:
    return db.scalars(
        select(UsageDay)
        .where(UsageDay.tenant_id == db.tenant_id, UsageDay.day >= since)
        .order_by(UsageDay.day.desc(), UsageDay.meter)
    ).all()


# ---------------------------------------------------------------------------- people


def people(db: TenantSession, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, User]:
    rows = db.scalars(select(User).where(User.tenant_id == db.tenant_id, User.id.in_(list(ids))))
    return {u.id: u for u in rows}


def people_by_login(db: TenantSession, logins: set[str]) -> dict[str, User]:
    rows = db.scalars(
        select(User).where(User.tenant_id == db.tenant_id, func.lower(User.login_id).in_(logins))
    )
    return {u.login_id.lower(): u for u in rows}


def matching_people(db: TenantSession, rule: EnrolmentRule) -> Sequence[User]:
    """People who can take courses and meet every condition of the rule."""
    q = select(User).where(User.tenant_id == db.tenant_id, User.status.in_(("active", "invited")))
    for column, wanted in (
        (User.work_role, rule.work_roles),
        (User.department, rule.departments),
        (User.location, rule.locations),
    ):
        if wanted:
            q = q.where(func.lower(column).in_([w.lower() for w in wanted]))
    if rule.hired_from:
        q = q.where(User.hired_on >= rule.hired_from)
    return db.scalars(q.order_by(User.display_name, User.id)).all()


def group_by_name(db: TenantSession, name: str) -> Group | None:
    return db.scalars(
        select(Group).where(Group.tenant_id == db.tenant_id, Group.name == name)
    ).one_or_none()


def members(
    db: TenantSession, group_ids: Iterable[uuid.UUID] | None = None
) -> Sequence[GroupMember]:
    q = select(GroupMember).where(GroupMember.tenant_id == db.tenant_id)
    if group_ids is not None:
        q = q.where(GroupMember.group_id.in_(list(group_ids)))
    return db.scalars(q).all()


def groups_of(db: TenantSession, user_id: uuid.UUID, *, teaches: bool = False) -> set[uuid.UUID]:
    return set(
        db.scalars(
            select(GroupMember.group_id).where(
                GroupMember.tenant_id == db.tenant_id,
                GroupMember.user_id == user_id,
                GroupMember.teaches.is_(teaches),
            )
        )
    )


def learners_of(db: TenantSession, teacher_id: uuid.UUID) -> set[uuid.UUID]:
    groups = groups_of(db, teacher_id, teaches=True)
    return {m.user_id for m in members(db, groups) if not m.teaches} - {teacher_id}


def replace_members(db: TenantSession, group_id: uuid.UUID, rows: list[GroupMember]) -> None:
    db.execute(
        delete(GroupMember).where(
            GroupMember.tenant_id == db.tenant_id, GroupMember.group_id == group_id
        )
    )
    db.add_all(rows)
    db.flush()


# ---------------------------------------------------------------------------- paths


def path_courses(
    db: TenantSession, path_ids: Iterable[uuid.UUID] | None = None
) -> dict[uuid.UUID, list[uuid.UUID]]:
    q = select(PathCourse).where(PathCourse.tenant_id == db.tenant_id)
    if path_ids is not None:
        q = q.where(PathCourse.path_id.in_(list(path_ids)))
    out: dict[uuid.UUID, list[uuid.UUID]] = {}
    for row in db.scalars(q.order_by(PathCourse.path_id, PathCourse.position)):
        out.setdefault(row.path_id, []).append(row.course_id)
    return out


def replace_path_courses(db: TenantSession, path_id: uuid.UUID, courses: list[uuid.UUID]) -> None:
    db.execute(
        delete(PathCourse).where(
            PathCourse.tenant_id == db.tenant_id, PathCourse.path_id == path_id
        )
    )
    db.add_all(
        PathCourse(tenant_id=db.tenant_id, path_id=path_id, course_id=c, position=i)
        for i, c in enumerate(courses)
    )
    db.flush()


def paths_by_code(db: TenantSession, codes: set[str]) -> dict[str, LearningPath]:
    rows = db.scalars(
        select(LearningPath).where(
            LearningPath.tenant_id == db.tenant_id, LearningPath.code.in_(codes)
        )
    )
    return {p.code: p for p in rows}


def path_members(
    db: TenantSession, *, path_id: uuid.UUID | None = None, user_id: uuid.UUID | None = None
) -> Sequence[PathMember]:
    q = select(PathMember).where(PathMember.tenant_id == db.tenant_id)
    if path_id:
        q = q.where(PathMember.path_id == path_id)
    if user_id:
        q = q.where(PathMember.user_id == user_id)
    return db.scalars(q).all()


def join_path(
    db: TenantSession, path_id: uuid.UUID, user_id: uuid.UUID, due_on: date | None
) -> bool:
    done = db.execute(
        insert(PathMember)
        .values(tenant_id=db.tenant_id, path_id=path_id, user_id=user_id, due_on=due_on)
        .on_conflict_do_nothing()
        .returning(PathMember.user_id)
    )
    return done.first() is not None


# ---------------------------------------------------------------------------- enrolments


def add_enrolment(db: TenantSession, row: dict[str, Any]) -> uuid.UUID | None:
    """The new id, or nothing if the person already has or had this course."""
    return db.scalar(
        insert(Enrolment)
        .values(id=uuid.uuid4(), tenant_id=db.tenant_id, **row)
        .on_conflict_do_nothing(
            index_elements=["tenant_id", "user_id", "course_id"],
            index_where=text("replaced_at IS NULL"),
        )
        .returning(Enrolment.id)
    )


def enrolment(
    db: TenantSession, user_id: uuid.UUID, course_id: uuid.UUID, *, lock: bool = False
) -> Enrolment | None:
    q = select(Enrolment).where(
        Enrolment.tenant_id == db.tenant_id,
        Enrolment.user_id == user_id,
        Enrolment.course_id == course_id,
        Enrolment.replaced_at.is_(None),
    )
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def enrolments(
    db: TenantSession,
    *,
    user_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    removed: bool = False,
) -> Sequence[Enrolment]:
    q = select(Enrolment).where(
        Enrolment.tenant_id == db.tenant_id, Enrolment.replaced_at.is_(None)
    )
    if user_id:
        q = q.where(Enrolment.user_id == user_id)
    if course_id:
        q = q.where(Enrolment.course_id == course_id)
    if not removed:
        q = q.where(Enrolment.removed_at.is_(None))
    return db.scalars(q.order_by(Enrolment.created_at, Enrolment.id)).all()


def enrolment_counts(db: TenantSession) -> dict[uuid.UUID, tuple[int, int]]:
    """People on each course, and how many finished."""
    rows = db.execute(
        select(Enrolment.course_id, func.count(), func.count(Enrolment.completed_at))
        .where(
            Enrolment.tenant_id == db.tenant_id,
            Enrolment.removed_at.is_(None),
            Enrolment.replaced_at.is_(None),
        )
        .group_by(Enrolment.course_id)
    )
    return {c: (n, done) for c, n, done in rows}


def courses_finished(db: TenantSession, user_id: uuid.UUID) -> set[uuid.UUID]:
    """In any round: taking a course again does not close the courses that need it."""
    return set(
        db.scalars(
            select(Enrolment.course_id).where(
                Enrolment.tenant_id == db.tenant_id,
                Enrolment.user_id == user_id,
                Enrolment.completed_at.is_not(None),
            )
        )
    )


def due_between(db: TenantSession, first: date, last: date) -> Sequence[tuple[Enrolment, User]]:
    rows = db.execute(
        select(Enrolment, User)
        .join(User, and_(User.tenant_id == Enrolment.tenant_id, User.id == Enrolment.user_id))
        .join(
            Course,
            and_(Course.tenant_id == Enrolment.tenant_id, Course.id == Enrolment.course_id),
        )
        .where(
            Enrolment.tenant_id == db.tenant_id,
            Enrolment.due_on.between(first, last),
            Enrolment.completed_at.is_(None),
            Enrolment.removed_at.is_(None),
            Course.archived_at.is_(None),
            User.status == "active",
            User.email.is_not(None),
        )
    ).all()
    return [(e, u) for e, u in rows]


def note_reminder(
    db: TenantSession, enrolment_id: uuid.UUID, kind: str, due_on: date, now: datetime
) -> bool:
    done = db.execute(
        insert(Reminder)
        .values(
            tenant_id=db.tenant_id, enrolment_id=enrolment_id, kind=kind, due_on=due_on, sent_at=now
        )
        .on_conflict_do_nothing()
        .returning(Reminder.enrolment_id)
    )
    return done.first() is not None


# ---------------------------------------------------------------------------- attempts


def attempts(
    db: TenantSession,
    enrolment_id: uuid.UUID,
    step_key: uuid.UUID | None = None,
    *,
    lock: bool = False,
) -> Sequence[StepAttempt]:
    q = select(StepAttempt).where(
        StepAttempt.tenant_id == db.tenant_id, StepAttempt.enrolment_id == enrolment_id
    )
    if step_key:
        q = q.where(StepAttempt.step_key == step_key)
    q = q.order_by(StepAttempt.step_key, StepAttempt.number)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).all()


def uncounted(db: TenantSession, limit: int = 2000) -> set[uuid.UUID]:
    """Enrolments with an attempt that changed since it was last counted."""
    return set(
        db.scalars(
            select(StepAttempt.enrolment_id)
            .where(StepAttempt.tenant_id == db.tenant_id, StepAttempt.counted_at.is_(None))
            .limit(limit)
        )
    )


def progress(
    db: TenantSession, enrolment_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, dict[uuid.UUID, StepProgress]]:
    out: dict[uuid.UUID, dict[uuid.UUID, StepProgress]] = {}
    for row in db.scalars(
        select(StepProgress).where(
            StepProgress.tenant_id == db.tenant_id,
            StepProgress.enrolment_id.in_(list(enrolment_ids)),
        )
    ):
        out.setdefault(row.enrolment_id, {})[row.step_key] = row
    return out


# ---------------------------------------------------------------------------- submissions


def submissions_for(db: TenantSession, attempt_ids: Iterable[uuid.UUID]) -> Sequence[Submission]:
    return db.scalars(
        select(Submission)
        .where(Submission.tenant_id == db.tenant_id, Submission.attempt_id.in_(list(attempt_ids)))
        .order_by(Submission.submitted_at.desc())
    ).all()


def submissions_by(
    db: TenantSession, user_ids: Iterable[uuid.UUID], *, state: str | None = None
) -> Sequence[Submission]:
    q = select(Submission).where(
        Submission.tenant_id == db.tenant_id, Submission.user_id.in_(list(user_ids))
    )
    if state:
        q = q.where(Submission.state == state)
    return db.scalars(q.order_by(Submission.submitted_at).limit(500)).all()


def last_activity(db: TenantSession, enrolment_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Any]:
    rows = db.execute(
        select(StepAttempt.enrolment_id, func.max(StepAttempt.changed_at))
        .where(
            StepAttempt.tenant_id == db.tenant_id,
            StepAttempt.enrolment_id.in_(list(enrolment_ids)),
        )
        .group_by(StepAttempt.enrolment_id)
    )
    return {e: at for e, at in rows}
