"""Hours that people write down for themselves. For planning, and not pay or an invoice."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from app.core import cells
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Project, ProjectTask, TimeEntry
from app.repositories import rows
from app.repositories import studio as store
from app.repositories import together as repo
from app.schemas import together as s
from app.schemas.knowledge import fields
from app.services import usage
from app.services.knowledge import people
from app.services.studio import projects

BACK = timedelta(days=31)
HEAD = ("day", "person", "deliverable", "task", "hours", "note")


def _today(project: Project) -> date:
    return projects.calendar(project).day_of(utcnow())


def _month(month: str) -> tuple[date, date]:
    return usage.bounds(date.fromisoformat(f"{month}-01"))


def _closed(project: Project, day: date) -> bool:
    return project.hours_closed_on is not None and day <= project.hours_closed_on


def listing(db: TenantSession, who: Principal, project_id: uuid.UUID, month: str) -> s.TimesheetOut:
    project = projects.get(db, project_id)
    manages = Cap.PROJECT_MANAGE in who.caps
    first, after = _month(month)
    found = repo.hours(db, project.id, first, after, None if manages else who.actor_ref)
    names = people.names(db, {x.entry.by_ref for x in found})
    today = _today(project)
    tasks, other = None, None
    if manages:
        items = store.deliverables(db, [project.id])
        titles, spent = {d.id: d.title for d in items}, repo.spent(db, project.id)
        other = spent.get(None, 0.0)
        tasks = [
            s.SpentOnTask(
                task_id=t.id, task=t.title, deliverable=titles[t.deliverable_id],
                estimated=t.hours, spent=spent.get(t.id, 0.0), done=t.done_at is not None,
            )
            for t in store.tasks(db, titles)
            if t.id in spent or t.hours
        ]  # fmt: skip
    return s.TimesheetOut(
        earliest=max(
            today - BACK,
            project.hours_closed_on + timedelta(days=1) if project.hours_closed_on else date.min,
        ),
        today=today, closed_on=project.hours_closed_on, tasks=tasks, other=other,
        entries=[
            s.HoursOut(
                **fields(s.HoursOut, x.entry), task=x.task, deliverable=x.deliverable,
                by=names.get(x.entry.by_ref),
                may_change=x.entry.by_ref == who.actor_ref and not _closed(project, x.entry.day),
            )
            for x in found
        ],
    )  # fmt: skip


def _check(
    db: TenantSession, who: Principal, project: Project, body: s.HoursIn,
    now: TimeEntry | None = None,
) -> None:  # fmt: skip
    today = _today(project)
    if _closed(project, body.day):
        raise Conflict("The hours of this day are closed", code="hours_closed")
    if (now is None or now.day != body.day) and not today - BACK <= body.day <= today:
        raise Invalid("Only today and the 31 days before", code="day_not_possible")
    if body.task_id:
        task = rows.one(db, ProjectTask, body.task_id)
        if task is None or projects.deliverable(db, task.deliverable_id).project_id != project.id:
            raise NotFound("Task not found")
    already = repo.day_total(db, who.actor_ref, body.day, now.id if now else None)
    if already + body.hours > 24:
        raise Conflict("A day has 24 hours", code="too_many_hours")


def add(db: TenantSession, who: Principal, project_id: uuid.UUID, body: s.HoursIn) -> uuid.UUID:
    project = projects.get(db, project_id, lock=True)
    _check(db, who, project, body)
    row = TimeEntry(
        id=uuid.uuid4(), tenant_id=db.tenant_id, project_id=project.id, by_ref=who.actor_ref,
        **body.model_dump(),
    )  # fmt: skip
    db.add(row)
    return row.id


def _own(
    db: TenantSession, who: Principal, entry_id: uuid.UUID, version: int
) -> tuple[Project, TimeEntry]:
    """The hours of somebody else look as if they were not there."""
    row = rows.one(db, TimeEntry, entry_id)
    if row is None or row.by_ref != who.actor_ref:
        raise NotFound("Hours not found")
    project = projects.get(db, row.project_id, lock=True)
    row = rows.one(db, TimeEntry, entry_id, lock=True)
    if row is None:
        raise NotFound("Hours not found")
    projects.fresh(row, version)
    if _closed(project, row.day):
        raise Conflict("The hours of this day are closed", code="hours_closed")
    return project, row


def change(db: TenantSession, who: Principal, entry_id: uuid.UUID, body: s.HoursChange) -> None:
    project, row = _own(db, who, entry_id, body.row_version)
    _check(db, who, project, body, row)
    for k, v in body.model_dump(exclude={"row_version"}).items():
        setattr(row, k, v)


def drop(db: TenantSession, who: Principal, entry_id: uuid.UUID, version: int) -> None:
    db.delete(_own(db, who, entry_id, version)[1])


def close(db: TenantSession, who: Principal, project_id: uuid.UUID, body: s.CloseHours) -> None:
    project = projects.get(db, project_id, lock=True)
    projects.fresh(project, body.row_version)
    if body.day == project.hours_closed_on:
        return
    if body.day and body.day > _today(project):
        raise Invalid("This day is not over", code="day_not_possible")
    project.hours_closed_on = body.day
    day = str(body.day) if body.day else None
    projects.note(db, who, project.id, "hours_closed", day=day)
    projects.event(db, "hours.closed", who, "project", project.id, project=project.number, day=day)


def export(db: TenantSession, who: Principal, project_id: uuid.UUID, month: str) -> str:
    project = projects.get(db, project_id)
    found = repo.hours(db, project.id, *_month(month), None)
    names = people.names(db, {x.entry.by_ref for x in found})
    projects.event(
        db, "hours.exported", who, "project", project.id, project=project.number, month=month,
        rows=len(found),
    )  # fmt: skip
    lines = [
        (str(x.entry.day), names.get(x.entry.by_ref, ""), x.deliverable or "", x.task or "",
         x.entry.hours, x.entry.note)
        for x in reversed(found)
    ]  # fmt: skip
    return cells.write([HEAD, *lines])
