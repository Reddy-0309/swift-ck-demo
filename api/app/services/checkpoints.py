"""Copies of each audit chain head outside the database, in write-once storage."""

from __future__ import annotations

import json

from botocore.exceptions import BotoCoreError, ClientError

from app.adapters.storage import StorageError, audit_storage
from app.core import audit
from app.core.db import TenantSession
from app.core.security import utcnow
from app.models import AuditHead


def write(db: TenantSession) -> str | None:
    head = db.get(AuditHead, db.tenant_id)
    if head is None or head.seq == 0:
        return None
    # The sequence is zero-padded, so listing returns checkpoints in order.
    key = f"{db.tenant_id}/{head.seq:012d}-{head.entry_hash[:16]}.json"
    storage = audit_storage()
    if storage.size(key) is None:
        body = {
            "tenant_id": db.tenant_id,
            "seq": head.seq,
            "entry_hash": head.entry_hash,
            "at": utcnow().isoformat(),
        }
        storage.put(key, json.dumps(body, sort_keys=True).encode(), "application/json")
    return key


def all_for(tenant_id: str) -> list[tuple[int, str]]:
    storage = audit_storage()
    out: list[tuple[int, str]] = []
    try:
        pages = storage.client.get_paginator("list_objects_v2").paginate(
            Bucket=storage.bucket, Prefix=f"{tenant_id}/"
        )
        for page in pages:
            for item in page.get("Contents", []):
                data = json.loads(b"".join(storage.read(item["Key"])))
                out.append((int(data["seq"]), str(data["entry_hash"])))
    except (ClientError, BotoCoreError) as exc:
        raise StorageError("could not list checkpoints") from exc
    return sorted(out)


def verify(db: TenantSession) -> audit.ChainResult:
    """Check the newest checkpoint, and that no two checkpoints disagree."""
    points = all_for(db.tenant_id)
    seen: dict[int, str] = {}
    for seq, digest in points:
        if seen.setdefault(seq, digest) != digest:
            return audit.ChainResult(False, seq, digest, f"checkpoints disagree at entry {seq}")
    return audit.verify(db, points[-1] if points else None)
