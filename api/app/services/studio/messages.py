"""Project messages and meeting notes. What the team says stays in the team."""

from __future__ import annotations

import uuid
from datetime import datetime

from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Project, ProjectMeeting, ProjectMessage
from app.repositories import identity, rows
from app.repositories import together as repo
from app.schemas import together as s
from app.schemas.knowledge import fields
from app.schemas.studio import TaskIn
from app.services import limits, mail
from app.services.knowledge import people
from app.services.studio import builds, projects, tasks

PAGE = 50


def listing(
    db: TenantSession, who: Principal, project_id: uuid.UUID, audience: s.Audience,
    before: datetime | None,
) -> s.ProjectMessages:  # fmt: skip
    projects.get(db, project_id)
    if not who.is_swift and audience != "client":
        raise Forbidden("This is for the team", code="not_for_the_client")
    found = repo.messages(db, project_id, audience, before, PAGE + 1)
    shown = found[:PAGE]
    names = people.names(db, {r for m in shown for r in (m.by_ref, *m.told_refs)})
    return s.ProjectMessages(
        more=len(found) > PAGE,
        messages=[
            s.ProjectMessageOut(
                id=m.id, at=m.at, by=names.get(m.by_ref), mine=m.by_ref == who.actor_ref,
                from_client=m.from_client, text=m.text,
                told=[names[r] for r in m.told_refs if r in names],
            )
            for m in shown
        ],
    )  # fmt: skip


def write(db: TenantSession, who: Principal, project_id: uuid.UUID, body: s.MessageIn) -> uuid.UUID:
    """By the team."""
    project = projects.get(db, project_id)
    tell = list(dict.fromkeys(body.tell))
    if tell and body.audience == "client":
        raise Invalid("Only a message to the team names people", code="only_for_the_team")
    for ref in tell:
        projects.check_crew(db, ref)
    row = _add(db, who, project, body.audience, body.text, tell)
    if body.audience == "client":
        builds.tell_reviewers(
            db, "message_client", f"/reviews/projects/{project.id}", work=project.title
        )
    for ref in tell:
        _tell(db, who, project, "message_team", ref, "team")
    return row


def write_as_client(
    db: TenantSession, who: Principal, project_id: uuid.UUID, text: str
) -> uuid.UUID:
    project = projects.get(db, project_id)
    row = _add(db, who, project, "client", text, [])
    _tell(db, who, project, "message_from_client", project.manager_ref, "client")
    return row


def _add(
    db: TenantSession, who: Principal, project: Project, audience: str, text: str, tell: list[str]
) -> uuid.UUID:
    limits.hit(limits.MESSAGES, str(who.user_id))
    row = ProjectMessage(
        id=uuid.uuid4(), tenant_id=db.tenant_id, project_id=project.id, audience=audience,
        from_client=not who.is_swift, text=text, told_refs=tell, by_ref=who.actor_ref, at=utcnow(),
    )  # fmt: skip
    db.add(row)
    if audience == "client":
        action = "message.to_client" if who.is_swift else "message.from_client"
        projects.event(db, action, who, "project_message", row.id, project=project.number)
    return row.id


def _tell(
    db: TenantSession, who: Principal, project: Project, template: str, ref: str, audience: str
) -> None:
    """That there is a message, and never what it says."""
    to = people.reach(db, ref) if ref != who.actor_ref else None
    org = identity.organisation(db)
    if to is None or org is None:
        return
    path = f"/projects/{project.id}?view=messages&audience={audience}"
    mail.queue(
        db, to=to[1], template=template, org=org, path=path, name=to[0], work=project.title,
        client=org.name, by=people.names(db, {who.actor_ref}).get(who.actor_ref, "Somebody"),
    )  # fmt: skip


# ---------------------------------------------------------------------------- meetings


def meetings(db: TenantSession, who: Principal, project_id: uuid.UUID) -> list[s.MeetingOut]:
    projects.get(db, project_id)
    found = repo.meetings(db, project_id)
    agreed = repo.tasks_from(db, [m.id for m in found])
    refs = {m.by_ref for m in found} | {t.owner_ref for t in agreed if t.owner_ref}
    names = people.names(db, refs)
    return [
        s.MeetingOut(
            **fields(s.MeetingOut, m), by=names.get(m.by_ref), may_change=_may_change(who, m),
            tasks=[
                s.TaskFromMeeting(
                    id=t.id, title=t.title, owner=names.get(t.owner_ref or ""), due_on=t.due_on,
                    done=t.done_at is not None,
                )
                for t in agreed
                if t.meeting_id == m.id
            ],
        )
        for m in found
    ]  # fmt: skip


def shared_meetings(db: TenantSession, project_id: uuid.UUID) -> list[s.ClientMeeting]:
    projects.get(db, project_id)
    return [s.ClientMeeting.model_validate(m) for m in repo.meetings(db, project_id, shared=True)]


def _may_change(who: Principal, row: ProjectMeeting) -> bool:
    return row.shared_at is None and (row.by_ref == who.actor_ref or Cap.PROJECT_MANAGE in who.caps)


def _meeting(db: TenantSession, meeting_id: uuid.UUID, *, lock: bool = False) -> ProjectMeeting:
    row = rows.one(db, ProjectMeeting, meeting_id, lock=lock)
    if row is None:
        raise NotFound("Meeting not found")
    return row


def _not_later(db: TenantSession, project: Project, body: s.MeetingIn) -> None:
    if body.held_on > projects.calendar(project).day_of(utcnow()):
        raise Invalid("Notes are written after the meeting", code="day_not_possible")


def add_meeting(
    db: TenantSession, who: Principal, project_id: uuid.UUID, body: s.MeetingIn
) -> uuid.UUID:
    project = projects.get(db, project_id)
    _not_later(db, project, body)
    row = ProjectMeeting(
        id=uuid.uuid4(), tenant_id=db.tenant_id, project_id=project.id, by_ref=who.actor_ref,
        **body.model_dump(),
    )  # fmt: skip
    db.add(row)
    return row.id


def _to_change(
    db: TenantSession, who: Principal, meeting_id: uuid.UUID, version: int
) -> ProjectMeeting:
    row = _meeting(db, meeting_id, lock=True)
    projects.fresh(row, version)
    if row.shared_at:
        raise Conflict("The client has these notes. Write a new note.", code="already_shared")
    if not _may_change(who, row):
        raise Forbidden("Only the writer or the project manager", code="not_the_writer")
    return row


def change_meeting(
    db: TenantSession, who: Principal, meeting_id: uuid.UUID, body: s.MeetingChange
) -> None:
    row = _to_change(db, who, meeting_id, body.row_version)
    _not_later(db, projects.get(db, row.project_id), body)
    for k, v in body.model_dump(exclude={"row_version"}).items():
        setattr(row, k, v)


def share_meeting(db: TenantSession, who: Principal, meeting_id: uuid.UUID, version: int) -> None:
    row = _to_change(db, who, meeting_id, version)
    project = projects.get(db, row.project_id)
    row.shared_at, row.shared_by_ref = utcnow(), who.actor_ref
    projects.note(db, who, project.id, "meeting_shared", meeting=row.title)
    projects.event(db, "meeting.shared", who, "project_meeting", row.id, project=project.number)


def add_task(
    db: TenantSession, who: Principal, meeting_id: uuid.UUID, body: s.MeetingTask
) -> uuid.UUID:
    row = _meeting(db, meeting_id)
    if projects.deliverable(db, body.deliverable_id).project_id != row.project_id:
        raise NotFound("Deliverable not found")
    task = TaskIn.model_validate(body.model_dump(exclude={"deliverable_id"}))
    return tasks.add(db, who, body.deliverable_id, task, meeting_id=row.id)
