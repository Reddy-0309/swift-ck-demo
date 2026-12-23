"""Uploaded packages: unpacking in the worker, and opening them on their own origin."""

from __future__ import annotations

import secrets
import tempfile
import uuid
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from app import parsing
from app.adapters.storage import content_storage, private_storage
from app.core import audit
from app.core.config import get_settings
from app.core.db import TenantSession
from app.core.errors import Conflict, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.jobs.queue import enqueue
from app.models import Courseware, LaunchSession
from app.repositories import learn as repo
from app.repositories import ops
from app.schemas import learn as s
from app.schemas.knowledge import fields
from app.services import limits, uploads
from app.services.learn import tracking


def _event(db: TenantSession, action: str, row: Courseware, ref: str | None, **d: Any) -> None:
    audit.record(db, action, entity_type="courseware", entity_id=str(row.id), actor_ref=ref, **d)


def get(db: TenantSession, courseware_id: uuid.UUID, *, lock: bool = False) -> Courseware:
    row = repo.one(db, Courseware, courseware_id, lock=lock)
    if row is None:
        raise NotFound("Package not found")
    return row


def out(row: Courseware) -> s.CoursewareOut:
    return s.CoursewareOut.model_validate({**fields(s.CoursewareOut, row), "items": len(row.items)})


def listing(db: TenantSession) -> list[s.CoursewareOut]:
    return [out(r) for r in repo.every(db, Courseware)]


def add(db: TenantSession, actor: Principal, *, upload_id: uuid.UUID, title: str) -> Courseware:
    upload = uploads.get(db, actor, upload_id)
    if upload.kind != "package" or upload.status != "ready":
        raise Conflict("The upload is not ready", code="upload_not_ready")
    row = Courseware(
        id=uuid.uuid4(), tenant_id=db.tenant_id, upload_id=upload.id, title=title,
        label=f"p{secrets.token_hex(16)}", created_by_ref=actor.actor_ref,
    )  # fmt: skip
    db.add(row)
    db.flush()
    _event(db, "courseware.added", row, actor.actor_ref, sha256=upload.sha256)
    enqueue(db, "courseware.unpack", courseware_id=str(row.id))
    return row


@dataclass(frozen=True)
class Job:
    tenant_id: str
    courseware_id: uuid.UUID
    object_key: str


def job(db: TenantSession, courseware_id: uuid.UUID) -> Job | None:
    row = get(db, courseware_id)
    upload = ops.upload(db, row.upload_id)
    if row.status != "processing" or upload is None or upload.object_key is None:
        return None
    return Job(db.tenant_id, row.id, upload.object_key)


def unpack(work: Job) -> dict[str, Any]:
    """Outside any transaction. Raises ``ParseError`` for a file that can never work."""
    with tempfile.TemporaryDirectory(prefix="swift-package-") as folder:
        source = Path(folder) / "package.zip"
        private_storage().save(work.object_key, source)
        with parsing.run("package", source) as done:
            prefix = f"{work.tenant_id}/packages/{work.courseware_id}"
            content_storage().put_files(
                (f"{prefix}/{f['path']}", done.path(f["name"]), f["type"])
                for f in done.reply["files"]
            )
            return done.reply


def finish(
    db: TenantSession, courseware_id: uuid.UUID, found: dict[str, Any] | None, error: str = ""
) -> None:
    row = get(db, courseware_id, lock=True)
    if row.status != "processing":
        return
    if found is None:
        row.status, row.reason = "failed", error
        _event(db, "courseware.failed", row, None, reason=error)
        return
    repo.replace_files(db, row.id, found["files"])
    row.status, row.standard = "ready", found["standard"]
    row.items, row.warnings = found["items"], found["warnings"]
    row.files, row.size = len(found["files"]), sum(f["size"] for f in found["files"])
    _event(
        db, "courseware.ready", row, None, standard=row.standard, files=row.files,
        warnings=row.warnings,
    )  # fmt: skip


# ---------------------------------------------------------------------------- opening


def _address(row: Courseware, code: str) -> str:
    settings = get_settings()
    scheme = urlsplit(settings.app_origin).scheme
    return f"{scheme}://{row.label}.{settings.content_domain}/launch?code={code}"


def launch(
    db: TenantSession,
    who: Principal,
    courseware_id: uuid.UUID,
    *,
    attempt_id: uuid.UUID | None,
    language: str,
    expected_seconds: int = 0,
) -> s.LaunchOut:
    """Without an attempt it is a preview, and nothing it reports is kept."""
    limits.hit(limits.LAUNCHES, str(who.user_id))
    row = get(db, courseware_id)
    if row.status != "ready":
        raise Conflict("The package is not ready", code="package_not_ready")
    now = utcnow()
    if attempt_id:
        repo.end_launches(db, now, attempt_id=attempt_id)
    id_ = uuid.uuid4()
    code, digest = tracking.make_secret(db.tenant_id, id_)
    db.add(
        LaunchSession(
            id=id_, tenant_id=db.tenant_id, courseware_id=row.id, attempt_id=attempt_id,
            viewer_ref=who.actor_ref, viewer_name=who.display_name[:120], language=language,
            expected_seconds=expected_seconds, code_hash=digest,
            code_expires_at=now + timedelta(seconds=tracking.CODE_SECONDS),
            created_at=now, expires_at=tracking.lifetime(now),
        )
    )  # fmt: skip
    db.flush()
    return s.LaunchOut(id=id_, url=_address(row, code))


def preview(db: TenantSession, who: Principal, courseware_id: uuid.UUID) -> s.LaunchOut:
    return launch(db, who, courseware_id, attempt_id=None, language="en")


def keep(db: TenantSession, who: Principal, launch_id: uuid.UUID) -> LaunchSession:
    """The signed-in app asks every half minute. Without it the package closes by itself."""
    row = repo.one(db, LaunchSession, launch_id, lock=True)
    if row is None or row.viewer_ref != who.actor_ref:
        raise NotFound("Package not found")
    now = utcnow()
    if row.ended_at or row.expires_at <= now:
        raise Conflict("This package was opened again somewhere else", code="opened_elsewhere")
    row.expires_at = tracking.lifetime(now)
    return row


def close(db: TenantSession, who: Principal, launch_id: uuid.UUID) -> LaunchSession:
    row = repo.one(db, LaunchSession, launch_id)
    if row is None or row.viewer_ref != who.actor_ref:
        raise NotFound("Package not found")
    # Not at once: the package may still be sending its last report.
    if row.ended_at is None:
        row.expires_at = min(row.expires_at, utcnow() + timedelta(seconds=30))
    return row


def forget_old(db: TenantSession) -> None:
    """Sweep: a finished launch holds nothing worth keeping, and it names a person."""
    repo.forget_sessions(db, utcnow() - timedelta(days=1))
