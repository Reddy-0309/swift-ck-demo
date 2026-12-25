"""Files on tasks. They are downloaded and never shown inside the platform."""

from __future__ import annotations

import uuid

from app.adapters.storage import private_storage
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import ProjectTask, TaskFile
from app.repositories import ops, rows
from app.repositories import together as repo
from app.schemas import together as s
from app.services import uploads
from app.services.knowledge import people
from app.services.studio import projects

MOST = 20


def _task(db: TenantSession, task_id: uuid.UUID) -> ProjectTask:
    row = rows.one(db, ProjectTask, task_id)
    if row is None:
        raise NotFound("Task not found")
    return row


def _file(db: TenantSession, file_id: uuid.UUID) -> TaskFile:
    row = rows.one(db, TaskFile, file_id)
    if row is None:
        raise NotFound("File not found")
    return row


def _may_remove(who: Principal, row: TaskFile) -> bool:
    return row.by_ref == who.actor_ref or Cap.PROJECT_MANAGE in who.caps


def listing(db: TenantSession, who: Principal, task_id: uuid.UUID) -> list[s.TaskFileOut]:
    found = repo.files(db, _task(db, task_id).id)
    names = people.names(db, {f.by_ref for f, _ in found})
    return [
        s.TaskFileOut(
            id=f.id, name=u.filename, size=u.size, by=names.get(f.by_ref), at=f.at,
            may_remove=_may_remove(who, f),
        )
        for f, u in found
    ]  # fmt: skip


def add(db: TenantSession, who: Principal, task_id: uuid.UUID, upload_id: uuid.UUID) -> uuid.UUID:
    task = _task(db, task_id)
    item = projects.deliverable(db, task.deliverable_id)
    project = projects.open_project(db, item.project_id)
    upload = uploads.get(db, who, upload_id)
    if upload.kind != "task" or upload.status != "ready":
        raise Conflict("The upload is not ready", code="upload_not_ready")
    there = repo.files(db, task.id)
    if any(u.sha256 == upload.sha256 for _, u in there):
        raise Conflict("This file is already here", code="file_already_there")
    if len(there) >= MOST:
        raise Conflict("A task holds up to 20 files", code="too_many_files")
    row = TaskFile(
        id=uuid.uuid4(), tenant_id=db.tenant_id, task_id=task.id, upload_id=upload.id,
        by_ref=who.actor_ref, at=utcnow(),
    )  # fmt: skip
    db.add(row)
    projects.note(
        db, who, project.id, "task_file", item=item.id, task=task.title, file=upload.filename
    )
    return row.id


def link(db: TenantSession, file_id: uuid.UUID) -> str:
    upload = ops.upload(db, _file(db, file_id).upload_id)
    if upload is None or upload.object_key is None:
        raise NotFound("File not found")
    return private_storage().presign_download(upload.object_key, upload.filename)


def drop(db: TenantSession, who: Principal, file_id: uuid.UUID) -> None:
    row = _file(db, file_id)
    if not _may_remove(who, row):
        raise Forbidden("Only who added it, or the project manager", code="not_the_writer")
    task, upload = _task(db, row.task_id), ops.upload(db, row.upload_id)
    item = projects.deliverable(db, task.deliverable_id)
    project = projects.open_project(db, item.project_id)
    projects.note(
        db, who, project.id, "task_file_removed", item=item.id, task=task.title,
        file=upload.filename if upload else "",
    )  # fmt: skip
    db.delete(row)
