"""Queries for projects, builds, review and change requests. Each filters by tenant too."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import defer

from app.core.db import TenantSession
from app.models import (
    Build,
    ChangeRequest,
    Deliverable,
    Project,
    ProjectBrief,
    ProjectEvent,
    ProjectStage,
    ProjectTask,
    ReleaseCheck,
    ReviewPin,
    ReviewReply,
    SignOff,
)


def projects(db: TenantSession) -> Sequence[Project]:
    return db.scalars(
        select(Project)
        .where(Project.tenant_id == db.tenant_id)
        .order_by(Project.number.desc())
        .limit(1000)
    ).all()


def briefs(db: TenantSession) -> Sequence[ProjectBrief]:
    """Forms that did not become a project yet."""
    return db.scalars(
        select(ProjectBrief)
        .where(ProjectBrief.tenant_id == db.tenant_id, ProjectBrief.project_id.is_(None))
        .order_by(ProjectBrief.updated_at.desc())
        .limit(200)
    ).all()


def stages(db: TenantSession, project_ids: Iterable[uuid.UUID]) -> Sequence[ProjectStage]:
    return db.scalars(
        select(ProjectStage)
        .where(
            ProjectStage.tenant_id == db.tenant_id, ProjectStage.project_id.in_(list(project_ids))
        )
        .order_by(ProjectStage.project_id, ProjectStage.position)
    ).all()


def stage_used(db: TenantSession, stage_id: uuid.UUID) -> bool:
    """Something in the project's past or plan points at this stage."""
    return any(
        db.scalar(
            select(model.id)
            .where(model.tenant_id == db.tenant_id, model.stage_id == stage_id)
            .limit(1)
        )
        for model in (ProjectTask, Build)
    )


def deliverables(db: TenantSession, project_ids: Iterable[uuid.UUID]) -> Sequence[Deliverable]:
    return db.scalars(
        select(Deliverable)
        .where(Deliverable.tenant_id == db.tenant_id, Deliverable.project_id.in_(list(project_ids)))
        .order_by(Deliverable.project_id, Deliverable.position, Deliverable.id)
    ).all()


def tasks(db: TenantSession, deliverable_ids: Iterable[uuid.UUID]) -> Sequence[ProjectTask]:
    return db.scalars(
        select(ProjectTask)
        .where(
            ProjectTask.tenant_id == db.tenant_id,
            ProjectTask.deliverable_id.in_(list(deliverable_ids)),
        )
        .order_by(ProjectTask.created_at, ProjectTask.id)
    ).all()


def alerted(db: TenantSession, task_id: uuid.UUID, level: int) -> None:
    """Not a change of the task, so its version stays."""
    db.execute(
        update(ProjectTask)
        .where(ProjectTask.tenant_id == db.tenant_id, ProjectTask.id == task_id)
        .values(alerted=level, row_version=ProjectTask.row_version)
        .execution_options(synchronize_session=False)
    )


def open_tasks(db: TenantSession) -> Sequence[tuple[ProjectTask, Deliverable, Project]]:
    """Unfinished tasks of running projects, the first due date first."""
    rows = db.execute(
        select(ProjectTask, Deliverable, Project)
        .join(
            Deliverable,
            (Deliverable.tenant_id == ProjectTask.tenant_id)
            & (Deliverable.id == ProjectTask.deliverable_id),
        )
        .join(
            Project,
            (Project.tenant_id == Deliverable.tenant_id) & (Project.id == Deliverable.project_id),
        )
        .where(
            ProjectTask.tenant_id == db.tenant_id,
            ProjectTask.done_at.is_(None),
            Project.state == "active",
        )
        .order_by(
            ProjectTask.due_on.nulls_last(), Project.number, Deliverable.position, ProjectTask.id
        )
    )
    return [(t, d, p) for t, d, p in rows]


def builds(db: TenantSession, deliverable_ids: Iterable[uuid.UUID]) -> Sequence[Build]:
    """Newest first, without their content."""
    return db.scalars(
        select(Build)
        .where(Build.tenant_id == db.tenant_id, Build.deliverable_id.in_(list(deliverable_ids)))
        .options(defer(Build.scenes), defer(Build.pages))
        .order_by(Build.deliverable_id, Build.number.desc())
    ).all()


def sign_offs(db: TenantSession, build_ids: Iterable[uuid.UUID]) -> Sequence[SignOff]:
    """Newest first."""
    return db.scalars(
        select(SignOff)
        .where(SignOff.tenant_id == db.tenant_id, SignOff.build_id.in_(list(build_ids)))
        .order_by(SignOff.at.desc(), SignOff.id)
    ).all()


def open_pins(db: TenantSession, deliverable_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, int]:
    rows = db.execute(
        select(Build.deliverable_id, func.count())
        .join(
            ReviewPin,
            (ReviewPin.tenant_id == Build.tenant_id) & (ReviewPin.build_id == Build.id),
        )
        .where(
            Build.tenant_id == db.tenant_id,
            Build.deliverable_id.in_(list(deliverable_ids)),
            ReviewPin.state == "open",
        )
        .group_by(Build.deliverable_id)
    )
    return {i: n for i, n in rows}


def open_client_pins(
    db: TenantSession, deliverable_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """Only what a client may know about: comments on shared builds that are not internal."""
    rows = db.execute(
        select(Build.deliverable_id, func.count())
        .join(
            ReviewPin,
            (ReviewPin.tenant_id == Build.tenant_id) & (ReviewPin.build_id == Build.id),
        )
        .where(
            Build.tenant_id == db.tenant_id,
            Build.deliverable_id.in_(list(deliverable_ids)),
            Build.shared_at.is_not(None),
            ReviewPin.internal.is_(False),
            ReviewPin.state == "open",
        )
        .group_by(Build.deliverable_id)
    )
    return {i: n for i, n in rows}


def pins(db: TenantSession, build_ids: Iterable[uuid.UUID]) -> Sequence[ReviewPin]:
    return db.scalars(
        select(ReviewPin)
        .where(ReviewPin.tenant_id == db.tenant_id, ReviewPin.build_id.in_(list(build_ids)))
        .order_by(ReviewPin.created_at, ReviewPin.id)
        .limit(5000)
    ).all()


def replies(db: TenantSession, pin_ids: Iterable[uuid.UUID]) -> Sequence[ReviewReply]:
    return db.scalars(
        select(ReviewReply)
        .where(ReviewReply.tenant_id == db.tenant_id, ReviewReply.pin_id.in_(list(pin_ids)))
        .order_by(ReviewReply.at, ReviewReply.id)
    ).all()


def changes(db: TenantSession, project_id: uuid.UUID) -> Sequence[ChangeRequest]:
    return db.scalars(
        select(ChangeRequest)
        .where(ChangeRequest.tenant_id == db.tenant_id, ChangeRequest.project_id == project_id)
        .order_by(ChangeRequest.number.desc())
    ).all()


def retainer_used(
    db: TenantSession, project_id: uuid.UUID, start: datetime, end: datetime
) -> float:
    return float(
        db.scalar(
            select(func.coalesce(func.sum(ChangeRequest.hours), 0)).where(
                ChangeRequest.tenant_id == db.tenant_id,
                ChangeRequest.project_id == project_id,
                ChangeRequest.billing == "retainer",
                ChangeRequest.state.in_(("approved", "started", "done")),
                ChangeRequest.decided_at >= start,
                ChangeRequest.decided_at < end,
            )
        )
        or 0
    )


def events(
    db: TenantSession, project_id: uuid.UUID, change_id: uuid.UUID | None = None, limit: int = 200
) -> Sequence[ProjectEvent]:
    q = select(ProjectEvent).where(
        ProjectEvent.tenant_id == db.tenant_id, ProjectEvent.project_id == project_id
    )
    if change_id:
        q = q.where(ProjectEvent.change_id == change_id)
    return db.scalars(q.order_by(ProjectEvent.at.desc(), ProjectEvent.id).limit(limit)).all()


def checks(db: TenantSession, build_id: uuid.UUID) -> dict[str, ReleaseCheck]:
    rows = db.scalars(
        select(ReleaseCheck).where(
            ReleaseCheck.tenant_id == db.tenant_id, ReleaseCheck.build_id == build_id
        )
    )
    return {r.code: r for r in rows}


def linked(
    db: TenantSession, *, course_id: uuid.UUID | None = None, guide_id: uuid.UUID | None = None
) -> Sequence[Deliverable]:
    """The open projects' deliverables that a course or guide belongs to."""
    q = (
        select(Deliverable)
        .join(
            Project,
            (Project.tenant_id == Deliverable.tenant_id) & (Project.id == Deliverable.project_id),
        )
        .where(Deliverable.tenant_id == db.tenant_id, Project.state != "closed")
    )
    q = q.where(
        Deliverable.course_id == course_id if course_id else Deliverable.guide_id == guide_id
    )
    return db.scalars(q).all()
