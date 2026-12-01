"""Shared helpers: canonical hashing, pseudonymous ids and the audit writer."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import Principal
from app.models import AuditEntry


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_hash(value: Any) -> str:
    """Stable SHA-256 of a JSON-serialisable value (sorted keys, no whitespace)."""
    payload = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return sha256_bytes(payload.encode("utf-8"))


def pseudonym(user_id: str) -> str:
    """Keyed, non-reversible actor identifier used in analytics and attempts."""
    secret = get_settings().jwt_secret.encode("utf-8")
    digest = hmac.new(secret, f"actor:{user_id}".encode(), hashlib.sha256).hexdigest()
    return f"p_{digest[:20]}"


def audit(
    db: Session,
    *,
    actor: Principal | None,
    tenant_id: str,
    action: str,
    entity_type: str,
    entity_id: str,
    **details: Any,
) -> AuditEntry:
    entry = AuditEntry(
        tenant_id=tenant_id,
        actor_id=actor.user_id if actor else None,
        actor_name=actor.display_name if actor else "system",
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details,
    )
    db.add(entry)
    return entry
