from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import knowledge as s
from app.services.knowledge import extraction, sources

router = APIRouter(prefix="/api/sources", tags=["sources"])
READ = needs(Cap.KNOWLEDGE_READ, Cap.SOURCE_UPLOAD)


def _out(row: sources.Listed) -> s.SourceOut:
    return s.SourceOut.model_validate(
        s.fields(s.SourceOut, row.source)
        | {
            "pages": row.pages,
            "scanned_pages": row.scanned_pages,
            "lowest_confidence": row.lowest_confidence,
        }
    )


@router.get("", dependencies=READ)
def list_sources(db: DB) -> list[s.SourceOut]:
    return [_out(r) for r in sources.listing(db)]


@router.post("", status_code=201, dependencies=needs(Cap.SOURCE_UPLOAD))
def add_source(body: s.SourceNew, who: CurrentUser, db: DB) -> s.SourceOut:
    return _out(sources.listed(db, sources.add(db, who, **body.model_dump())))


@router.get("/{source_id}", dependencies=READ)
def get_source(source_id: uuid.UUID, db: DB) -> s.SourceDetail:
    return s.SourceDetail(
        source=_out(sources.listed(db, sources.get(db, source_id))),
        runs=[s.RunOut.model_validate(r) for r in sources.runs(db, source_id)],
        model_available=sources.model_available(),
    )


@router.get("/{source_id}/pages", dependencies=READ)
def source_pages(source_id: uuid.UUID, db: DB) -> list[s.PageOut]:
    return [
        s.PageOut.model_validate(
            s.fields(s.PageOut, p.row)
            | {"low_confidence": p.low_confidence, "image_url": p.image_url}
        )
        for p in sources.pages(db, source_id)
    ]


@router.get("/{source_id}/file", dependencies=READ)
def source_file(source_id: uuid.UUID, db: DB) -> s.LinkOut:
    return s.LinkOut(url=sources.download(db, source_id))


@router.post("/{source_id}/draft", status_code=202, dependencies=needs(Cap.DRAFT_EDIT))
def draft_guides(source_id: uuid.UUID, body: s.RunNew, who: CurrentUser, db: DB) -> s.RunOut:
    """Proposes drafts in the worker. A person edits and approves whatever it finds."""
    return s.RunOut.model_validate(extraction.request(db, who, source_id, body.engine))
