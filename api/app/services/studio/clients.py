"""What a client sees of a project: progress, dates and change requests. Nothing internal."""

from __future__ import annotations

import uuid

from app.core.db import TenantSession
from app.models import Deliverable, ProjectStage
from app.repositories import studio as store
from app.schemas import studio as s
from app.schemas.knowledge import fields
from app.services.studio import changes, projects

#: The steps of a change request that both sides see.
_SHOWN = frozenset(
    {
        "change_asked", "change_estimated", "change_accepted", "change_declined",
        "change_started", "change_done", "dates_moved",
    }
)  # fmt: skip


def projects_of(db: TenantSession) -> list[s.ClientProject]:
    found = store.projects(db)
    ids = [p.id for p in found]
    stages: dict[uuid.UUID, list[ProjectStage]] = {}
    items: dict[uuid.UUID, list[Deliverable]] = {}
    for x in store.stages(db, ids):
        stages.setdefault(x.project_id, []).append(x)
    for d in store.deliverables(db, ids):
        items.setdefault(d.project_id, []).append(d)
    return [
        s.ClientProject(
            **fields(s.ClientProject, p) | {
                "code": projects.code(db.tenant_id, p.number),
                "stages": [x.title for x in stages[p.id]],
                "deliverables": [
                    s.ClientDeliverable(
                        id=d.id, title=d.title, due_at=d.due_at, finished=d.finished_at is not None,
                        stage=next(i for i, x in enumerate(stages[p.id]) if x.id == d.stage_id),
                    )
                    for d in items.get(p.id, [])
                ],
            }
        )
        for p in found
    ]  # fmt: skip


def changes_of(db: TenantSession, project_id: uuid.UUID) -> s.ChangesOut:
    out = changes.listing(db, project_id)
    for c in out.changes:
        c.history = [e for e in c.history if e.kind in _SHOWN]
    return out
