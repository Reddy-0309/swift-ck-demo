"""Defects: found on a build, fixed by one person and closed by another on a newer build."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.adapters.storage import private_storage
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Build, Defect, DefectEntry, DefectPicture, Deliverable, Project, ProjectTask
from app.models.quality import SERIOUS, SEVERITIES
from app.repositories import identity, ops, rows
from app.repositories import quality as repo
from app.repositories import studio as store
from app.schemas import quality as s
from app.schemas import studio
from app.schemas.knowledge import fields
from app.services import mail, uploads
from app.services.knowledge import people
from app.services.studio import builds, projects, tasks

_URGENCY = {"critical": "urgent", "major": "high", "minor": "normal", "trivial": "low"}


def code(tenant_id: str, number: int) -> str:
    return f"{tenant_id.upper()}-D{number:04d}"


@dataclass
class _Case:
    row: Defect
    item: Deliverable
    project: Project
    #: Newest first.
    builds: Sequence[Build]

    @property
    def newest(self) -> Build | None:
        return newest(self.builds)

    @property
    def seen(self) -> Build:
        return next(b for b in self.builds if b.id == self.row.seen_build_id)


def newest(found: Iterable[Build]) -> Build | None:
    """One that is still being prepared counts, as it does for the sign-off."""
    return next((b for b in found if b.status != "failed"), None)


def _find(db: TenantSession, defect_id: uuid.UUID, version: int | None = None) -> _Case:
    """With a version: to change it, so the project must be running and the row is locked."""
    row = rows.one(db, Defect, defect_id)
    if row is None:
        raise NotFound("Defect not found")
    item = projects.deliverable(db, row.deliverable_id)
    if version is None:
        project = projects.get(db, item.project_id)
    else:
        project = projects.open_project(db, item.project_id)
        locked = rows.one(db, Defect, defect_id, lock=True)
        assert locked is not None
        projects.fresh(locked, version)
        row = locked
    return _Case(row, item, project, store.builds(db, [item.id]))


def _entry(
    db: TenantSession, who: Principal, row: Defect, kind: str, text: str = "",
    build: Build | None = None, severity: str | None = None,
) -> None:  # fmt: skip
    db.flush()
    db.add(
        DefectEntry(
            id=uuid.uuid4(), tenant_id=db.tenant_id, defect_id=row.id, kind=kind, text=text,
            build_id=build.id if build else None, severity=severity, by_ref=who.actor_ref,
            at=utcnow(),
        )
    )  # fmt: skip


def _tell(db: TenantSession, who: Principal, case: _Case, template: str, ref: str) -> None:
    to = people.reach(db, ref) if ref != who.actor_ref else None
    org = identity.organisation(db)
    if to is None or org is None:
        return
    mail.queue(
        db, to=to[1], template=template, org=org, path=f"/defects/{case.row.id}", name=to[0],
        code=code(db.tenant_id, case.row.number), work=case.item.title, client=org.name,
        severity=case.row.severity,
    )  # fmt: skip


# ---------------------------------------------------------------------------- reporting


def report(db: TenantSession, who: Principal, build_id: uuid.UUID, body: s.DefectNew) -> Defect:
    build = builds.visible(db, who, build_id)
    item = projects.deliverable(db, build.deliverable_id)
    project = projects.open_project(db, item.project_id)
    if build.status != "ready":
        raise Conflict("It is still being prepared", code="not_ready")
    pictures = list(dict.fromkeys(body.picture_ids))
    for i in pictures:
        found = uploads.get(db, who, i)
        if found.kind != "defect" or found.status != "ready":
            raise Conflict("The upload is not ready", code="upload_not_ready")
    row = Defect(
        id=uuid.uuid4(), tenant_id=db.tenant_id, number=ops.next_number(db, "defect"),
        deliverable_id=item.id, build_id=build.id, seen_build_id=build.id, title=body.title,
        body=body.body, severity=body.severity, state="open", reported_by_ref=who.actor_ref,
    )  # fmt: skip
    db.add(row)
    db.flush()
    db.add_all(
        DefectPicture(id=uuid.uuid4(), tenant_id=db.tenant_id, defect_id=row.id, upload_id=i)
        for i in pictures
    )
    _entry(db, who, row, "reported", build=build, severity=row.severity)
    _note(db, who, project.id, row, "defect_reported")
    projects.event(
        db, "defect.reported", who, "defect", row.id, number=row.number, severity=row.severity
    )
    if row.severity in SERIOUS:
        _tell(db, who, _Case(row, item, project, [build]), "defect_serious", project.manager_ref)
    return row


def _note(db: TenantSession, who: Principal, project_id: uuid.UUID, row: Defect, kind: str) -> None:
    projects.note(
        db, who, project_id, kind, item=row.deliverable_id, code=code(db.tenant_id, row.number)
    )


# ---------------------------------------------------------------------------- moving on


def _not_own(who: Principal, case: _Case) -> None:
    """Whoever judges it made neither the fix nor the newest build."""
    last = case.newest
    if case.row.fixed_by_ref == who.actor_ref or (last and who.actor_ref in last.maker_refs):
        raise Forbidden("You worked on this, so somebody else must check it", code="own_work")


def _judge(who: Principal, case: _Case) -> Build:
    """QA looks at the newest build. Returns it."""
    who.require(Cap.QA_SIGNOFF)
    _not_own(who, case)
    last = case.newest
    if last is None or last.status != "ready":
        raise Conflict("It is still being prepared", code="not_ready")
    return last


def step(db: TenantSession, who: Principal, defect_id: uuid.UUID, body: s.DefectStep) -> None:
    case = _find(db, defect_id, body.row_version)
    row = case.row
    allowed = {"open": ("fixed", "not_a_defect"), "fixed": ("retested", "not_a_defect", "reopened")}
    if body.step not in allowed.get(row.state, ("reopened",)):
        raise Conflict("The defect is not at that point", code="step_not_possible")
    if body.step in ("not_a_defect", "reopened") and not body.note:
        raise Invalid("Say why", code="reason_needed")
    if body.step == "fixed":
        row.state, row.fixed_by_ref = "fixed", who.actor_ref
        _entry(db, who, row, "fixed", body.note)
        projects.event(db, "defect.fixed", who, "defect", row.id, number=row.number)
        _tell(db, who, case, "defect_fixed", row.reported_by_ref)
    elif body.step == "reopened":
        last = case.newest
        _reopen(db, who, case, body.note, last if last and last.status == "ready" else case.seen)
    else:
        build = _judge(who, case)
        if body.step == "retested" and build.number <= case.seen.number:
            raise Conflict("Make a build with the fix first", code="no_new_build")
        row.state, row.closed_as = "closed", body.step
        row.closed_by_ref, row.closed_build_id = who.actor_ref, build.id
        _entry(db, who, row, body.step, body.note, build)
        _note(db, who, case.project.id, row, "defect_closed")
        projects.event(db, "defect.closed", who, "defect", row.id, number=row.number, how=body.step)


def _reopen(db: TenantSession, who: Principal, case: _Case, text: str, build: Build) -> None:
    row, kind = case.row, "seen_again" if case.row.state == "fixed" else "reopened"
    row.state, row.closed_as, row.closed_by_ref, row.closed_build_id = "open", None, None, None
    row.fixed_by_ref = None
    if build.number > case.seen.number:
        row.seen_build_id = build.id
    _entry(db, who, row, kind, text, build)
    _note(db, who, case.project.id, row, "defect_reopened")
    projects.event(db, "defect.reopened", who, "defect", row.id, number=row.number)


def met(db: TenantSession, who: Principal, defect_id: uuid.UUID, build: Build, text: str) -> Defect:
    """A test failed because of a defect that is known. Whatever was said to be fixed is not."""
    row = rows.one(db, Defect, defect_id, lock=True)
    if row is None or row.deliverable_id != build.deliverable_id:
        raise NotFound("Defect not found")
    case = _find(db, defect_id)
    if row.state == "open":
        if build.number > case.seen.number:
            row.seen_build_id = build.id
        return row
    last = next((b for b in case.builds if b.id == row.closed_build_id), case.seen)
    if build.number > last.number:
        _reopen(db, who, case, text, build)
    elif row.state == "closed":
        raise Conflict("This defect is closed. Report a new one.", code="defect_closed")
    return row


def set_severity(
    db: TenantSession, who: Principal, defect_id: uuid.UUID, body: s.SeverityIn
) -> None:
    case = _find(db, defect_id, body.row_version)
    row, order = case.row, SEVERITIES.index
    if row.state == "closed":
        raise Conflict("The defect is not at that point", code="step_not_possible")
    if body.severity == row.severity:
        return
    if order(body.severity) > order(row.severity):
        # Otherwise somebody could take away what stops the release of their own work.
        _judge(who, case)
        if not body.note:
            raise Invalid("Say why", code="reason_needed")
    was_serious, row.severity = row.severity in SERIOUS, body.severity
    _entry(db, who, row, "severity", body.note, severity=body.severity)
    projects.event(
        db, "defect.severity", who, "defect", row.id, number=row.number, severity=body.severity
    )
    if body.severity in SERIOUS and not was_serious:
        _tell(db, who, case, "defect_serious", case.project.manager_ref)


def note(db: TenantSession, who: Principal, defect_id: uuid.UUID, body: s.DefectNote) -> None:
    case = _find(db, defect_id)
    projects.open_project(db, case.project.id)
    _entry(db, who, case.row, "note", body.text)


def plan(db: TenantSession, who: Principal, defect_id: uuid.UUID, body: s.DefectTask) -> None:
    """The defect becomes a task in the stage where the deliverable is now."""
    case = _find(db, defect_id, body.row_version)
    row = case.row
    if row.task_id or row.state == "closed":
        raise Conflict("The defect is not at that point", code="step_not_possible")
    title = f"Fix {code(db.tenant_id, row.number)}: {row.title}"[:300]
    task = tasks.add(
        db, who, case.item.id,
        studio.TaskIn.model_validate(
            {
                "title": title, "stage_id": case.item.stage_id, "owner_ref": body.owner_ref,
                "due_on": body.due_on, "priority": _URGENCY[row.severity],
                "required": row.severity in SERIOUS,
            }
        ),
    )  # fmt: skip
    db.flush()  # the task first, because the defect points at it
    row.task_id = task
    _entry(db, who, row, "task")


# ---------------------------------------------------------------------------- looking


def listed(
    db: TenantSession, found: Iterable[Defect], numbers: dict[uuid.UUID, int]
) -> list[s.DefectListed]:
    return [s.DefectListed.model_validate(_listed(db, d, numbers)) for d in found]


def _listed(db: TenantSession, d: Defect, numbers: dict[uuid.UUID, int]) -> dict[str, object]:
    return {
        **fields(s.DefectListed, d), "code": code(db.tenant_id, d.number),
        "build": numbers[d.build_id], "seen_build": numbers[d.seen_build_id],
    }  # fmt: skip


def newest_out(build: Build | None) -> s.NewestBuild | None:
    if build is None:
        return None
    return s.NewestBuild(
        id=build.id, number=build.number, kind=build.kind, version=build.version,
        ready=build.status == "ready",
    )  # fmt: skip


def _steps(who: Principal, case: _Case) -> tuple[list[s.Step], str | None]:
    """What this person may do now, and why a retest is not among it."""
    row, last = case.row, case.newest
    if case.project.state != "active":
        return [], None
    if row.state == "closed":
        return ["reopened"], None
    own = row.fixed_by_ref == who.actor_ref or bool(last and who.actor_ref in last.maker_refs)
    qa = Cap.QA_SIGNOFF in who.caps and last is not None and last.status == "ready"
    dismiss: list[s.Step] = ["not_a_defect"] if qa and not own else []
    if row.state == "open":
        return ["fixed", *dismiss], None
    why = (
        "no_new_build"
        if last is None or last.number <= case.seen.number or last.status != "ready"
        else "own_work"
        if own
        else None
    )
    retest: list[s.Step] = ["retested"] if qa and why is None else []
    return [*retest, "reopened", *dismiss], why


def shown(db: TenantSession, who: Principal, defect_id: uuid.UUID) -> s.DefectOut:
    case = _find(db, defect_id)
    row, storage = case.row, private_storage()
    entries = repo.entries(db, row.id)
    task = rows.one(db, ProjectTask, row.task_id) if row.task_id else None
    refs = {e.by_ref for e in entries} | {row.reported_by_ref}
    if task and task.owner_ref:
        refs.add(task.owner_ref)
    names, numbers = people.names(db, refs), {b.id: b.number for b in case.builds}
    steps, why = _steps(who, case)
    active = case.project.state == "active"
    may_plan = active and Cap.PROJECT_MANAGE in who.caps and not task and row.state != "closed"
    return s.DefectOut.model_validate(
        {
            **_listed(db, row, numbers),
            "body": row.body, "project_id": case.project.id, "project": case.project.title,
            "deliverable_id": case.item.id, "deliverable": case.item.title,
            "build_id": row.build_id, "newest": newest_out(case.newest),
            "reported_by": names.get(row.reported_by_ref),
            "pictures": [
                storage.presign_view(u.object_key, u.media_type or "")
                for u in repo.pictures(db, row.id)
                if u.object_key
            ],
            "entries": [
                {
                    **fields(s.DefectEntryOut, e), "by": names.get(e.by_ref),
                    "build": numbers.get(e.build_id) if e.build_id else None,
                }
                for e in entries
            ],
            "task": s.LinkedTask(
                title=task.title, owner=names.get(task.owner_ref or ""), due_on=task.due_on,
                done=task.done_at is not None,
            )
            if task
            else None,
            "steps": steps, "retest_blocked": why,
            "may_lower": "not_a_defect" in steps, "may_edit": active and row.state != "closed",
            "may_plan": may_plan, "crew": projects.crew(db) if may_plan else [],
            "row_version": row.row_version,
        }
    )  # fmt: skip
