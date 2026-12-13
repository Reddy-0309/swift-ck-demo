"""Content-addressed file storage for sources, media and packages.

Two backends behind one interface: files on disk (``fs``, a Docker volume) or rows in
PostgreSQL (``db``), which lets the API run on hosts without a persistent disk.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.core.config import get_settings
from app.core.errors import NotFound, ValidationFailed
from app.services.common import sha256_bytes

_SAFE_EXT = re.compile(r"^\.[a-z0-9]{1,8}$")


def _root() -> Path:
    root = get_settings().storage_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def save_bytes(tenant_id: str, kind: str, data: bytes, extension: str) -> tuple[str, str]:
    """Store ``data`` and return ``(relative_path, sha256)``."""
    ext = extension.lower()
    if not _SAFE_EXT.match(ext):
        raise ValidationFailed(f"Unsupported file extension '{extension}'")
    if not re.fullmatch(r"[a-z0-9_-]{1,64}", tenant_id) or not re.fullmatch(r"[a-z_]+", kind):
        raise ValidationFailed("Invalid storage namespace")
    digest = sha256_bytes(data)
    rel = Path(tenant_id) / kind / f"{digest}{ext}"
    if get_settings().storage_backend == "db":
        _db_put(rel.as_posix(), data)
        return rel.as_posix(), digest
    target = _root() / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(data)
    return rel.as_posix(), digest


def _db_put(path: str, data: bytes) -> None:
    from app.core.db import session_scope
    from app.models import StorageBlob

    with session_scope() as db:
        if db.get(StorageBlob, path) is None:
            db.add(StorageBlob(path=path, data=data, size_bytes=len(data)))


def _db_get(path: str) -> bytes:
    from app.core.db import session_scope
    from app.models import StorageBlob

    with session_scope() as db:
        blob = db.get(StorageBlob, path)
        if blob is None:
            raise NotFound("Stored file not found")
        return bytes(blob.data)


def resolve(relative_path: str) -> Path:
    root = _root()
    target = (root / relative_path).resolve()
    if root not in target.parents or not target.is_file():
        raise NotFound("Stored file not found")
    return target


def read_bytes(relative_path: str) -> bytes:
    if get_settings().storage_backend == "db":
        return _db_get(relative_path)
    return resolve(relative_path).read_bytes()


def size_of(relative_path: str) -> int:
    """Size in bytes of a stored file, without reading it."""
    if get_settings().storage_backend == "db":
        from sqlalchemy import select

        from app.core.db import session_scope
        from app.models import StorageBlob

        with session_scope() as db:
            size = db.scalar(
                select(StorageBlob.size_bytes).where(StorageBlob.path == relative_path)
            )
        if size is None:
            raise NotFound("Stored file not found")
        return int(size)
    return resolve(relative_path).stat().st_size


def read_range(relative_path: str, start: int, length: int) -> bytes:
    """Part of a stored file, for video seeking. Reads only that part from the database or disk."""
    if get_settings().storage_backend == "db":
        from sqlalchemy import func, select

        from app.core.db import session_scope
        from app.models import StorageBlob

        with session_scope() as db:
            part = db.scalar(
                select(func.substr(StorageBlob.data, start + 1, length)).where(
                    StorageBlob.path == relative_path
                )
            )
        if part is None:
            raise NotFound("Stored file not found")
        return bytes(part)
    with resolve(relative_path).open("rb") as fh:
        fh.seek(start)
        return fh.read(length)
