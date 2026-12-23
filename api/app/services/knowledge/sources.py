"""Client documents: added from a checked upload, read in the worker, never edited."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from app import parsing
from app.adapters.storage import private_storage
from app.core import audit
from app.core.config import get_settings
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import sha256_hex
from app.jobs.queue import enqueue
from app.models import ExtractionRun, Source, SourcePage
from app.repositories import knowledge as repo
from app.repositories import ops
from app.services import uploads
from app.services.knowledge import people

#: Pages read with less certainty than this are pointed out to the reviewer.
LOW_CONFIDENCE = 70


def clean_key(value: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "-", value.upper()).strip("-")[:64]


def add(
    db: TenantSession,
    actor: Principal,
    *,
    upload_id: uuid.UUID,
    title: str,
    language: str,
    document_key: str = "",
) -> Source:
    upload = uploads.get(db, actor, upload_id, lock=True)
    if upload.kind not in ("document", "image") or upload.status != "ready":
        raise Conflict("The file is not ready yet", code="upload_not_ready")
    assert upload.object_key and upload.media_type
    if (same := repo.source_by_hash(db, upload.sha256)) and same.status == "failed":
        # The reader may have been at fault. Try the same document again.
        same.status, same.reason = "processing", None
        enqueue(db, "source.read", source_id=str(same.id))
        return same
    if same:
        raise Conflict(
            f"This file is already here as {same.document_key}, revision {same.revision}",
            code="duplicate_source",
        )
    return create(
        db,
        actor_ref=actor.actor_ref,
        document_key=document_key or PurePosixPath(upload.filename).stem,
        title=title,
        language=language,
        filename=upload.filename,
        media_type=upload.media_type,
        object_key=upload.object_key,
        sha256=upload.sha256,
        size=upload.size,
    )


def create(
    db: TenantSession, *, actor_ref: str, document_key: str, language: str, **file: Any
) -> Source:
    people.check_language(language)
    key = clean_key(document_key)
    if not key:
        raise Invalid("Give the document a number or short name", code="invalid_document_key")
    row = Source(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        document_key=key,
        revision=ops.next_number(db, f"source:{sha256_hex(key)[:32]}"),
        language=language,
        status="processing",
        findings=[],
        created_by_ref=actor_ref,
        **file,
    )
    db.add(row)
    db.flush()
    audit.record(
        db,
        "source.added",
        entity_type="source",
        entity_id=str(row.id),
        actor_ref=actor_ref,
        document_key=key,
        revision=row.revision,
        sha256=row.sha256,
        language=language,
    )
    enqueue(db, "source.read", source_id=str(row.id))
    return row


def get(db: TenantSession, source_id: uuid.UUID, *, lock: bool = False) -> Source:
    row = repo.one(db, Source, source_id, lock=lock)
    if row is None:
        raise NotFound("Document not found")
    return row


# ---------------------------------------------------------------------------- in the worker


@dataclass
class Read:
    pages: list[dict[str, Any]]
    findings: list[dict[str, Any]]
    error: str | None = None


def read_file(source: Source) -> Read:
    """No transaction is open while this runs: a long scan must not hold one."""
    storage = private_storage()
    data = b"".join(storage.read(source.object_key))
    try:
        with parsing.run(
            "read", data, media_type=source.media_type, language=source.language
        ) as out:
            pages: list[dict[str, Any]] = out.reply["pages"]
            for number, page in enumerate(pages, start=1):
                if page["image"]:
                    key = f"{source.tenant_id}/pages/{source.id}/{number}.jpg"
                    storage.put(key, out.file(page["image"]), "image/jpeg")
                    page["image"] = key
            return Read(pages, out.reply["findings"])
    except parsing.ParseError as exc:
        return Read([], [], exc.code)


def finish(db: TenantSession, source_id: uuid.UUID, result: Read) -> None:
    source = get(db, source_id, lock=True)
    if source.status != "processing":
        return  # another attempt of this job already finished
    if result.error:
        source.status, source.reason = "failed", result.error
        audit.record(
            db,
            "source.failed",
            entity_type="source",
            entity_id=str(source.id),
            actor_ref=source.created_by_ref,
            reason=result.error,
        )
        return
    db.add_all(
        SourcePage(
            tenant_id=db.tenant_id,
            source_id=source.id,
            number=number,
            text=page["text"],
            position=page["position"],
            lines=page["lines"],
            ocr=page["ocr"],
            confidence=page["confidence"],
            image_key=page["image"],
        )
        for number, page in enumerate(result.pages, start=1)
    )
    source.status, source.findings = "ready", result.findings
    db.flush()
    flagged = 0
    # A slow older revision may finish after a newer one: always point at the newest.
    newest = repo.newer_ready_revision(db, source) or source
    if newest is not source:
        source.superseded_by = newest.id
    old = [s for s in repo.older_revisions(db, newest) if s.status == "ready"]
    for row in old:
        row.superseded_by = newest.id
    if old:
        flagged = repo.flag_guides_using(db, [s.id for s in old])
    audit.record(
        db,
        "source.read",
        entity_type="source",
        entity_id=str(source.id),
        actor_ref=source.created_by_ref,
        pages=len(result.pages),
        scanned_pages=sum(p["ocr"] for p in result.pages),
        findings=len(result.findings),
        flagged_guides=flagged,
    )


# ---------------------------------------------------------------------------- reading


@dataclass
class Listed:
    source: Source
    pages: int
    scanned_pages: int
    lowest_confidence: int | None


def listing(db: TenantSession) -> list[Listed]:
    rows = repo.sources(db)
    counts = repo.page_summaries(db, [r.id for r in rows])
    return [Listed(r, *counts.get(r.id, (0, 0, None))) for r in rows]


def listed(db: TenantSession, row: Source) -> Listed:
    return Listed(row, *repo.page_summaries(db, [row.id]).get(row.id, (0, 0, None)))


def model_available() -> bool:
    settings = get_settings()
    return bool(settings.llm_url and settings.llm_model)


@dataclass
class Page:
    row: SourcePage
    image_url: str | None

    @property
    def low_confidence(self) -> bool:
        return self.row.confidence is not None and self.row.confidence < LOW_CONFIDENCE


def texts(db: TenantSession, source_id: uuid.UUID) -> Sequence[SourcePage]:
    return repo.pages(db, get(db, source_id).id)


def pages(db: TenantSession, source_id: uuid.UUID) -> list[Page]:
    source = get(db, source_id)
    storage = private_storage()
    return [
        Page(
            p,
            storage.presign_download(p.image_key, f"{source.document_key}-{p.number}.jpg")
            if p.image_key
            else None,
        )
        for p in repo.pages(db, source_id)
    ]


def download(db: TenantSession, source_id: uuid.UUID) -> str:
    source = get(db, source_id)
    return private_storage().presign_download(source.object_key, source.filename)


def runs(db: TenantSession, source_id: uuid.UUID) -> Sequence[ExtractionRun]:
    return repo.runs(db, get(db, source_id).id)
