from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import identity as s
from app.services import trust, uploads

router = APIRouter(prefix="/api", tags=["trust"])
UPLOAD_CAPS = sorted({c for k in uploads.KINDS.values() for c in k.caps})


@router.get("/audit", dependencies=needs(Cap.AUDIT_VIEW))
def audit_entries(
    db: DB,
    before: Annotated[int | None, Query(ge=1)] = None,
    action: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> s.AuditPage:
    rows, more = trust.audit_page(db, before=before, action=action, limit=limit)
    items = [
        s.AuditOut(
            actor_name=r.actor_name,
            **{
                f: getattr(r.entry, f)
                for f in ("seq", "at", "actor_ref", "action", "entity_type", "entity_id", "details")
            },
        )
        for r in rows
    ]
    return s.AuditPage(items=items, next_before=more)


@router.get("/audit/verify", dependencies=needs(Cap.AUDIT_VIEW))
def verify_audit(db: DB) -> s.ChainOut:
    return s.ChainOut.model_validate(trust.verify(db))


@router.post("/uploads", status_code=201, dependencies=needs(*UPLOAD_CAPS))
def start_upload(body: s.UploadNew, who: CurrentUser, db: DB) -> s.UploadStarted:
    started = uploads.start(
        db, who, kind=body.kind, filename=body.filename, size=body.size, sha256=body.sha256
    )
    return s.UploadStarted.model_validate(started)


@router.post("/uploads/{upload_id}/complete", dependencies=needs(*UPLOAD_CAPS))
def finish_upload(
    upload_id: uuid.UUID, body: s.UploadFinish, who: CurrentUser, db: DB
) -> s.UploadOut:
    return s.UploadOut.model_validate(uploads.finish(db, who, upload_id, body.etags))


@router.get("/uploads/{upload_id}", dependencies=needs(*UPLOAD_CAPS))
def get_upload(upload_id: uuid.UUID, who: CurrentUser, db: DB) -> s.UploadOut:
    return s.UploadOut.model_validate(uploads.get(db, who, upload_id))
