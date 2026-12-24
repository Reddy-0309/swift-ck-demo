"""Change requests: estimated by Swift, decided by the client, and what they do to the dates."""

from __future__ import annotations

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import ChangeRequest, Project
from app.repositories import ops, rows
from app.repositories import studio as store
from app.schemas import studio as s
from app.schemas.knowledge import fields
from app.services.knowledge import people
from app.services.studio import projects
from app.services.studio.builds import tell_reviewers


def code(tenant_id: str, number: int) -> str:
    return f"{tenant_id.upper()}-C{number:04d}"


def _get(
    db: TenantSession, change_id: uuid.UUID, row_version: int
) -> tuple[Project, ChangeRequest]:
    row = rows.one(db, ChangeRequest, change_id)
    if row is None:
        raise NotFound("Change request not found")
    project = projects.open_project(db, row.project_id)
    row = rows.one(db, ChangeRequest, change_id, lock=True)
    assert row is not None
    if row.row_version != row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    return project, row


def _month(project: Project, now: datetime) -> tuple[datetime, datetime]:
    """This calendar month, as the project's clock sees it."""
    zone = ZoneInfo(project.timezone)
    local = now.astimezone(zone)
    start = datetime(local.year, local.month, 1, tzinfo=zone)
    year, month = divmod(local.year * 12 + local.month, 12)
    return start, datetime(year, month + 1, 1, tzinfo=zone)


def retainer(db: TenantSession, project: Project) -> s.RetainerOut:
    start, end = _month(project, utcnow())
    return s.RetainerOut(
        month=f"{start:%Y-%m}", hours=project.retainer_hours,
        used=store.retainer_used(db, project.id, start, end),
    )  # fmt: skip


def listing(db: TenantSession, project_id: uuid.UUID) -> s.ChangesOut:
    project = projects.get(db, project_id)
    found = store.changes(db, project.id)
    titles = {d.id: d.title for d in store.deliverables(db, [project.id])}
    refs = {r for c in found for r in (c.asked_by_ref, c.decided_by_ref) if r}
    names = people.names(db, refs)
    return s.ChangesOut(
        project=project.title,
        retainer=retainer(db, project),
        changes=[
            s.ChangeOut.model_validate(
                {
                    **fields(s.ChangeOut, c),
                    "code": code(db.tenant_id, c.number),
                    "deliverable": titles.get(c.deliverable_id) if c.deliverable_id else None,
                    "asked_by": names.get(c.asked_by_ref),
                    "decided_by": names.get(c.decided_by_ref or ""),
                    "history": projects.history(db, project.id, c.id),
                }
            )
            for c in found
        ],
    )


def ask(db: TenantSession, who: Principal, project_id: uuid.UUID, body: s.ChangeNew) -> uuid.UUID:
    project = projects.open_project(db, project_id)
    if (
        body.deliverable_id
        and projects.deliverable(db, body.deliverable_id).project_id != project.id
    ):
        raise NotFound("Deliverable not found")
    row = ChangeRequest(
        id=uuid.uuid4(), tenant_id=db.tenant_id, number=ops.next_number(db, "change_request"),
        project_id=project.id, deliverable_id=body.deliverable_id, title=body.title,
        body=body.body, state="asked", hours=0, days=0, asked_by_ref=who.actor_ref,
    )  # fmt: skip
    db.add(row)
    db.flush()
    projects.note(db, who, project.id, "change_asked", change=row.id, text=body.title)
    projects.event(db, "change.asked", who, "change_request", row.id, number=row.number)
    return row.id


def estimate(db: TenantSession, who: Principal, change_id: uuid.UUID, body: s.Estimate) -> None:
    """In scope: accepted at once. Otherwise the client decides first. A new estimate for
    something already accepted would change what the client agreed to, so it is refused."""
    project, row = _get(db, change_id, body.row_version)
    if row.state not in ("asked", "estimated"):
        raise Conflict("This was decided already", code="already_decided")
    row.billing, row.hours, row.days = body.billing, body.hours, body.days
    row.estimated_by_ref = who.actor_ref
    row.state = "approved" if body.billing == "in_scope" else "estimated"
    projects.note(
        db, who, project.id, "change_estimated", change=row.id, text=body.note,
        billing=body.billing, hours=body.hours, days=body.days,
    )  # fmt: skip
    projects.event(
        db, "change.estimated", who, "change_request", row.id, billing=body.billing,
        minutes=round(body.hours * 60), days=body.days,
    )  # fmt: skip
    if row.state == "approved":
        _move_dates(db, who, project, row)
    else:
        tell_reviewers(
            db, "change_estimated", f"/reviews/projects/{project.id}",
            change=f"{code(db.tenant_id, row.number)} {row.title}", project=project.title,
        )  # fmt: skip


def decide(db: TenantSession, who: Principal, change_id: uuid.UUID, body: s.ChangeDecision) -> None:
    if who.is_swift:
        raise Forbidden("Only the client decides this")
    project, row = _get(db, change_id, body.row_version)
    if row.state != "estimated":
        raise Conflict("There is no estimate to decide on", code="nothing_to_decide")
    if body.accept and row.billing == "retainer":
        left = retainer(db, project)
        if left.used + row.hours > left.hours:
            raise Conflict("The retainer has too few hours left", code="retainer_used_up")
    row.state = "approved" if body.accept else "declined"
    row.decided_by_ref, row.decided_at = who.actor_ref, utcnow()
    projects.note(
        db, who, project.id, "change_accepted" if body.accept else "change_declined",
        change=row.id, text=body.note, billing=row.billing, hours=row.hours, days=row.days,
    )  # fmt: skip
    projects.event(
        db, "change.decided", who, "change_request", row.id, accepted=body.accept,
        billing=row.billing, minutes=round(row.hours * 60), days=row.days,
    )  # fmt: skip
    if body.accept:
        _move_dates(db, who, project, row)


def _move_dates(db: TenantSession, who: Principal, project: Project, row: ChangeRequest) -> None:
    if not row.days:
        return
    cal = projects.calendar(project)
    for d in store.deliverables(db, [project.id]):
        if d.finished_at is None and row.deliverable_id in (None, d.id):
            d.due_at = cal.add(d.due_at, row.days)
    if project.launch_on:
        project.launch_on = cal.shift(project.launch_on, row.days)
    projects.note(db, who, project.id, "dates_moved", change=row.id, days=row.days)


def step(db: TenantSession, who: Principal, change_id: uuid.UUID, body: s.ChangeStep) -> None:
    project, row = _get(db, change_id, body.row_version)
    if row.state != {"started": "approved", "done": "started"}[body.state]:
        raise Conflict("Work starts after the client accepts it", code="change_not_approved")
    row.state = body.state
    projects.note(db, who, project.id, f"change_{body.state}", change=row.id)
    projects.event(db, "change.moved", who, "change_request", row.id, state=body.state)
