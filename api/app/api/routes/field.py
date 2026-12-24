"""The offline copy on a worker's phone. No model is reachable from here (invariant 10)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, HomeDB, needs
from app.core.capabilities import Cap
from app.schemas import field as s
from app.services import field, limits

router = APIRouter(prefix="/api", tags=["field"])
KEEP = needs(Cap.KNOWLEDGE_QUERY, home_only=True)


@router.get("/field/copy", dependencies=KEEP)
def known(who: CurrentUser, db: HomeDB) -> s.CopyOut:
    """Lets the app notice that the browser has deleted a copy."""
    return field.known(db, who)


@router.delete("/field/copy", status_code=204, dependencies=KEEP)
def remove(who: CurrentUser, db: HomeDB) -> None:
    field.remove(db, who)


@router.post("/field/sync", dependencies=KEEP)
def sync(body: s.SyncIn, who: CurrentUser, db: HomeDB) -> s.FieldPlan:
    limits.hit(limits.FIELD, str(who.user_id))
    return field.plan(db, who, body)


@router.post("/field/guides", dependencies=KEEP)
def texts(body: s.GuidesIn, who: CurrentUser, db: HomeDB) -> list[s.KeptGuide]:
    limits.hit(limits.FIELD, str(who.user_id))
    return field.texts(db, who, body)


@router.post("/field/lessons", dependencies=KEEP)
def lessons(body: s.LessonsIn, who: CurrentUser, db: HomeDB) -> list[s.KeptLesson]:
    limits.hit(limits.FIELD, str(who.user_id))
    return field.lessons(db, who, body)


@router.post("/field/finish", dependencies=KEEP)
def finish(body: s.FinishIn, who: CurrentUser, db: HomeDB) -> s.FinishOut:
    limits.hit(limits.FIELD, str(who.user_id))
    return field.finish(db, who, body)


@router.get("/versions/{version_id}/reach", dependencies=needs(Cap.VERSION_REVIEW))
def reach(version_id: uuid.UUID, who: CurrentUser, db: DB) -> s.ReachOut:
    """Who opened this version, and which phones still hold it."""
    return field.reach(db, who, version_id)
