"""Direct-to-storage uploads: presign, quarantine, check, accept (docs/ARCHITECTURE.md §6)."""

from __future__ import annotations

import hashlib
import math
import re
import uuid
from dataclasses import dataclass
from datetime import timedelta
from pathlib import PurePosixPath

from app.adapters.storage import StorageError, private_storage
from app.core import audit
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.jobs.queue import enqueue
from app.models import Upload
from app.repositories import ops
from app.services import limits

MB = 1024 * 1024
PART = 16 * MB
OFFICE = "application/vnd.openxmlformats-officedocument"


@dataclass(frozen=True)
class Kind:
    caps: tuple[Cap, ...]
    max_bytes: int
    types: dict[str, str]  # file extension to media type
    limit: limits.Limit = limits.UPLOADS


KINDS = {
    "document": Kind(
        (Cap.SOURCE_UPLOAD,),
        50 * MB,
        {
            ".pdf": "application/pdf",
            ".docx": f"{OFFICE}.wordprocessingml.document",
            ".pptx": f"{OFFICE}.presentationml.presentation",
            ".txt": "text/plain",
            ".md": "text/markdown",
        },
    ),
    "image": Kind(
        (Cap.SOURCE_UPLOAD, Cap.ASSET_MANAGE, Cap.BRANDING_MANAGE, Cap.COURSE_MANAGE),
        20 * MB,
        {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"},
    ),
    "template": Kind(
        (Cap.MEDIA_PRODUCE,), 50 * MB, {".pptx": f"{OFFICE}.presentationml.presentation"}
    ),
    "audio": Kind(
        (Cap.MEDIA_PRODUCE,),
        200 * MB,
        {
            ".mp3": "audio/mpeg",
            ".wav": "audio/wav",
            ".m4a": "audio/mp4",
            ".ogg": "audio/ogg",
        },
    ),
    "package": Kind(
        (Cap.COURSE_MANAGE, Cap.MEDIA_PRODUCE, Cap.PROJECT_MANAGE),
        500 * MB,
        {".zip": "application/zip"},
    ),
    "video": Kind(
        (Cap.MEDIA_PRODUCE, Cap.COURSE_MANAGE, Cap.PROJECT_MANAGE),
        5120 * MB,
        {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"},
    ),
    #: What a client looks at, and what shows that a release check was done.
    "review": Kind(
        (Cap.PROJECT_MANAGE, Cap.STORYBOARD_EDIT, Cap.MEDIA_PRODUCE, Cap.QA_SIGNOFF),
        100 * MB,
        {
            ".pdf": "application/pdf",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
        },
    ),
    #: What a tester saw.
    "defect": Kind(
        (Cap.PROJECT_MANAGE, Cap.STORYBOARD_EDIT, Cap.MEDIA_PRODUCE, Cap.QA_SIGNOFF),
        10 * MB,
        {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"},
        limits.PICTURES,
    ),
    #: What belongs to a task: a brief, a script, a picture. Only the team sees it.
    "task": Kind(
        (Cap.PROJECT_MANAGE, Cap.STORYBOARD_EDIT, Cap.MEDIA_PRODUCE, Cap.QA_SIGNOFF),
        50 * MB,
        {
            ".pdf": "application/pdf",
            ".docx": f"{OFFICE}.wordprocessingml.document",
            ".pptx": f"{OFFICE}.presentationml.presentation",
            ".xlsx": f"{OFFICE}.spreadsheetml.sheet",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        },
    ),
    "order": Kind(
        (Cap.ORDER_PLACE,),
        20 * MB,
        {
            ".pdf": "application/pdf",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
        },
    ),
    #: What a learner hands in for an assignment.
    "work": Kind(
        (Cap.COURSE_LEARN,),
        50 * MB,
        {
            ".pdf": "application/pdf",
            ".docx": f"{OFFICE}.wordprocessingml.document",
            ".pptx": f"{OFFICE}.presentationml.presentation",
            ".xlsx": f"{OFFICE}.spreadsheetml.sheet",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
        },
    ),
}


def content_matches(media_type: str, head: bytes) -> bool:
    """Compare the first bytes with the claimed type. The file name proves nothing."""
    if media_type == "application/pdf":
        return head.startswith(b"%PDF-")
    if media_type == "image/png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if media_type == "image/jpeg":
        return head.startswith(b"\xff\xd8\xff")
    if media_type == "image/webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if media_type == "audio/mpeg":
        return head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and head[1] >= 0xE0)
    if media_type == "audio/wav":
        return head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    if media_type == "audio/ogg":
        return head.startswith(b"OggS")
    if media_type == "audio/mp4":
        return head[4:8] == b"ftyp"
    if media_type in ("video/mp4", "video/quicktime"):
        return head[4:8] in (b"ftyp", b"moov", b"wide", b"mdat")
    if media_type == "video/webm":
        return head.startswith(b"\x1a\x45\xdf\xa3")
    if media_type == "application/zip" or media_type.startswith(OFFICE):
        return head.startswith(b"PK\x03\x04")
    if media_type.startswith("text/"):
        if b"\x00" in head:
            return False
        try:
            head.decode("utf-8")
        except UnicodeDecodeError as exc:
            return exc.start >= len(head) - 3  # a character cut off at the end is fine
        return True
    return False


@dataclass(frozen=True)
class Started:
    upload: Upload
    part_size: int
    urls: list[str]


def start(
    db: TenantSession, actor: Principal, *, kind: str, filename: str, size: int, sha256: str
) -> Started:
    rule = KINDS.get(kind)
    if rule is None:
        raise Invalid("Unknown kind of file", code="invalid_kind")
    actor.require(*rule.caps)
    limits.hit(rule.limit, str(actor.user_id))
    name = PurePosixPath(filename.replace("\\", "/")).name[:255]
    media_type = rule.types.get(PurePosixPath(name).suffix.lower())
    if media_type is None:
        raise Invalid(f"Use one of: {', '.join(sorted(rule.types))}", code="invalid_type")
    if not 0 < size <= rule.max_bytes:
        raise Invalid(f"The limit is {rule.max_bytes // MB} MB", code="too_large")
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise Invalid("Send the SHA-256 of the file", code="invalid_hash")

    upload_id, storage = uuid.uuid4(), private_storage()
    key = f"{db.tenant_id}/quarantine/{upload_id}"
    multipart = storage.start_multipart(key)
    row = Upload(
        id=upload_id,
        tenant_id=db.tenant_id,
        created_by=actor.user_id if actor.is_home else None,
        created_by_ref=actor.actor_ref,
        kind=kind,
        filename=name,
        size=size,
        sha256=sha256,
        status="pending",
        multipart_id=multipart,
        quarantine_key=key,
        media_type=media_type,
        created_at=utcnow(),
    )
    db.add(row)
    count = math.ceil(size / PART)
    return Started(
        row, PART, [storage.presign_part(key, multipart, n) for n in range(1, count + 1)]
    )


def get(db: TenantSession, actor: Principal, upload_id: uuid.UUID, *, lock: bool = False) -> Upload:
    row = ops.upload(db, upload_id, lock=lock)
    if row is None or row.created_by_ref != actor.actor_ref:
        raise NotFound("Upload not found")
    return row


def finish(db: TenantSession, actor: Principal, upload_id: uuid.UUID, etags: list[str]) -> Upload:
    row = get(db, actor, upload_id, lock=True)
    if row.status != "pending":
        raise Conflict("This upload is already finished", code="upload_finished")
    if len(etags) != math.ceil(row.size / PART):
        raise Invalid("Some parts are missing", code="parts_missing")
    try:
        private_storage().finish_multipart(row.quarantine_key, row.multipart_id, etags)
    except StorageError as exc:
        raise Conflict(
            "The file did not arrive completely. Try again.", code="upload_failed"
        ) from exc
    row.status = "checking"
    enqueue(db, "upload.check", upload_id=str(row.id))
    return row


def check(db: TenantSession, upload_id: uuid.UUID) -> None:
    """Worker: trust nothing the browser said until the bytes agree with it. Safe to run twice."""
    row = ops.upload(db, upload_id, lock=True)
    if row is None or row.status != "checking":
        return
    storage = private_storage()
    suffix = PurePosixPath(row.filename).suffix.lower()
    target = f"{row.tenant_id}/{row.kind}/{row.sha256}{suffix}"
    actual = storage.size(row.quarantine_key)
    if actual is None:
        # A crash after the move but before the commit leaves the accepted object in place.
        if storage.size(target) != row.size:
            _reject(db, row, "file_missing")
            return
    else:
        if problem := _inspect(row, actual):
            _reject(db, row, problem)
            storage.delete(row.quarantine_key)
            return
        storage.move(row.quarantine_key, target, row.media_type or "application/octet-stream")
    row.status, row.object_key = "ready", target
    audit.record(
        db,
        "upload.accepted",
        entity_type="upload",
        entity_id=str(row.id),
        actor_ref=row.created_by_ref,
        kind=row.kind,
        sha256=row.sha256,
        size=row.size,
    )


def _inspect(row: Upload, actual: int) -> str | None:
    if actual != row.size:
        return "size_mismatch"
    digest, head = hashlib.sha256(), b""
    for chunk in private_storage().read(row.quarantine_key):
        if len(head) < 4096:
            head += chunk[: 4096 - len(head)]
        digest.update(chunk)
    if digest.hexdigest() != row.sha256:
        return "hash_mismatch"
    if not content_matches(row.media_type or "", head):
        return "type_mismatch"
    return None


def _reject(db: TenantSession, row: Upload, reason: str) -> None:
    row.status, row.reason = "rejected", reason
    audit.record(
        db,
        "upload.rejected",
        entity_type="upload",
        entity_id=str(row.id),
        actor_ref=row.created_by_ref,
        kind=row.kind,
        reason=reason,
    )


def expire_abandoned(db: TenantSession) -> int:
    rows = ops.abandoned_uploads(db, utcnow() - timedelta(hours=24))
    for row in rows:
        private_storage().abort_multipart(row.quarantine_key, row.multipart_id)
        row.status = "expired"
    return len(rows)
