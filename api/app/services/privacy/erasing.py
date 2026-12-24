"""Erasing one person. The row and its ``actor_ref`` stay, so counts and the audit chain hold.

A list of erased people is kept outside the database. After a restore, ``again`` reads it and
erases everyone on it a second time (docs/SECURITY.md §8).
"""

from __future__ import annotations

import uuid

from app.adapters.storage import audit_storage, private_storage
from app.core import audit
from app.core.db import TenantSession
from app.core.security import utcnow
from app.models import User
from app.repositories import identity
from app.repositories import privacy as repo


def _place(tenant_id: str, user_id: uuid.UUID | str = "") -> str:
    # No organisation can be called "_erased", so this never mixes with audit checkpoints.
    return f"_erased/{tenant_id}/{user_id}"


def erase(db: TenantSession, user: User, *, by_ref: str, cause: str) -> None:
    """Worker only. Safe to run twice: files go first, and are missing the second time."""
    audit_storage().put(_place(db.tenant_id, user.id), utcnow().isoformat().encode(), "text/plain")
    storage = private_storage()
    for file in repo.work_files(db, user.id):
        if file.object_key and not repo.shared_object(db, file):
            storage.delete(file.object_key)
        storage.delete(file.quarantine_key)
        file.object_key, file.filename, file.sha256, file.status = None, "", "", "expired"
    for request in repo.requests(db, user.id):
        if request.object_key:
            storage.delete(request.object_key)
            request.object_key = None
    repo.erase_rows(db, user)
    user.login_id = f"erased-{user.id}"
    user.email = user.password_hash = None
    user.display_name = ""
    user.work_role = user.department = user.location = None
    user.hired_on = user.consent_id = None
    user.roles, user.language, user.is_minor = [], "en", False
    user.status, user.updated_at = "erased", utcnow()
    user.closed_at = user.closed_at or utcnow()
    db.flush()
    audit.record(
        db, "privacy.erased", entity_type="user", entity_id=str(user.id), actor_ref=by_ref,
        cause=cause,
    )  # fmt: skip


def again(db: TenantSession) -> int:
    """After a restore. The backup may be older than an erasure."""
    prefix = _place(db.tenant_id)
    count = 0
    for key in audit_storage().keys(prefix):
        user = identity.user(db, uuid.UUID(key.removeprefix(prefix)), lock=True)
        if user is not None and user.status != "erased":
            erase(db, user, by_ref="", cause="restore")
            count += 1
    return count
