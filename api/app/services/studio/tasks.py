"""Tasks: who does them, who approves them, and what is late."""

from __future__ import annotations

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.capabilities import Cap
from app.core.config import SWIFT_TENANT
from app.core.db import TenantSession, tenant_scope
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Deliverable, Project, ProjectTask, TaskLink
from app.repositories import identity, rows, together
from app.repositories import studio as store
from app.schemas import studio as s
from app.schemas.together import NeedsIn
from app.services import mail
from app.services.knowledge import people
from app.services.studio import projects, tracking


def _task(db: TenantSession, task_id: uuid.UUID) -> tuple[Project, Deliverable, ProjectTask]:
    row = rows.one(db, ProjectTask, task_id)
    if row is None:
        raise NotFound("Task not found")
    item = projects.deliverable(db, row.deliverable_id)
    project = projects.open_project(db, item.project_id)
    row = rows.one(db, ProjectTask, task_id, lock=True)
    if row is None:
        raise NotFound("Task not found")
    return project, item, row


def _check(
    db: TenantSession, project: Project, body: s.TaskIn, before: ProjectTask | None = None
) -> None:
    if body.stage_id not in {x.id for x in store.stages(db, [project.id])}:
        raise NotFound("Stage not found")
    projects.check_crew(db, body.owner_ref, before.owner_ref if before else None)
    projects.check_crew(db, body.reviewer_ref, before.reviewer_ref if before else None)


def _ready(db: TenantSession, row: ProjectTask) -> None:
    if tracking.waits_for(together.needed(db, [row.id]).get(row.id, [])):
        raise Conflict("Another task has to be finished first", code="waits_for_task")


def add(
    db: TenantSession, who: Principal, deliverable_id: uuid.UUID, body: s.TaskIn, *,
    meeting_id: uuid.UUID | None = None,
) -> uuid.UUID:  # fmt: skip
    item = projects.deliverable(db, deliverable_id)
    project = projects.open_project(db, item.project_id)
    _check(db, project, body)
    row = ProjectTask(
        id=uuid.uuid4(), tenant_id=db.tenant_id, deliverable_id=item.id, meeting_id=meeting_id,
        **body.model_dump(),
    )  # fmt: skip
    db.add(row)
    projects.note(db, who, project.id, "task_added", item=item.id, task=body.title)
    return row.id


def change(db: TenantSession, who: Principal, task_id: uuid.UUID, body: s.TaskChange) -> None:
    project, item, row = _task(db, task_id)
    projects.fresh(row, body.row_version)
    _check(db, project, body, row)
    new_owner, new_reviewer = row.owner_ref != body.owner_ref, row.reviewer_ref != body.reviewer_ref
    if row.done_at and (new_owner or new_reviewer):
        raise Conflict("Open the task again to give it to somebody else", code="task_is_done")
    if row.required and not body.required:
        projects.note(db, who, project.id, "task_optional", item=item.id, task=row.title)
    if new_reviewer:
        # Otherwise somebody could take the second person away without a trace.
        projects.note(db, who, project.id, "task_reviewer", item=item.id, task=row.title)
    if row.state in ("review", "rework") and (new_owner or new_reviewer):
        row.state = "doing"
    if new_owner or row.due_on != body.due_on:
        row.alerted = 0
    for k, v in body.model_dump(exclude={"row_version"}).items():
        setattr(row, k, v)


def step(db: TenantSession, who: Principal, task_id: uuid.UUID, body: s.TaskMove) -> None:
    project, item, row = _task(db, task_id)
    projects.fresh(row, body.row_version)
    if body.step in ("start", "send", "finish", "approve") and not row.done_at:
        _ready(db, row)
    if body.step not in tracking.steps(row, who):
        if body.step in ("approve", "return") and row.state == "review":
            raise Conflict("Only the reviewer decides this", code="not_the_reviewer")
        raise Conflict("The task is not at that point", code="step_not_possible")
    if body.step == "return" and not body.note:
        raise Invalid("Say what is missing", code="reason_needed")
    if body.step in ("approve", "finish"):
        _finish(db, who, project, item, row)
        return
    if body.step == "reopen":
        _reopen(db, who, project, item, row)
        return
    before = row.state
    row.state = {"start": "doing", "hold": "held", "send": "review", "return": "rework"}[body.step]
    if body.progress is not None:
        row.progress = body.progress
    if row.state != before:
        projects.note(
            db, who, project.id, f"task_{row.state}", item=item.id, text=body.note, task=row.title
        )


def _finish(
    db: TenantSession, who: Principal, project: Project, item: Deliverable, row: ProjectTask
) -> None:
    row.done_at, row.done_by_ref = utcnow(), who.actor_ref
    projects.note(db, who, project.id, "task_done", item=item.id, task=row.title)
    if row.reviewer_ref:
        projects.event(db, "task.approved", who, "project_task", row.id, project=project.number)


def _reopen(
    db: TenantSession, who: Principal, project: Project, item: Deliverable, row: ProjectTask
) -> None:
    row.done_at = row.done_by_ref = None
    row.state, row.progress = "doing" if row.reviewer_ref else "todo", 0
    projects.note(db, who, project.id, "task_reopened", item=item.id, task=row.title)


def tick(db: TenantSession, who: Principal, task_id: uuid.UUID, done: bool) -> None:
    """The simple way, for a task without a reviewer."""
    project, item, row = _task(db, task_id)
    if (row.done_at is not None) == done:
        return
    if not done:
        _reopen(db, who, project, item, row)
    elif row.reviewer_ref:
        raise Conflict("The reviewer finishes this task", code="needs_review")
    else:
        _ready(db, row)
        _finish(db, who, project, item, row)


def set_needs(db: TenantSession, who: Principal, task_id: uuid.UUID, body: NeedsIn) -> None:
    """Which tasks of the same project have to be finished first."""
    project, item, row = _task(db, task_id)
    projects.fresh(row, body.row_version)
    if row.done_at:
        raise Conflict("The task is finished", code="task_is_done")
    items = [d.id for d in store.deliverables(db, [project.id])]
    titles, wanted = {t.id: t.title for t in store.tasks(db, items)}, set(body.needs)
    if not wanted <= titles.keys():
        raise NotFound("Task not found")
    links = together.links(db, project.id)
    after: dict[uuid.UUID, set[uuid.UUID]] = {row.id: wanted}
    for x in links:
        if x.task_id != row.id:
            after.setdefault(x.task_id, set()).add(x.needs_id)
    if _reaches(after, wanted, row.id):
        raise Conflict("These tasks would wait for each other", code="tasks_in_a_circle")
    now = {x.needs_id: x for x in links if x.task_id == row.id}
    if now.keys() == wanted:
        return
    for gone in now.keys() - wanted:
        db.delete(now[gone])
    db.add_all(
        TaskLink(id=uuid.uuid4(), tenant_id=db.tenant_id, task_id=row.id, needs_id=x)
        for x in wanted - now.keys()
    )
    row.updated_at = utcnow()  # so that a second change from an old screen is refused
    projects.note(
        db, who, project.id, "task_needs", item=item.id, task=row.title,
        waits_for=sorted(titles[x] for x in wanted),
    )  # fmt: skip


def _reaches(
    after: dict[uuid.UUID, set[uuid.UUID]], start: set[uuid.UUID], goal: uuid.UUID
) -> bool:
    todo, seen = list(start), set[uuid.UUID]()
    while todo:
        x = todo.pop()
        if x == goal:
            return True
        if x not in seen:
            seen.add(x)
            todo += after.get(x, ())
    return False


def drop(db: TenantSession, who: Principal, task_id: uuid.UUID) -> None:
    project, item, row = _task(db, task_id)
    if together.has_hours(db, row.id):
        raise Conflict("Somebody wrote hours on this task", code="task_has_hours")
    projects.note(db, who, project.id, "task_removed", item=item.id, task=row.title)
    db.delete(row)


# ---------------------------------------------------------------------------- looking


def listing(db: TenantSession, who: Principal) -> s.TasksOut:
    """Open work in the client that is open, across its running projects."""
    found, now = store.open_tasks(db), utcnow()
    ids = [t.id for t, _, _ in found]
    needed, files = together.needed(db, ids), together.file_counts(db, ids)
    names = people.names(db, {r for t, _, _ in found for r in tracking.refs(t)})
    stages = {x.id: x.title for x in store.stages(db, {p.id for _, _, p in found})}
    out, by_owner = [], dict[str | None, list[tuple[ProjectTask, str]]]()
    for t, d, p in found:
        cal = projects.calendar(p)
        row = tracking.shown(
            t, who, names, cal, cal.day_of(now), needed.get(t.id, []), files.get(t.id, 0)
        )
        by_owner.setdefault(t.owner_ref, []).append((t, row.status))
        out.append(
            s.TaskListed(
                **row.model_dump(), project_id=p.id, project=p.title,
                project_code=projects.code(db.tenant_id, p.number), deliverable_id=d.id,
                deliverable=d.title, stage=stages[t.stage_id],
                mine=t.owner_ref == who.actor_ref
                or (t.state == "review" and t.reviewer_ref == who.actor_ref),
            )
        )  # fmt: skip
    if Cap.PROJECT_MANAGE not in who.caps:
        return s.TasksOut(tasks=out, people=[])
    load = [
        s.Workload(
            name=names.get(ref, "") if ref else None, open=len(ts),
            overdue=sum(x == "overdue" for _, x in ts), risk=sum(x == "risk" for _, x in ts),
            hours=tracking.left(t for t, _ in ts),
            unestimated=sum(t.hours is None for t, _ in ts),
        )
        for ref, ts in by_owner.items()
    ]  # fmt: skip
    return s.TasksOut(tasks=out, people=sorted(load, key=lambda x: (x.name is None, x.name)))


# ---------------------------------------------------------------------------- alerts


def remind(db: TenantSession, now: datetime | None = None) -> int:
    """Worker, hourly in the daytime. Each person gets one message about all that is new."""
    now, client = now or utcnow(), db.tenant_id
    org = identity.organisation(db)
    if org is None or not org.active or not 8 <= now.astimezone(ZoneInfo(org.timezone)).hour < 20:
        return 0
    about: dict[tuple[str, str], list[str]] = {}
    for t, _, p in store.open_tasks(db):
        cal = projects.calendar(p)
        today = cal.day_of(now)
        level = 2 if tracking.late(t, today) else 1 if tracking.soon(t, cal, today) else 0
        if level <= t.alerted:
            continue
        store.alerted(db, t.id, level)
        line = f"{t.title} ({projects.code(client, p.number)}, due {t.due_on})"
        to = {t.owner_ref} | ({p.manager_ref} if level == 2 else set())
        for ref in to - {None}:
            assert ref is not None
            about.setdefault((ref, "tasks_late" if level == 2 else "tasks_soon"), []).append(line)
    if not about:
        return 0
    with tenant_scope(db, SWIFT_TENANT):
        crew = {
            str(u.actor_ref): (u.display_name, u.email)
            for u in identity.crew(db, client)
            if u.email
        }
    sent = 0
    for (ref, template), lines in sorted(about.items()):
        if ref not in crew:
            continue
        name, email = crew[ref]
        assert email
        more = f"; and {len(lines) - 20} more" if len(lines) > 20 else ""
        mail.queue(
            db, to=email, template=template, org=org, path="/tasks", name=name,
            count=len(lines), tasks="; ".join(lines[:20]) + more,
        )  # fmt: skip
        sent += 1
    return sent
