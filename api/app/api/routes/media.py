from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentPrincipal, requires
from app.api.routes.sources import attachment, read_upload
from app.api.serializers import Names, media_view
from app.core.errors import Forbidden, NotFound
from app.core.security import Capability
from app.models import LanguageVariant, MediaAsset, MediaState, ObjectVersion
from app.services import governance, media, storage

router = APIRouter(tags=["media"])
STAFF = [requires(Capability.KNOWLEDGE_READ)]


def _variant(version: ObjectVersion, language: str) -> LanguageVariant:
    variant = version.variant(language)
    if variant is None:
        raise NotFound(f"No '{language}' variant for this version")
    return variant


class SlideIn(BaseModel):
    language: str


class AnnotationIn(BaseModel):
    x: float
    y: float
    label: str = Field(min_length=1, max_length=200)
    source_label: str | None = None


class AnnotateIn(BaseModel):
    figure_id: str
    language: str
    annotations: list[AnnotationIn] = Field(min_length=1, max_length=40)


class NoteIn(BaseModel):
    note: str = ""


@router.get("/media", dependencies=STAFF)
def list_pending_media(
    db: DB, principal: CurrentPrincipal, state: MediaState = MediaState.DRAFT
) -> list[dict]:
    """Media across versions in a given approval state (review queue)."""
    names = Names(db)
    rows = db.scalars(
        select(MediaAsset)
        .where(
            MediaAsset.tenant_id == principal.tenant_id,
            MediaAsset.state == state,
            MediaAsset.stale.is_(False),
        )
        .order_by(MediaAsset.created_at)
    ).all()
    return [media_view(m, names) for m in rows]


@router.get("/versions/{version_id}/media", dependencies=STAFF)
def list_media(version_id: str, db: DB, principal: CurrentPrincipal) -> list[dict]:
    governance.get_version(db, principal.tenant_id, version_id)
    names = Names(db)
    return [media_view(m, names) for m in media.list_media(db, principal.tenant_id, version_id)]


@router.post("/versions/{version_id}/media/slide", status_code=201, dependencies=STAFF)
def create_slide(version_id: str, body: SlideIn, db: DB, principal: CurrentPrincipal) -> dict:
    version = governance.get_version(db, principal.tenant_id, version_id)
    item = media.create_slide(db, principal, version, _variant(version, body.language))
    return media_view(item, Names(db))


@router.post("/versions/{version_id}/media/narration", status_code=201, dependencies=STAFF)
async def attach_narration(
    version_id: str,
    db: DB,
    principal: CurrentPrincipal,
    file: Annotated[UploadFile, File()],
    language: Annotated[str, Form()],
    rights_id: Annotated[str, Form()],
    license_note: Annotated[str, Form()] = "",
) -> dict:
    version = governance.get_version(db, principal.tenant_id, version_id)
    data = await read_upload(file)
    item = media.attach_narration(
        db,
        principal,
        version,
        _variant(version, language),
        filename=file.filename or "narration",
        data=data,
        rights_id=rights_id,
        license_note=license_note,
    )
    return media_view(item, Names(db))


@router.get("/versions/{version_id}/narration-script", dependencies=STAFF)
def narration_script(version_id: str, language: str, db: DB, principal: CurrentPrincipal) -> dict:
    version = governance.get_version(db, principal.tenant_id, version_id)
    return {"language": language, "script": media.narration_script(_variant(version, language))}


@router.post("/versions/{version_id}/media/figure", status_code=201, dependencies=STAFF)
async def import_figure(
    version_id: str,
    db: DB,
    principal: CurrentPrincipal,
    file: Annotated[UploadFile, File()],
    rights_id: Annotated[str, Form()],
    license_note: Annotated[str, Form()] = "",
) -> dict:
    version = governance.get_version(db, principal.tenant_id, version_id)
    data = await read_upload(file)
    item = media.import_source_figure(
        db,
        principal,
        version,
        filename=file.filename or "figure",
        data=data,
        rights_id=rights_id,
        license_note=license_note,
    )
    return media_view(item, Names(db))


@router.post("/versions/{version_id}/media/annotated", status_code=201, dependencies=STAFF)
def annotate(version_id: str, body: AnnotateIn, db: DB, principal: CurrentPrincipal) -> dict:
    version = governance.get_version(db, principal.tenant_id, version_id)
    figure = media.get_media(db, principal.tenant_id, body.figure_id)
    annotations: list[dict[str, Any]] = [a.model_dump() for a in body.annotations]
    item = media.annotate_figure(
        db, principal, version, _variant(version, body.language), figure, annotations
    )
    return media_view(item, Names(db))


@router.post("/media/{media_id}/approve", dependencies=STAFF)
def approve(media_id: str, body: NoteIn, db: DB, principal: CurrentPrincipal) -> dict:
    item = media.approve_media(
        db, principal, media.get_media(db, principal.tenant_id, media_id), body.note
    )
    return media_view(item, Names(db))


@router.post("/media/{media_id}/reject", dependencies=STAFF)
def reject(media_id: str, body: NoteIn, db: DB, principal: CurrentPrincipal) -> dict:
    item = media.reject_media(
        db, principal, media.get_media(db, principal.tenant_id, media_id), body.note or "rejected"
    )
    return media_view(item, Names(db))


@router.get("/media/{media_id}/file")
def media_file(media_id: str, db: DB, principal: CurrentPrincipal) -> Response:
    item = media.get_media(db, principal.tenant_id, media_id)
    version = db.get(ObjectVersion, item.version_id)
    if version is None or not media.can_view_file(principal, item, version):
        raise Forbidden("This media is not available to you")
    ext = item.storage_path.rsplit(".", 1)[-1]
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    if item.mime_type == "image/svg+xml":
        headers["Content-Security-Policy"] = (
            "default-src 'none'; img-src data:; style-src 'unsafe-inline'"
        )
    if ext == "pptx":
        headers["Content-Disposition"] = attachment(f"{item.title}.pptx")
    return Response(
        storage.read_bytes(item.storage_path), media_type=item.mime_type, headers=headers
    )
