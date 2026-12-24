"""Queries for what training changed. Every count leaves out people under 18."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Row, and_, cast, delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.types import String as SqlString

from app.core.db import TenantSession
from app.core.security import utcnow
from app.models import (
    Checklist,
    CourseStep,
    CourseVersion,
    Enrolment,
    KnowledgeEvent,
    KnowledgeNeed,
    Kpi,
    KpiValue,
    Nudge,
    Observation,
    Report,
    ReportReader,
    StepAttempt,
    StepGuide,
    Survey,
    SurveyAnswer,
    SurveyReceipt,
    User,
)
from app.repositories.rows import every, one, some

__all__ = ["every", "one", "some"]

_ADULT = and_(
    User.tenant_id == Enrolment.tenant_id, User.id == Enrolment.user_id, User.is_minor.is_(False)
)

# ---------------------------------------------------------------------------- surveys


def survey(db: TenantSession, course_id: uuid.UUID, *, lock: bool = False) -> Survey | None:
    q = select(Survey).where(Survey.tenant_id == db.tenant_id, Survey.course_id == course_id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def answered(db: TenantSession, survey_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    return db.get(SurveyReceipt, (survey_id, user_id)) is not None


def release(db: TenantSession, survey_id: uuid.UUID, minimum: int, day: date) -> None:
    """Let waiting answers into the figures once there are enough. Call with the survey locked."""
    waiting = and_(
        SurveyAnswer.tenant_id == db.tenant_id,
        SurveyAnswer.survey_id == survey_id,
        SurveyAnswer.released_on.is_(None),
    )
    if (db.scalar(select(func.count()).where(waiting)) or 0) >= minimum:
        db.execute(update(SurveyAnswer).where(waiting).values(released_on=day))


def survey_answers(
    db: TenantSession, first: date, last: date, course_id: uuid.UUID | None = None
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """By course."""
    q = (
        select(Survey.course_id, SurveyAnswer.answers)
        .join(
            Survey,
            and_(Survey.tenant_id == SurveyAnswer.tenant_id, Survey.id == SurveyAnswer.survey_id),
        )
        .where(
            SurveyAnswer.tenant_id == db.tenant_id, SurveyAnswer.released_on.between(first, last)
        )
    )
    if course_id:
        q = q.where(Survey.course_id == course_id)
    out: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for course, answers in db.execute(q):
        out.setdefault(course, []).append(answers)
    return out


# ---------------------------------------------------------------------------- rounds


def rounds(db: TenantSession, column: str, first: datetime, last: datetime) -> dict[uuid.UUID, int]:
    """Rounds started or completed, by course."""
    at = getattr(Enrolment, column)
    rows = db.execute(
        select(Enrolment.course_id, func.count())
        .join(User, _ADULT)
        .where(Enrolment.tenant_id == db.tenant_id, at >= first, at < last)
        .group_by(Enrolment.course_id)
    )
    return {c: n for c, n in rows}


def departments(
    db: TenantSession, course_id: uuid.UUID, first: datetime, last: datetime
) -> dict[str | None, int]:
    name = func.nullif(func.btrim(User.department), "")
    rows = db.execute(
        select(name, func.count())
        .select_from(Enrolment)
        .join(User, _ADULT)
        .where(
            Enrolment.tenant_id == db.tenant_id, Enrolment.course_id == course_id,
            Enrolment.completed_at >= first, Enrolment.completed_at < last,
        )
        .group_by(name)
    )  # fmt: skip
    return {n: count for n, count in rows}


# ---------------------------------------------------------------------------- quizzes


def quiz_steps(
    db: TenantSession, course_id: uuid.UUID | None = None
) -> Sequence[Row[CourseStep, int, uuid.UUID]]:
    q = (
        select(CourseStep, CourseVersion.number, CourseVersion.course_id)
        .join(
            CourseVersion,
            and_(
                CourseVersion.tenant_id == CourseStep.tenant_id,
                CourseVersion.id == CourseStep.version_id,
            ),
        )
        .where(
            CourseStep.tenant_id == db.tenant_id,
            CourseStep.kind == "quiz",
            CourseVersion.state != "draft",
        )
        .order_by(CourseVersion.number.desc(), CourseStep.position)
    )
    if course_id:
        q = q.where(CourseVersion.course_id == course_id)
    return db.execute(q).all()


def first_attempts(db: TenantSession, step_ids: Iterable[uuid.UUID]) -> Sequence[StepAttempt]:
    """The first finished attempt of each round at each step."""
    return db.scalars(
        select(StepAttempt)
        .join(
            Enrolment,
            and_(
                Enrolment.tenant_id == StepAttempt.tenant_id,
                Enrolment.id == StepAttempt.enrolment_id,
            ),
        )
        .join(User, _ADULT)
        .where(
            StepAttempt.tenant_id == db.tenant_id,
            StepAttempt.step_id.in_(list(step_ids)),
            StepAttempt.completed.is_(True),
        )
        .distinct(StepAttempt.enrolment_id, StepAttempt.step_key)
        .order_by(StepAttempt.enrolment_id, StepAttempt.step_key, StepAttempt.number)
    ).all()


# ---------------------------------------------------------------------------- guides at work


def course_guides(db: TenantSession, course_id: uuid.UUID) -> set[uuid.UUID]:
    """Linked to any version that people could take."""
    return set(
        db.scalars(
            select(StepGuide.guide_id)
            .join(
                CourseStep,
                and_(
                    CourseStep.tenant_id == StepGuide.tenant_id, CourseStep.id == StepGuide.step_id
                ),
            )
            .join(
                CourseVersion,
                and_(
                    CourseVersion.tenant_id == CourseStep.tenant_id,
                    CourseVersion.id == CourseStep.version_id,
                ),
            )
            .where(
                StepGuide.tenant_id == db.tenant_id,
                CourseVersion.course_id == course_id,
                CourseVersion.state != "draft",
            )
        )
    )


def used_guides(
    db: TenantSession, course_id: uuid.UUID, guides: Iterable[uuid.UUID], first: datetime,
    last: datetime, within: timedelta,
) -> Sequence[Row[uuid.UUID, bool, bool]]:  # fmt: skip
    """For each person who finished: did they open one of the guides before, and after?"""
    objects = [str(g) for g in guides]

    def opened(since: Any, until: Any) -> Any:
        return func.coalesce(
            func.bool_or(
                exists().where(
                    KnowledgeEvent.tenant_id == Enrolment.tenant_id,
                    KnowledgeEvent.actor == cast(User.actor_ref, SqlString),
                    KnowledgeEvent.object_id.in_(objects),
                    KnowledgeEvent.outcome == "answer",
                    KnowledgeEvent.at >= since,
                    KnowledgeEvent.at < until,
                )
            ),
            False,
        )

    done = Enrolment.completed_at
    return db.execute(
        select(Enrolment.user_id, opened(done - within, done), opened(done, done + within))
        .join(User, _ADULT)
        .where(
            Enrolment.tenant_id == db.tenant_id, Enrolment.course_id == course_id,
            done >= first, done < last,
        )
        .group_by(Enrolment.user_id)
    ).all()  # fmt: skip


def outcomes(db: TenantSession, first: datetime, last: datetime) -> dict[str, int]:
    rows = db.execute(
        select(KnowledgeEvent.outcome, func.count())
        .where(
            KnowledgeEvent.tenant_id == db.tenant_id,
            KnowledgeEvent.at >= first,
            KnowledgeEvent.at < last,
        )
        .group_by(KnowledgeEvent.outcome)
    )
    return {o: n for o, n in rows if o}


def needs(db: TenantSession, first: datetime, last: datetime) -> Sequence[Row[str, Any, str, int]]:
    about = func.coalesce(
        *(KnowledgeNeed.context[k].astext for k in ("task_id", "situation_code", "screen_id")), ""
    )
    return db.execute(
        select(KnowledgeNeed.reason, about, KnowledgeNeed.language, func.count())
        .where(
            KnowledgeNeed.tenant_id == db.tenant_id,
            KnowledgeNeed.at >= first,
            KnowledgeNeed.at < last,
        )
        .group_by(KnowledgeNeed.reason, about, KnowledgeNeed.language)
        .order_by(func.count().desc(), KnowledgeNeed.reason, about, KnowledgeNeed.language)
    ).all()


# ---------------------------------------------------------------------------- observations


def checklists(db: TenantSession, course_id: uuid.UUID | None = None) -> Sequence[Checklist]:
    q = select(Checklist).where(Checklist.tenant_id == db.tenant_id)
    # A report shows what was observed with a checklist that is no longer in use, too.
    q = (
        q.where(Checklist.course_id == course_id)
        if course_id
        else q.where(Checklist.archived_at.is_(None))
    )
    return db.scalars(q.order_by(Checklist.title, Checklist.id)).all()


def observed(
    db: TenantSession, checklist_ids: Iterable[uuid.UUID], first: date, last: date
) -> Sequence[Observation]:
    """Oldest first."""
    return db.scalars(
        select(Observation)
        .join(
            User,
            and_(
                User.tenant_id == Observation.tenant_id,
                User.id == Observation.user_id,
                User.is_minor.is_(False),
            ),
        )
        .where(
            Observation.tenant_id == db.tenant_id,
            Observation.checklist_id.in_(list(checklist_ids)),
            Observation.day.between(first, last),
        )
        .order_by(Observation.day, Observation.created_at, Observation.id)
    ).all()


def observations_of(db: TenantSession, user_id: uuid.UUID) -> Sequence[Observation]:
    return db.scalars(
        select(Observation)
        .where(Observation.tenant_id == db.tenant_id, Observation.user_id == user_id)
        .order_by(Observation.day.desc(), Observation.created_at.desc())
        .limit(100)
    ).all()


def observation_counts(db: TenantSession, user_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, int]:
    rows = db.execute(
        select(Observation.user_id, func.count())
        .where(Observation.tenant_id == db.tenant_id, Observation.user_id.in_(list(user_ids)))
        .group_by(Observation.user_id)
    )
    return {u: n for u, n in rows}


def finished_on(
    db: TenantSession, course_id: uuid.UUID, user_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
    """When each person first finished the course."""
    rows = db.execute(
        select(Enrolment.user_id, func.min(Enrolment.completed_at))
        .where(
            Enrolment.tenant_id == db.tenant_id,
            Enrolment.course_id == course_id,
            Enrolment.user_id.in_(list(user_ids)),
            Enrolment.completed_at.is_not(None),
        )
        .group_by(Enrolment.user_id)
    )
    return {u: at for u, at in rows if at}


# ---------------------------------------------------------------------------- the team


def unfinished(db: TenantSession, user_ids: Iterable[uuid.UUID]) -> Sequence[Enrolment]:
    return db.scalars(
        select(Enrolment).where(
            Enrolment.tenant_id == db.tenant_id,
            Enrolment.user_id.in_(list(user_ids)),
            Enrolment.completed_at.is_(None),
            Enrolment.removed_at.is_(None),
            Enrolment.replaced_at.is_(None),
        )
    ).all()


def failures(
    db: TenantSession, enrolment_ids: Iterable[uuid.UUID]
) -> Sequence[Row[uuid.UUID, uuid.UUID, int]]:
    """Quizzes that somebody tried and never passed: the round, the step's key and the tries."""
    return db.execute(
        select(StepAttempt.enrolment_id, StepAttempt.step_key, func.count())
        .join(
            CourseStep,
            and_(
                CourseStep.tenant_id == StepAttempt.tenant_id, CourseStep.id == StepAttempt.step_id
            ),
        )
        .where(
            StepAttempt.tenant_id == db.tenant_id,
            StepAttempt.enrolment_id.in_(list(enrolment_ids)),
            StepAttempt.completed.is_(True),
            CourseStep.kind == "quiz",
        )
        .group_by(StepAttempt.enrolment_id, StepAttempt.step_key)
        .having(func.bool_and(StepAttempt.passed.is_(False)))
    ).all()


def nudges(db: TenantSession, enrolment_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, datetime]:
    rows = db.execute(
        select(Nudge.enrolment_id, func.max(Nudge.at))
        .where(Nudge.tenant_id == db.tenant_id, Nudge.enrolment_id.in_(list(enrolment_ids)))
        .group_by(Nudge.enrolment_id)
    )
    return {e: at for e, at in rows}


# ---------------------------------------------------------------------------- business figures


def kpis(db: TenantSession, course_id: uuid.UUID | None = None) -> Sequence[Kpi]:
    q = select(Kpi).where(Kpi.tenant_id == db.tenant_id)
    if course_id:
        q = q.where(Kpi.course_id == course_id)
    return db.scalars(q.order_by(Kpi.name, Kpi.id)).all()


def kpi_values(
    db: TenantSession, kpi_ids: Iterable[uuid.UUID], first: date, last: date
) -> dict[uuid.UUID, list[KpiValue]]:
    out: dict[uuid.UUID, list[KpiValue]] = {}
    for v in db.scalars(
        select(KpiValue)
        .where(
            KpiValue.tenant_id == db.tenant_id,
            KpiValue.kpi_id.in_(list(kpi_ids)),
            KpiValue.month.between(first, last),
        )
        .order_by(KpiValue.month)
    ):
        out.setdefault(v.kpi_id, []).append(v)
    return out


def set_value(db: TenantSession, kpi_id: uuid.UUID, month: date, value: float) -> bool:
    """False: it already was so."""
    q = insert(KpiValue).values(tenant_id=db.tenant_id, kpi_id=kpi_id, month=month, value=value)
    done = db.execute(
        q.on_conflict_do_update(
            index_elements=["kpi_id", "month"],
            set_={"value": value},
            where=KpiValue.value != value,
        ).returning(KpiValue.kpi_id)
    )
    return done.first() is not None


# ---------------------------------------------------------------------------- reports as files


def reports(db: TenantSession, limit: int = 50) -> Sequence[Report]:
    return db.scalars(
        select(Report)
        .where(Report.tenant_id == db.tenant_id)
        .order_by(Report.created_at.desc(), Report.id)
        .limit(limit)
    ).all()


def add_report(
    db: TenantSession, quarter: str, by_ref: str, *, scheduled: bool
) -> uuid.UUID | None:
    """None when the scheduled report of this quarter exists already."""
    now = utcnow()
    return db.scalar(
        insert(Report)
        .values(
            id=uuid.uuid4(), tenant_id=db.tenant_id, quarter=quarter, scheduled=scheduled,
            by_ref=by_ref, created_at=now, updated_at=now,
        )
        .on_conflict_do_nothing()
        .returning(Report.id)
    )  # fmt: skip


def readers(db: TenantSession) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .join(
                ReportReader,
                (ReportReader.tenant_id == User.tenant_id) & (ReportReader.user_id == User.id),
            )
            .where(ReportReader.tenant_id == db.tenant_id)
            .order_by(User.display_name, User.id)
        )
    )


def set_readers(db: TenantSession, user_ids: Iterable[uuid.UUID]) -> None:
    db.execute(delete(ReportReader).where(ReportReader.tenant_id == db.tenant_id))
    db.add_all(ReportReader(tenant_id=db.tenant_id, user_id=u) for u in user_ids)
    db.flush()
