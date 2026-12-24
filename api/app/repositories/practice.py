"""Queries for scenarios, attempts and readiness."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime

from sqlalchemy import delete, func, select, update

from app.core.db import TenantSession
from app.models import (
    Course,
    CourseStep,
    CourseVersion,
    PathCourse,
    Scenario,
    ScenarioAttempt,
    ScenarioGuide,
    ScenarioVersion,
    StepGuide,
)


def by_code(db: TenantSession, code: str) -> Scenario | None:
    return db.scalars(
        select(Scenario).where(Scenario.tenant_id == db.tenant_id, Scenario.code == code)
    ).one_or_none()


def versions(
    db: TenantSession, scenario_ids: Iterable[uuid.UUID] | None = None, *states: str
) -> Sequence[ScenarioVersion]:
    """Newest first."""
    q = select(ScenarioVersion).where(ScenarioVersion.tenant_id == db.tenant_id)
    if scenario_ids is not None:
        q = q.where(ScenarioVersion.scenario_id.in_(list(scenario_ids)))
    if states:
        q = q.where(ScenarioVersion.state.in_(states))
    return db.scalars(q.order_by(ScenarioVersion.number.desc(), ScenarioVersion.id)).all()


def citing(db: TenantSession, guide_id: uuid.UUID) -> Sequence[ScenarioVersion]:
    """Published scenarios that cite this guide."""
    return db.scalars(
        select(ScenarioVersion)
        .where(
            ScenarioVersion.tenant_id == db.tenant_id,
            ScenarioVersion.state == "published",
            ScenarioVersion.id.in_(
                select(ScenarioGuide.version_id).where(
                    ScenarioGuide.tenant_id == db.tenant_id, ScenarioGuide.guide_id == guide_id
                )
            ),
        )
        .order_by(ScenarioVersion.title)
    ).all()


def replace_guides(db: TenantSession, version_id: uuid.UUID, guide_ids: set[uuid.UUID]) -> None:
    db.execute(
        delete(ScenarioGuide).where(
            ScenarioGuide.tenant_id == db.tenant_id, ScenarioGuide.version_id == version_id
        )
    )
    db.add_all(
        ScenarioGuide(tenant_id=db.tenant_id, version_id=version_id, guide_id=g)
        for g in sorted(guide_ids)
    )
    db.flush()


# ---------------------------------------------------------------------------- attempts


def open_attempt(
    db: TenantSession, user_id: uuid.UUID, version_id: uuid.UUID, mode: str
) -> ScenarioAttempt | None:
    return db.scalars(
        select(ScenarioAttempt).where(
            ScenarioAttempt.tenant_id == db.tenant_id,
            ScenarioAttempt.user_id == user_id,
            ScenarioAttempt.version_id == version_id,
            ScenarioAttempt.mode == mode,
            ScenarioAttempt.state == "open",
        )
    ).one_or_none()


def end_open(db: TenantSession, version_id: uuid.UUID, now: datetime) -> None:
    db.execute(
        update(ScenarioAttempt)
        .where(
            ScenarioAttempt.tenant_id == db.tenant_id,
            ScenarioAttempt.version_id == version_id,
            ScenarioAttempt.state == "open",
        )
        .values(state="ended", finished_at=now, row_version=ScenarioAttempt.row_version + 1)
        .execution_options(synchronize_session=False)
    )


def records(
    db: TenantSession, user_id: uuid.UUID
) -> dict[tuple[uuid.UUID, str], tuple[int, int | None, bool]]:
    """By scenario and mode: finished attempts, best score, and whether one passed."""
    rows = db.execute(
        select(
            ScenarioVersion.scenario_id,
            ScenarioAttempt.mode,
            func.count(),
            func.max(ScenarioAttempt.score),
            func.bool_or(ScenarioAttempt.passed),
        )
        .join(
            ScenarioVersion,
            (ScenarioVersion.tenant_id == ScenarioAttempt.tenant_id)
            & (ScenarioVersion.id == ScenarioAttempt.version_id),
        )
        .where(
            ScenarioAttempt.tenant_id == db.tenant_id,
            ScenarioAttempt.user_id == user_id,
            ScenarioAttempt.state == "finished",
        )
        .group_by(ScenarioVersion.scenario_id, ScenarioAttempt.mode)
    )
    return {(s, m): (n, best, bool(ok)) for s, m, n, best, ok in rows}


def attempt_counts(db: TenantSession) -> dict[uuid.UUID, int]:
    rows = db.execute(
        select(ScenarioVersion.scenario_id, func.count())
        .join(
            ScenarioAttempt,
            (ScenarioVersion.tenant_id == ScenarioAttempt.tenant_id)
            & (ScenarioVersion.id == ScenarioAttempt.version_id),
        )
        .where(ScenarioVersion.tenant_id == db.tenant_id, ScenarioAttempt.state == "finished")
        .group_by(ScenarioVersion.scenario_id)
    )
    return {s: n for s, n in rows}


# ---------------------------------------------------------------------------- readiness


def newest_courses(db: TenantSession) -> list[tuple[Course, CourseVersion]]:
    """Every open course with its published version, or its draft if there is none."""
    rows = db.execute(
        select(Course, CourseVersion)
        .join(
            CourseVersion,
            (CourseVersion.tenant_id == Course.tenant_id) & (CourseVersion.course_id == Course.id),
        )
        .where(
            Course.tenant_id == db.tenant_id,
            Course.archived_at.is_(None),
            CourseVersion.state.in_(("published", "draft")),
        )
        .order_by(CourseVersion.state)  # draft, then published, which wins
    )
    return list({c.id: (c, v) for c, v in rows}.values())


def guides_by_version(
    db: TenantSession, version_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, set[uuid.UUID]]:
    out: dict[uuid.UUID, set[uuid.UUID]] = {}
    for version, guide in db.execute(
        select(CourseStep.version_id, StepGuide.guide_id)
        .join(
            StepGuide,
            (StepGuide.tenant_id == CourseStep.tenant_id) & (StepGuide.step_id == CourseStep.id),
        )
        .where(CourseStep.tenant_id == db.tenant_id, CourseStep.version_id.in_(list(version_ids)))
    ):
        out.setdefault(version, set()).add(guide)
    return out


def path_courses(db: TenantSession) -> dict[uuid.UUID, list[uuid.UUID]]:
    out: dict[uuid.UUID, list[uuid.UUID]] = {}
    for path, course in db.execute(
        select(PathCourse.path_id, PathCourse.course_id)
        .where(PathCourse.tenant_id == db.tenant_id)
        .order_by(PathCourse.path_id, PathCourse.position)
    ):
        out.setdefault(path, []).append(course)
    return out
