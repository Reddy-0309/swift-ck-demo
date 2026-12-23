"""Projects: the needs form, the plan, tasks, and moving deliverables through the stages."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.core import audit
from app.core.config import SWIFT_TENANT
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import (
    Deliverable,
    Project,
    ProjectBrief,
    ProjectEvent,
    ProjectStage,
    ProjectTask,
)
from app.repositories import identity, ops, rows
from app.repositories import studio as store
from app.schemas import studio as s
from app.schemas.knowledge import fields
from app.services.knowledge import guides, people
from app.services.learn import courses
from app.services.studio import gate, templates
from app.services.studio.calendar import Calendar


def code(tenant_id: str, number: int) -> str:
    return f"{tenant_id.upper()}-P{number:04d}"


def calendar(project: Project) -> Calendar:
    return Calendar(
        ZoneInfo(project.timezone), frozenset(project.workdays), project.day_starts,
        project.day_ends, frozenset(project.holidays),
    )  # fmt: skip


def get(db: TenantSession, project_id: uuid.UUID, *, lock: bool = False) -> Project:
    row = rows.one(db, Project, project_id, lock=lock)
    if row is None:
        raise NotFound("Project not found")
    return row


def open_project(db: TenantSession, project_id: uuid.UUID) -> Project:
    """Locked. Everything that changes a project takes this lock first."""
    row = get(db, project_id, lock=True)
    if row.state != "active":
        raise Conflict("This project is on hold or closed", code="project_not_active")
    return row


def deliverable(db: TenantSession, deliverable_id: uuid.UUID, *, lock: bool = False) -> Deliverable:
    row = rows.one(db, Deliverable, deliverable_id, lock=lock)
    if row is None:
        raise NotFound("Deliverable not found")
    return row


def _fresh(row: Any, row_version: int) -> None:
    if row.row_version != row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")


def note(
    db: TenantSession, who: Principal, project_id: uuid.UUID, kind: str, *,
    item: uuid.UUID | None = None, change: uuid.UUID | None = None, text: str = "", **details: Any,
) -> None:  # fmt: skip
    """A line in the project's history. The audit chain gets its own entry, without the text."""
    db.add(
        ProjectEvent(
            id=uuid.uuid4(), tenant_id=db.tenant_id, project_id=project_id, deliverable_id=item,
            change_id=change, at=utcnow(), by_ref=who.actor_ref, kind=kind, details=details,
            note=text,
        )
    )  # fmt: skip


def event(
    db: TenantSession, action: str, who: Principal, entity: str, entity_id: uuid.UUID, **d: Any
) -> None:
    audit.record(
        db, action, entity_type=entity, entity_id=str(entity_id), actor_ref=who.actor_ref, **d
    )


def crew(db: TenantSession) -> list[s.Crew]:
    return [s.Crew(ref=ref, name=name, roles=roles) for ref, name, roles in people.crew(db)]


def check_crew(db: TenantSession, ref: str | None, already: str | None = None) -> None:
    if ref and ref != already and ref not in {c.ref for c in crew(db)}:
        raise Invalid("This person is not assigned to this client", code="not_on_the_team")


# ---------------------------------------------------------------------------- the needs form


def formats() -> list[s.FormatOut]:
    return [
        s.FormatOut(
            code=name, kind=f.kind, tools=list(f.tools), stages=[x.title for x in f.stages],
            working_days=sum(x.days for x in f.stages),
        )
        for name, f in templates.FORMATS.items()
    ]  # fmt: skip


def _missing(a: s.Answers) -> list[str]:
    out = [k for k in ("title", "goal", "audience") if not getattr(a, k)]
    out += [k for k in ("devices", "languages", "deliverables", "workdays") if not getattr(a, k)]
    out += [k for k in ("format", "tool", "timezone") if getattr(a, k) is None]
    if a.format and a.tool and a.tool not in templates.FORMATS[a.format].tools:
        out.append("tool")
    if a.day_ends <= a.day_starts:
        out.append("day_ends")
    return out


def _brief_out(db: TenantSession, row: ProjectBrief, names: dict[str, str]) -> s.BriefOut:
    answers = s.Answers.model_validate(row.answers)
    days = sum(x.days for x in templates.FORMATS[answers.format].stages) if answers.format else None
    return s.BriefOut(
        id=row.id, answers=answers, missing=_missing(answers), working_days=days,
        by=names.get(row.created_by_ref, ""), updated_at=row.updated_at,
        row_version=row.row_version,
    )  # fmt: skip


def _brief(db: TenantSession, brief_id: uuid.UUID, *, lock: bool = False) -> ProjectBrief:
    row = rows.one(db, ProjectBrief, brief_id, lock=lock)
    if row is None:
        raise NotFound("Form not found")
    if row.project_id:
        raise Conflict("This form already became a project", code="brief_used")
    return row


def briefs(db: TenantSession) -> list[s.BriefOut]:
    found = store.briefs(db)
    names = people.names(db, {r.created_by_ref for r in found})
    return [_brief_out(db, r, names) for r in found]


def brief(db: TenantSession, brief_id: uuid.UUID) -> s.BriefOut:
    row = _brief(db, brief_id)
    return _brief_out(db, row, people.names(db, {row.created_by_ref}))


def start_brief(db: TenantSession, who: Principal) -> uuid.UUID:
    if db.tenant_id == SWIFT_TENANT:
        raise Conflict("Open the client this project is for", code="open_a_client")
    org = identity.organisation(db)
    assert org is not None
    answers = s.Answers(timezone=org.timezone, languages=[org.default_language])
    row = ProjectBrief(
        id=uuid.uuid4(), tenant_id=db.tenant_id, answers=answers.model_dump(mode="json"),
        created_by_ref=who.actor_ref,
    )  # fmt: skip
    db.add(row)
    return row.id


def save_brief(db: TenantSession, brief_id: uuid.UUID, body: s.BriefSave) -> s.BriefOut:
    row = _brief(db, brief_id, lock=True)
    _fresh(row, body.row_version)
    row.answers = body.answers.model_dump(mode="json")
    row.updated_at = utcnow()
    db.flush()
    return _brief_out(db, row, people.names(db, {row.created_by_ref}))


def drop_brief(db: TenantSession, brief_id: uuid.UUID) -> None:
    db.delete(_brief(db, brief_id, lock=True))


def create(db: TenantSession, who: Principal, brief_id: uuid.UUID, row_version: int) -> uuid.UUID:
    """The form becomes a project with its code, scope, stages and tasks."""
    form = _brief(db, brief_id, lock=True)
    _fresh(form, row_version)
    a = s.Answers.model_validate(form.answers)
    if missing := _missing(a):
        raise Invalid(f"Still missing: {', '.join(missing)}", code="brief_incomplete")
    assert a.format and a.tool and a.timezone
    project = Project(
        id=uuid.uuid4(), tenant_id=db.tenant_id, number=ops.next_number(db, "project"),
        title=a.title, goal=a.goal, audience=a.audience, devices=list(a.devices),
        languages=a.languages, tool=a.tool, format=a.format, launch_on=a.launch_on,
        manager_ref=who.actor_ref, timezone=a.timezone, workdays=a.workdays,
        day_starts=a.day_starts, day_ends=a.day_ends, holidays=a.holidays, retainer_hours=0,
        state="active",
    )  # fmt: skip
    db.add(project)
    db.flush()
    plan = templates.stages(a.format, a.tool)
    stages = [
        ProjectStage(
            id=uuid.uuid4(), tenant_id=db.tenant_id, project_id=project.id, position=i,
            title=x.title, days=x.days, gate=x.gate, rounds=x.rounds,
        )
        for i, x in enumerate(plan)
    ]  # fmt: skip
    db.add_all(stages)
    db.flush()
    for i, scope in enumerate(a.deliverables):
        kind = scope.kind or templates.FORMATS[a.format].kind
        item = _add(db, project, stages[0], scope.title, kind, i)
        for stage, x in zip(stages, plan, strict=True):
            if not (x.once and i):
                _add_tasks(db, item, stage, x.tasks)
    form.project_id = project.id
    db.flush()
    note(db, who, project.id, "created")
    event(
        db, "project.created", who, "project", project.id, number=project.number, format=a.format,
        tool=a.tool, deliverables=len(a.deliverables),
    )  # fmt: skip
    return project.id


def _add(
    db: TenantSession, project: Project, stage: ProjectStage, title: str, kind: str, position: int
) -> Deliverable:
    now = utcnow()
    row = Deliverable(
        id=uuid.uuid4(), tenant_id=db.tenant_id, project_id=project.id, position=position,
        title=title, kind=kind, stage_id=stage.id, entered_at=now,
        due_at=calendar(project).add(now, stage.days),
    )  # fmt: skip
    db.add(row)
    db.flush()
    return row


def _add_tasks(
    db: TenantSession, item: Deliverable, stage: ProjectStage, titles: Sequence[str]
) -> None:
    db.add_all(
        ProjectTask(
            id=uuid.uuid4(), tenant_id=db.tenant_id, deliverable_id=item.id, stage_id=stage.id,
            title=t, required=True,
        )
        for t in titles
    )  # fmt: skip


# ---------------------------------------------------------------------------- looking


def listing(db: TenantSession) -> list[s.ProjectListed]:
    found = store.projects(db)
    names = people.names(db, {p.manager_ref for p in found})
    items: dict[uuid.UUID, list[Deliverable]] = {}
    for d in store.deliverables(db, [p.id for p in found]):
        items.setdefault(d.project_id, []).append(d)
    now = utcnow()
    return [
        s.ProjectListed.model_validate(
            {
                **fields(s.ProjectListed, p),
                "code": code(db.tenant_id, p.number),
                "manager": names.get(p.manager_ref),
                "deliverables": len(items.get(p.id, [])),
                "finished": sum(d.finished_at is not None for d in items.get(p.id, [])),
                "overdue": sum(_overdue(p, d, now) for d in items.get(p.id, [])),
            }
        )
        for p in found
    ]


def _overdue(project: Project, item: Deliverable, now: datetime) -> bool:
    return project.state == "active" and item.finished_at is None and item.due_at < now


def shown(db: TenantSession, project_id: uuid.UUID) -> s.ProjectOut:
    project = get(db, project_id)
    stages = store.stages(db, [project.id])
    items = store.deliverables(db, [project.id])
    known = gate.facts(db, stages, items)
    cal, now = calendar(project), utcnow()
    refs = {project.manager_ref} | {
        r for ts in known.tasks.values() for t in ts for r in (t.owner_ref, t.done_by_ref) if r
    }
    names = people.names(db, refs)
    where = {x.id: i for i, x in enumerate(stages)}
    out = []
    for d in items:
        here = stages[where[d.stage_id]]
        later = sum(x.days for x in stages[where[d.stage_id] + 1 :])
        newest = known.newest(d)
        # Late work pushes the rest: the plan goes on from today, not from the missed date.
        start = max(d.due_at, now) if d.finished_at is None else d.finished_at
        out.append(
            s.DeliverableOut.model_validate(
                {
                    **fields(s.DeliverableOut, d),
                    "planned_end": d.finished_at or cal.add(start, later),
                    "overdue": _overdue(project, d, now),
                    "round": known.rounds(d, here),
                    "rounds": here.rounds,
                    "blockers": gate.blockers(known, d),
                    "open_comments": known.open_pins.get(d.id, 0),
                    "build_id": newest.id if newest else None,
                    "tasks": [
                        _task_out(t, names, cal.day_of(now)) for t in known.tasks.get(d.id, [])
                    ],
                }
            )
        )
    return s.ProjectOut.model_validate(
        {
            **fields(s.ProjectOut, project),
            "code": code(db.tenant_id, project.number),
            "manager": names.get(project.manager_ref),
            "stages": [s.StageOut.model_validate(x) for x in stages],
            "deliverables": out,
            "crew": crew(db),
            "late": project.launch_on is not None
            and any(cal.day_of(d.planned_end) > project.launch_on for d in out),
        }
    )


def _task_out(t: ProjectTask, names: dict[str, str], today: date) -> s.StudioTaskOut:
    return s.StudioTaskOut.model_validate(
        {
            **fields(s.StudioTaskOut, t),
            "owner": names.get(t.owner_ref or ""),
            "done": t.done_at is not None,
            "done_by": names.get(t.done_by_ref or ""),
            "overdue": t.done_at is None and t.due_on is not None and t.due_on < today,
        }
    )


def history(
    db: TenantSession, project_id: uuid.UUID, change_id: uuid.UUID | None = None
) -> list[s.EventOut]:
    get(db, project_id)
    found = store.events(db, project_id, change_id)
    names = people.names(db, {e.by_ref for e in found})
    titles = {d.id: d.title for d in store.deliverables(db, [project_id])}
    return [
        s.EventOut.model_validate(
            {
                **fields(s.EventOut, e),
                "by": names.get(e.by_ref),
                "deliverable": titles.get(e.deliverable_id) if e.deliverable_id else None,
            }
        )
        for e in found
    ]


# ---------------------------------------------------------------------------- the plan


def change(db: TenantSession, who: Principal, project_id: uuid.UUID, body: s.ProjectChange) -> None:
    project = get(db, project_id, lock=True)
    _fresh(project, body.row_version)
    check_crew(db, body.manager_ref, project.manager_ref)
    new = body.model_dump(exclude={"row_version"})
    changed = [k for k, v in new.items() if getattr(project, k) != v]
    if not changed:
        return
    for k in changed:
        setattr(project, k, new[k])
    note(db, who, project.id, "changed", fields=changed)
    event(db, "project.changed", who, "project", project.id, fields=changed)


def set_stages(db: TenantSession, who: Principal, project_id: uuid.UUID, body: s.StagesIn) -> None:
    project = open_project(db, project_id)
    _fresh(project, body.row_version)
    old = {x.id: x for x in store.stages(db, [project.id])}
    holding = {d.stage_id for d in store.deliverables(db, [project.id])}
    kept = [x.id for x in body.stages if x.id]
    if len(set(kept)) != len(kept) or not set(kept) <= old.keys():
        raise NotFound("Stage not found")
    gates = [x.gate for x in body.stages]
    if "release" not in gates or gates[-1] != "none":
        raise Invalid(
            "Keep a release gate, and a last stage without a gate", code="release_gate_needed"
        )
    if any(old[x.id].gate != x.gate for x in body.stages if x.id and x.id in holding):
        raise Conflict("The gate of a stage in use cannot be changed", code="stage_in_use")
    last_before = max(old.values(), key=lambda x: x.position).id
    if last_before in holding and body.stages[-1].id != last_before:
        raise Conflict("Something is finished already", code="stage_in_use")
    for gone in old.keys() - set(kept):
        if gone in holding or store.stage_used(db, gone):
            raise Conflict("Something in this stage would be lost", code="stage_in_use")
        db.delete(old[gone])
    for i, x in enumerate(body.stages):
        row = old.get(x.id) if x.id else None
        if row is None:
            row = ProjectStage(id=uuid.uuid4(), tenant_id=db.tenant_id, project_id=project.id)
            db.add(row)
        row.position, row.title, row.days = i, x.title, x.days
        row.gate, row.rounds = x.gate, x.rounds
    project.updated_at = utcnow()
    db.flush()
    note(db, who, project.id, "stages_changed", stages=[x.title for x in body.stages])
    event(
        db, "project.stages_changed", who, "project", project.id, stages=len(body.stages),
        gates=gates,
    )  # fmt: skip


def add_deliverable(
    db: TenantSession, who: Principal, project_id: uuid.UUID, body: s.DeliverableIn
) -> uuid.UUID:
    project = open_project(db, project_id)
    stages, items = store.stages(db, [project.id]), store.deliverables(db, [project.id])
    if len(items) >= 200:
        raise Conflict("A project can have 200 deliverables", code="too_many")
    row = _add(
        db,
        project,
        stages[0],
        body.title,
        body.kind,
        max((d.position for d in items), default=0) + 1,
    )
    plan = {x.title: x for x in templates.stages(project.format, project.tool)}
    for stage in stages:
        if (x := plan.get(stage.title)) and not x.once:
            _add_tasks(db, row, stage, x.tasks)
    note(db, who, project.id, "deliverable_added", item=row.id)
    return row.id


def add_language(
    db: TenantSession, who: Principal, course_id: uuid.UUID, translated: uuid.UUID, title: str
) -> None:
    """A translation of a project's course belongs to the project, with the same gates."""
    for item in store.linked(db, course_id=course_id):
        if get(db, item.project_id, lock=True).state != "active":
            raise Conflict("This project is on hold or closed", code="project_not_active")
        body = s.DeliverableIn(title=title[:200], kind="course")
        made = deliverable(db, add_deliverable(db, who, item.project_id, body))
        made.course_id = translated


def change_deliverable(
    db: TenantSession, who: Principal, deliverable_id: uuid.UUID, body: s.DeliverableChange
) -> None:
    project = open_project(db, deliverable(db, deliverable_id).project_id)
    row = deliverable(db, deliverable_id, lock=True)
    _fresh(row, body.row_version)
    if body.course_id and body.guide_id:
        raise Invalid("Choose a course or a guide", code="one_result")
    if body.course_id:
        courses.get(db, body.course_id)
    if body.guide_id:
        guides.get_guide(db, body.guide_id)
    if (row.course_id, row.guide_id) != (body.course_id, body.guide_id):
        row.course_id, row.guide_id = body.course_id, body.guide_id
        note(db, who, project.id, "linked", item=row.id)
        event(
            db, "deliverable.linked", who, "deliverable", row.id,
            course_id=str(body.course_id) if body.course_id else None,
            guide_id=str(body.guide_id) if body.guide_id else None,
        )  # fmt: skip
    row.title = body.title


def move(db: TenantSession, who: Principal, deliverable_id: uuid.UUID, body: s.Move) -> None:
    project = open_project(db, deliverable(db, deliverable_id).project_id)
    row = deliverable(db, deliverable_id, lock=True)
    _fresh(row, body.row_version)
    stages = store.stages(db, [project.id])
    order = {x.id: i for i, x in enumerate(stages)}
    if body.stage_id not in order:
        raise NotFound("Stage not found")
    here, there = order[row.stage_id], order[body.stage_id]
    if here == there:
        return
    if there > here + 1:
        raise Conflict("Go one stage at a time", code="stage_skipped")
    if there > here:
        if found := gate.blockers(gate.facts(db, stages, [row]), row):
            raise Conflict(f"Not ready to go on: {', '.join(found)}", code=found[0])
    elif not body.note:
        raise Invalid("Say why it goes back", code="reason_needed")
    target, now = stages[there], utcnow()
    row.stage_id, row.entered_at = target.id, now
    row.due_at = calendar(project).add(now, target.days)
    row.finished_at = now if there == len(stages) - 1 else None
    note(
        db, who, project.id, "moved", item=row.id, text=body.note, before=stages[here].title,
        after=target.title,
    )  # fmt: skip
    event(
        db, "deliverable.moved", who, "deliverable", row.id, project=project.number,
        position=there, back=there < here,
    )  # fmt: skip


# ---------------------------------------------------------------------------- tasks


def _task(db: TenantSession, task_id: uuid.UUID) -> tuple[Project, Deliverable, ProjectTask]:
    row = rows.one(db, ProjectTask, task_id)
    if row is None:
        raise NotFound("Task not found")
    item = deliverable(db, row.deliverable_id)
    project = open_project(db, item.project_id)
    row = rows.one(db, ProjectTask, task_id, lock=True)
    if row is None:
        raise NotFound("Task not found")
    return project, item, row


def _check_task(
    db: TenantSession, project: Project, body: s.TaskIn, already: str | None = None
) -> None:
    if body.stage_id not in {x.id for x in store.stages(db, [project.id])}:
        raise NotFound("Stage not found")
    check_crew(db, body.owner_ref, already)


def add_task(
    db: TenantSession, who: Principal, deliverable_id: uuid.UUID, body: s.TaskIn
) -> uuid.UUID:
    item = deliverable(db, deliverable_id)
    project = open_project(db, item.project_id)
    _check_task(db, project, body)
    row = ProjectTask(
        id=uuid.uuid4(), tenant_id=db.tenant_id, deliverable_id=item.id, **body.model_dump()
    )
    db.add(row)
    note(db, who, project.id, "task_added", item=item.id, task=body.title)
    return row.id


def change_task(db: TenantSession, who: Principal, task_id: uuid.UUID, body: s.TaskChange) -> None:
    project, item, row = _task(db, task_id)
    _fresh(row, body.row_version)
    _check_task(db, project, body, row.owner_ref)
    if row.required and not body.required:
        note(db, who, project.id, "task_optional", item=item.id, task=row.title)
    for k, v in body.model_dump(exclude={"row_version"}).items():
        setattr(row, k, v)


def finish_task(db: TenantSession, who: Principal, task_id: uuid.UUID, done: bool) -> None:
    project, item, row = _task(db, task_id)
    if (row.done_at is not None) == done:
        return
    row.done_at, row.done_by_ref = (utcnow(), who.actor_ref) if done else (None, None)
    note(
        db, who, project.id, "task_done" if done else "task_reopened", item=item.id, task=row.title
    )


def drop_task(db: TenantSession, who: Principal, task_id: uuid.UUID) -> None:
    project, item, row = _task(db, task_id)
    note(db, who, project.id, "task_removed", item=item.id, task=row.title)
    db.delete(row)
