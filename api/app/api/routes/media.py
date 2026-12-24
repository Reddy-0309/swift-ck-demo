from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.principal import Principal
from app.core.security import utcnow
from app.schemas import knowledge as s
from app.services.knowledge import media

router = APIRouter(prefix="/api", tags=["media"])


def _out(who: Principal, x: media.Shown) -> s.MediaOut:
    return s.MediaOut.model_validate(
        s.fields(s.MediaOut, x.asset)
        | {
            "rights": x.rights,
            "rights_expired": media.expired(x.rights, utcnow()),
            "mine": x.asset.created_by_ref == who.actor_ref,
            "url": x.url,
        }
    )


def _one(db: TenantSession, who: Principal, media_id: uuid.UUID) -> s.MediaOut:
    return _out(who, media.shown(db, media_id))


@router.get("/guides/{guide_id}/media", dependencies=needs(Cap.KNOWLEDGE_READ))
def guide_media(guide_id: uuid.UUID, who: CurrentUser, db: DB) -> list[s.MediaOut]:
    return [_out(who, x) for x in media.listing(db, guide_id)]


@router.get("/versions/{version_id}/script", dependencies=needs(Cap.KNOWLEDGE_READ))
def narration_script(
    version_id: uuid.UUID, db: DB, language: Annotated[str, Query(min_length=2, max_length=8)]
) -> s.ScriptOut:
    title, lines = media.script(db, version_id, language)
    return s.ScriptOut(title=title, lines=[s.ScriptLineOut.model_validate(x) for x in lines])


@router.post("/media", status_code=201, dependencies=needs(Cap.MEDIA_PRODUCE))
def create_media(body: s.MediaNew, who: CurrentUser, db: DB) -> s.MediaOut:
    values = body.model_dump(exclude={"labels"})
    labels = [media.Label(**x.model_dump()) for x in body.labels]
    return _one(db, who, media.create(db, who, **values, labels=labels).id)


@router.post("/media/{media_id}/listened", dependencies=needs(Cap.LANGUAGE_APPROVE))
def media_listened(media_id: uuid.UUID, body: s.Versioned, who: CurrentUser, db: DB) -> s.MediaOut:
    return _one(db, who, media.listened(db, who, media_id, body.row_version).id)


@router.post("/media/{media_id}/approve", dependencies=needs(Cap.MEDIA_APPROVE))
def approve_media(media_id: uuid.UUID, body: s.Versioned, who: CurrentUser, db: DB) -> s.MediaOut:
    return _one(db, who, media.approve(db, who, media_id, body.row_version).id)


@router.post("/media/{media_id}/keep", dependencies=needs(Cap.MEDIA_PRODUCE))
def keep_media(media_id: uuid.UUID, body: s.Versioned, who: CurrentUser, db: DB) -> s.MediaOut:
    return _one(db, who, media.keep(db, who, media_id, body.row_version).id)


@router.post("/media/{media_id}/withdraw", dependencies=needs(Cap.MEDIA_APPROVE, Cap.MEDIA_PRODUCE))
def withdraw_media(media_id: uuid.UUID, who: CurrentUser, db: DB) -> s.MediaOut:
    return _one(db, who, media.withdraw(db, who, media_id).id)


@router.get("/rights", dependencies=needs(Cap.RIGHTS_MANAGE, Cap.MEDIA_PRODUCE))
def list_rights(db: DB) -> list[s.RightsOut]:
    return [s.RightsOut.model_validate(r) for r in media.all_rights(db)]


@router.post("/rights", status_code=201, dependencies=needs(Cap.RIGHTS_MANAGE))
def record_rights(body: s.RightsNew, who: CurrentUser, db: DB) -> s.RightsOut:
    return s.RightsOut.model_validate(media.record_rights(db, who, **body.model_dump()))


@router.put("/rights/{rights_id}", dependencies=needs(Cap.RIGHTS_MANAGE))
def change_rights(
    rights_id: uuid.UUID, body: s.RightsChange, who: CurrentUser, db: DB
) -> s.RightsOut:
    return s.RightsOut.model_validate(media.change_rights(db, who, rights_id, **body.model_dump()))


@router.get("/slide-templates", dependencies=needs(Cap.MEDIA_PRODUCE))
def list_templates(db: DB) -> list[s.TemplateOut]:
    return [s.TemplateOut.model_validate(t) for t in media.all_templates(db)]


@router.post("/slide-templates", status_code=201, dependencies=needs(Cap.MEDIA_PRODUCE))
def add_template(body: s.TemplateNew, who: CurrentUser, db: DB) -> s.TemplateOut:
    return s.TemplateOut.model_validate(media.add_template(db, who, **body.model_dump()))
