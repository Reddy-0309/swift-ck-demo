from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import ColumnElement, String, func, select, text
from sqlalchemy.dialects.postgresql import distinct_on

from app.core.db import TenantSession
from app.models import (
    Build,
    Defect,
    Deliverable,
    Lesson,
    Project,
    ProjectMeeting,
    ProjectMessage,
    ProjectTask,
    SharedLesson,
    TaskFile,
    TaskLink,
    TimeEntry,
    Upload,
)

# ---------------------------------------------------------------------------- talking


def messages(
    db: TenantSession, project_id: uuid.UUID, audience: str, before: datetime | None, limit: int
) -> Sequence[ProjectMessage]:
    """Newest first."""
    query = select(ProjectMessage).where(
        ProjectMessage.tenant_id == db.tenant_id,
        ProjectMessage.project_id == project_id,
        ProjectMessage.audience == audience,
    )
    if before:
        query = query.where(ProjectMessage.at < before)
    return db.scalars(
        query.order_by(ProjectMessage.at.desc(), ProjectMessage.id).limit(limit)
    ).all()


def meetings(
    db: TenantSession, project_id: uuid.UUID, *, shared: bool = False
) -> Sequence[ProjectMeeting]:
    """The latest meeting first. ``shared``: only what the client may read."""
    query = select(ProjectMeeting).where(
        ProjectMeeting.tenant_id == db.tenant_id, ProjectMeeting.project_id == project_id
    )
    if shared:
        query = query.where(ProjectMeeting.shared_at.is_not(None))
    return db.scalars(
        query.order_by(
            ProjectMeeting.held_on.desc(), ProjectMeeting.created_at.desc(), ProjectMeeting.id
        )
    ).all()


def tasks_from(db: TenantSession, meeting_ids: Iterable[uuid.UUID]) -> Sequence[ProjectTask]:
    return db.scalars(
        select(ProjectTask)
        .where(ProjectTask.tenant_id == db.tenant_id, ProjectTask.meeting_id.in_(list(meeting_ids)))
        .order_by(ProjectTask.created_at, ProjectTask.id)
    ).all()


# ---------------------------------------------------------------------------- dependencies


def needed(db: TenantSession, task_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, list[ProjectTask]]:
    """For each task, those that have to be finished first."""
    out: dict[uuid.UUID, list[ProjectTask]] = {}
    found = db.execute(
        select(TaskLink.task_id, ProjectTask)
        .join(
            ProjectTask,
            (ProjectTask.tenant_id == TaskLink.tenant_id) & (ProjectTask.id == TaskLink.needs_id),
        )
        .where(TaskLink.tenant_id == db.tenant_id, TaskLink.task_id.in_(list(task_ids)))
        .order_by(ProjectTask.due_on.nulls_last(), ProjectTask.title, ProjectTask.id)
    )
    for task_id, row in found:
        out.setdefault(task_id, []).append(row)
    return out


def links(db: TenantSession, project_id: uuid.UUID) -> Sequence[TaskLink]:
    return db.scalars(
        select(TaskLink)
        .join(
            ProjectTask,
            (ProjectTask.tenant_id == TaskLink.tenant_id) & (ProjectTask.id == TaskLink.task_id),
        )
        .join(
            Deliverable,
            (Deliverable.tenant_id == ProjectTask.tenant_id)
            & (Deliverable.id == ProjectTask.deliverable_id),
        )
        .where(TaskLink.tenant_id == db.tenant_id, Deliverable.project_id == project_id)
    ).all()


# ---------------------------------------------------------------------------- files


def file_counts(db: TenantSession, task_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, int]:
    found = db.execute(
        select(TaskFile.task_id, func.count())
        .where(TaskFile.tenant_id == db.tenant_id, TaskFile.task_id.in_(list(task_ids)))
        .group_by(TaskFile.task_id)
    )
    return {task: count for task, count in found}


def files(db: TenantSession, task_id: uuid.UUID) -> Sequence[tuple[TaskFile, Upload]]:
    found = db.execute(
        select(TaskFile, Upload)
        .join(Upload, (Upload.tenant_id == TaskFile.tenant_id) & (Upload.id == TaskFile.upload_id))
        .where(TaskFile.tenant_id == db.tenant_id, TaskFile.task_id == task_id)
        .order_by(TaskFile.at, TaskFile.id)
    )
    return [(file, upload) for file, upload in found]


# ---------------------------------------------------------------------------- hours


@dataclass(frozen=True)
class Worked:
    entry: TimeEntry
    task: str | None
    deliverable: str | None


def hours(
    db: TenantSession, project_id: uuid.UUID, first: date, after: date, by_ref: str | None
) -> list[Worked]:
    """The latest day first. ``by_ref``: only of this person."""
    query = (
        select(TimeEntry, ProjectTask.title, Deliverable.title)
        .outerjoin(
            ProjectTask,
            (ProjectTask.tenant_id == TimeEntry.tenant_id) & (ProjectTask.id == TimeEntry.task_id),
        )
        .outerjoin(
            Deliverable,
            (Deliverable.tenant_id == ProjectTask.tenant_id)
            & (Deliverable.id == ProjectTask.deliverable_id),
        )
        .where(
            TimeEntry.tenant_id == db.tenant_id,
            TimeEntry.project_id == project_id,
            TimeEntry.day >= first,
            TimeEntry.day < after,
        )
        .order_by(TimeEntry.day.desc(), TimeEntry.created_at, TimeEntry.id)
    )
    if by_ref:
        query = query.where(TimeEntry.by_ref == by_ref)
    return [Worked(e, task, item) for e, task, item in db.execute(query)]


def spent(db: TenantSession, project_id: uuid.UUID) -> dict[uuid.UUID | None, float]:
    """Hours of all months, by task. None: on the project itself."""
    found = db.execute(
        select(TimeEntry.task_id, func.sum(TimeEntry.hours))
        .where(TimeEntry.tenant_id == db.tenant_id, TimeEntry.project_id == project_id)
        .group_by(TimeEntry.task_id)
    )
    return {task: float(total) for task, total in found}


def has_hours(db: TenantSession, task_id: uuid.UUID) -> bool:
    return bool(
        db.scalar(
            select(
                select(TimeEntry.id)
                .where(TimeEntry.tenant_id == db.tenant_id, TimeEntry.task_id == task_id)
                .exists()
            )
        )
    )


def day_total(db: TenantSession, by_ref: str, day: date, without: uuid.UUID | None) -> float:
    """What a person wrote for a day, in every project of this client. Holds a lock on that day
    until commit, so two requests at once cannot both fit into the last hour."""
    key = f"hours/{db.tenant_id}/{by_ref}/{day}"
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))
    query = select(func.coalesce(func.sum(TimeEntry.hours), 0)).where(
        TimeEntry.tenant_id == db.tenant_id, TimeEntry.by_ref == by_ref, TimeEntry.day == day
    )
    if without:
        query = query.where(TimeEntry.id != without)
    return float(db.scalar(query) or 0)


# ---------------------------------------------------------------------------- lessons, past work


def lessons(db: TenantSession, project_id: uuid.UUID) -> Sequence[Lesson]:
    return db.scalars(
        select(Lesson)
        .where(Lesson.tenant_id == db.tenant_id, Lesson.project_id == project_id)
        .order_by(Lesson.created_at.desc(), Lesson.id)
    ).all()


@dataclass(frozen=True)
class Hit:
    kind: str
    id: uuid.UUID
    title: str
    text: str
    at: datetime
    project_id: uuid.UUID | None = None
    project: str | None = None
    deliverable_id: uuid.UUID | None = None


def _has(words: Sequence[str], *columns: Any) -> list[ColumnElement[bool]]:
    """Every word occurs in one of the texts, also as a part of a word."""
    everything = func.concat_ws(" ", *columns, type_=String)
    return [everything.icontains(w, autoescape=True) for w in words]


def collection(db: TenantSession, words: Sequence[str], limit: int) -> list[Hit]:
    """Swift's own lessons. Runs in the Swift organisation."""
    c = SharedLesson
    found = db.scalars(
        select(c)
        .where(
            c.tenant_id == db.tenant_id, c.withdrawn_at.is_(None),
            *_has(words, c.title, c.happened, c.advice),
        )
        .order_by(c.at.desc(), c.id)
        .limit(limit)
    )  # fmt: skip
    return [Hit("collection", x.id, x.title, f"{x.happened}\n{x.advice}", x.at) for x in found]


def past_work(db: TenantSession, words: Sequence[str], limit: int) -> list[Hit]:
    """In this client: finished deliverables with their builds and closed defects, and the notes
    and lessons of every project."""
    p, d, b, m, n, x = Project, Deliverable, Build, ProjectMeeting, Lesson, Defect
    tid, out = db.tenant_id, list[Hit]()

    in_project = (p.tenant_id == d.tenant_id) & (p.id == d.project_id)
    for row, done, name in db.execute(
        select(d, d.finished_at, p.title)
        .join(p, in_project)
        .where(d.tenant_id == tid, d.finished_at.is_not(None), *_has(words, d.title, p.title))
        .order_by(d.finished_at.desc(), d.id)
        .limit(limit)
    ):
        assert done
        out.append(Hit("deliverable", row.id, row.title, "", done, row.project_id, name, row.id))

    # The newest of each kind, so that ten versions of one storyboard are found once.
    # A scene is {key, title, lines: [[kind, text], ...]}: only what was written is searched.
    titles, texts = (
        select(func.string_agg(text("v #>> '{}'"), " "))
        .select_from(func.jsonb_path_query(b.scenes, text(path)).alias("v"))
        .scalar_subquery()
        for path in ("'strict $[*].title'::jsonpath", "'strict $[*].lines[*][1]'::jsonpath")
    )
    screens = func.concat_ws("\n", func.nullif(titles, ""), texts)
    newest = (
        select(
            b.id, b.kind, b.number, b.created_at, b.note, b.internal_note,
            screens.label("screens"), d.id.label("item"), d.title, d.project_id,
            p.title.label("project"),
        )
        .join(d, (d.tenant_id == b.tenant_id) & (d.id == b.deliverable_id))
        .join(p, in_project)
        .where(b.tenant_id == tid, b.status == "ready", d.finished_at.is_not(None))
        .ext(distinct_on(b.deliverable_id, b.kind))
        .order_by(b.deliverable_id, b.kind, b.number.desc())
        .subquery()
    )  # fmt: skip
    c = newest.c
    for r in db.execute(
        select(newest)
        .where(*_has(words, c.note, c.internal_note, c.screens))
        .order_by(c.created_at.desc(), c.id)
        .limit(limit)
    ):
        body = "\n".join(filter(None, (r.note, r.internal_note, r.screens)))
        if body:
            kind = "storyboard" if r.kind == "storyboard" else "build"
            out.append(
                Hit(kind, r.id, r.title, body, r.created_at, r.project_id, r.project, r.item)
            )

    for defect, item, name in db.execute(
        select(x, d, p.title)
        .join(d, (d.tenant_id == x.tenant_id) & (d.id == x.deliverable_id))
        .join(p, in_project)
        .where(
            x.tenant_id == tid, x.state == "closed", d.finished_at.is_not(None),
            *_has(words, x.title, x.body),
        )
        .order_by(x.updated_at.desc(), x.id)
        .limit(limit)
    ):  # fmt: skip
        out.append(
            Hit("defect", defect.id, defect.title, defect.body, defect.updated_at,
                item.project_id, name, item.id)
        )  # fmt: skip

    for meeting, name in db.execute(
        select(m, p.title)
        .join(p, (p.tenant_id == m.tenant_id) & (p.id == m.project_id))
        .where(m.tenant_id == tid, *_has(words, m.title, m.notes))
        .order_by(m.created_at.desc(), m.id)
        .limit(limit)
    ):
        out.append(
            Hit("meeting", meeting.id, meeting.title, meeting.notes, meeting.created_at,
                meeting.project_id, name)
        )  # fmt: skip

    for lesson, name in db.execute(
        select(n, p.title)
        .join(p, (p.tenant_id == n.tenant_id) & (p.id == n.project_id))
        .where(n.tenant_id == tid, *_has(words, n.title, n.happened, n.advice))
        .order_by(n.created_at.desc(), n.id)
        .limit(limit)
    ):
        out.append(
            Hit("lesson", lesson.id, lesson.title, f"{lesson.happened}\n{lesson.advice}",
                lesson.created_at, lesson.project_id, name)
        )  # fmt: skip
    return out
