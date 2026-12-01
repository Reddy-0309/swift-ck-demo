from __future__ import annotations

import re
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import DB, CurrentPrincipal, requires
from app.api.serializers import Names, source_detail, source_summary, version_summary
from app.core.config import get_settings
from app.core.errors import ValidationFailed
from app.core.security import Capability
from app.models import SourceDocument
from app.services import governance, storage
from app.services.extraction import get_extractor

router = APIRouter(
    prefix="/sources", tags=["sources"], dependencies=[requires(Capability.KNOWLEDGE_READ)]
)


async def read_upload(upload: UploadFile) -> bytes:
    limit = get_settings().max_upload_bytes
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise ValidationFailed(f"File exceeds the {limit // (1024 * 1024)} MB limit")
    return data


@router.get("")
def list_sources(db: DB, principal: CurrentPrincipal) -> list[dict]:
    names = Names(db)
    rows = db.scalars(
        select(SourceDocument)
        .where(SourceDocument.tenant_id == principal.tenant_id)
        .order_by(SourceDocument.document_key, SourceDocument.revision.desc())
    ).all()
    return [source_summary(s, names) for s in rows]


@router.post("", status_code=201)
async def upload_source(
    db: DB,
    principal: CurrentPrincipal,
    file: Annotated[UploadFile, File()],
    rights_cleared: Annotated[bool, Form()],
    rights_note: Annotated[str, Form()] = "",
    synthetic: Annotated[bool, Form()] = True,
    document_key: Annotated[str | None, Form()] = None,
    title: Annotated[str | None, Form()] = None,
    language: Annotated[str, Form()] = "en",
) -> dict:
    data = await read_upload(file)
    source = governance.upload_source(
        db,
        principal,
        filename=file.filename or "upload",
        data=data,
        rights_cleared=rights_cleared,
        rights_note=rights_note,
        synthetic=synthetic,
        document_key=document_key or None,
        title=title or None,
        language=language,
    )
    return source_summary(source, Names(db))


@router.get("/{source_id}")
def get_source(source_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    return source_detail(governance.get_source(db, principal.tenant_id, source_id), Names(db))


@router.get("/{source_id}/file")
def download_source(source_id: str, db: DB, principal: CurrentPrincipal) -> Response:
    source = governance.get_source(db, principal.tenant_id, source_id)
    return Response(
        storage.read_bytes(source.storage_path),
        media_type=source.media_type,
        headers={"Content-Disposition": attachment(source.filename)},
    )


def attachment(filename: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)[:120] or "download"
    return f'attachment; filename="{safe}"'


class ExtractRequest(BaseModel):
    extractor: Literal["heuristic", "ollama"] | None = None


@router.post("/{source_id}/extract")
def extract(source_id: str, body: ExtractRequest, db: DB, principal: CurrentPrincipal) -> dict:
    source = governance.get_source(db, principal.tenant_id, source_id)
    report = governance.extract_drafts(db, principal, source, get_extractor(body.extractor))
    names = Names(db)
    return {
        "method": report.method,
        "error": report.error,
        "drafts": [version_summary(v, names) for v in report.created_versions],
        "rejected_blocks": report.rejected_blocks,
    }
