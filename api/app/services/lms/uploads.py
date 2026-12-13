"""Large files sent in pieces, and the video steps that use them."""

from __future__ import annotations

import math
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.models import LmsUpload, LmsUploadChunk, utcnow
from app.services import storage

VIDEO_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
}
STALE_AFTER = timedelta(hours=6)


def start(
    db: Session, *, tenant_id: str, user_id: str, filename: str, size: int, purpose: str
) -> dict:
    s = get_settings()
    if purpose not in {"package", "video"}:
        raise ValidationFailed("An upload is for a package or a video")
    if size <= 0:
        raise ValidationFailed("That file is empty")
    if size > s.max_chunked_upload_bytes:
        mb = s.max_chunked_upload_bytes // (1024 * 1024)
        raise ValidationFailed(f"Files can be up to {mb} MB")
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if purpose == "package" and ext != ".zip":
        raise ValidationFailed("A package is a .zip file")
    if purpose == "video" and ext not in VIDEO_TYPES:
        raise ValidationFailed("Upload an .mp4, .webm or .mov video")
    _sweep(db)
    row = LmsUpload(
        tenant_id=tenant_id,
        user_id=user_id,
        filename=filename[:300],
        purpose=purpose,
        total_bytes=size,
        chunks=math.ceil(size / s.upload_chunk_bytes),
    )
    db.add(row)
    db.flush()
    return {"id": row.id, "chunk_bytes": s.upload_chunk_bytes, "chunks": row.chunks}


def _get(db: Session, tenant_id: str, user_id: str, upload_id: str) -> LmsUpload:
    row = db.get(LmsUpload, upload_id)
    if row is None or row.tenant_id != tenant_id or row.user_id != user_id:
        raise NotFound("Upload not found")
    return row


def put_chunk(
    db: Session, *, tenant_id: str, user_id: str, upload_id: str, index: int, data: bytes
) -> int:
    row = _get(db, tenant_id, user_id, upload_id)
    size = get_settings().upload_chunk_bytes
    if not 0 <= index < row.chunks:
        raise ValidationFailed("That piece is outside the file")
    expected = size if index < row.chunks - 1 else row.total_bytes - size * (row.chunks - 1)
    if len(data) != expected:
        raise ValidationFailed(f"Piece {index + 1} should be {expected} bytes, got {len(data)}")
    db.execute(
        delete(LmsUploadChunk).where(
            LmsUploadChunk.upload_id == row.id, LmsUploadChunk.idx == index
        )
    )
    db.add(LmsUploadChunk(upload_id=row.id, idx=index, data=data))
    db.flush()
    return (
        db.scalar(
            select(func.count())
            .select_from(LmsUploadChunk)
            .where(LmsUploadChunk.upload_id == row.id)
        )
        or 0
    )


def assemble(
    db: Session, *, tenant_id: str, user_id: str, upload_id: str
) -> tuple[LmsUpload, bytes]:
    row = _get(db, tenant_id, user_id, upload_id)
    parts = db.scalars(
        select(LmsUploadChunk.data)
        .where(LmsUploadChunk.upload_id == row.id)
        .order_by(LmsUploadChunk.idx)
    ).all()
    if len(parts) != row.chunks:
        raise Conflict(f"{row.chunks - len(parts)} pieces are still missing")
    data = b"".join(bytes(p) for p in parts)
    if len(data) != row.total_bytes:
        raise ValidationFailed("The pieces do not add up to the file size")
    return row, data


def finish(db: Session, row: LmsUpload) -> None:
    db.execute(delete(LmsUploadChunk).where(LmsUploadChunk.upload_id == row.id))
    db.delete(row)


def _sweep(db: Session) -> None:
    """Forget uploads nobody finished."""
    old = db.scalars(
        select(LmsUpload.id).where(LmsUpload.created_at < utcnow() - STALE_AFTER)
    ).all()
    if old:
        db.execute(delete(LmsUploadChunk).where(LmsUploadChunk.upload_id.in_(old)))
        db.execute(delete(LmsUpload).where(LmsUpload.id.in_(old)))


def store_video(tenant_id: str, filename: str, data: bytes) -> dict:
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in VIDEO_TYPES:
        raise ValidationFailed("Upload an .mp4, .webm or .mov video")
    head = data[:16]
    looks_ok = (
        (ext in {".mp4", ".m4v", ".mov"} and b"ftyp" in head + data[4:12])
        or (ext == ".webm" and data[:4] == b"\x1a\x45\xdf\xa3")
        or ext == ".mov"
    )
    if not looks_ok:
        raise ValidationFailed("That file does not look like a video")
    path, digest = storage.save_bytes(tenant_id, "lmsvideo", data, ext)
    return {
        "blob_path": path,
        "sha256": digest,
        "size_bytes": len(data),
        "mime": VIDEO_TYPES[ext],
        "filename": filename[:200],
    }
