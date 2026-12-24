"""Copies of each audit chain head outside the database, in write-once storage.

A database that is restored to an earlier time has lost the entries after it, while their copies
stay here. An operator then records the restore: as a marker here, and as the next audit entry.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy import select

from app.adapters.storage import audit_storage
from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict
from app.core.security import utcnow
from app.models import AuditEntry, AuditHead


@dataclass(frozen=True)
class Point:
    seq: int
    entry_hash: str
    at: str
    restored: bool = False


def _put(db: TenantSession, head: AuditHead, *, restored: bool = False) -> str:
    # The sequence is zero-padded, so listing returns checkpoints in order.
    key = f"{db.tenant_id}/{head.seq:012d}-{head.entry_hash[:16]}{'-restored' * restored}.json"
    storage = audit_storage()
    if storage.size(key) is None:
        body = {
            "tenant_id": db.tenant_id,
            "seq": head.seq,
            "entry_hash": head.entry_hash,
            "at": utcnow().isoformat(),
            **({"restored": True} if restored else {}),
        }
        storage.put(key, json.dumps(body, sort_keys=True).encode(), "application/json")
    return key


def write(db: TenantSession) -> str | None:
    head = db.get(AuditHead, db.tenant_id)
    return _put(db, head) if head and head.seq else None


def _points(tenant_id: str) -> list[Point]:
    storage = audit_storage()
    out = []
    for key in storage.keys(f"{tenant_id}/"):
        data = json.loads(b"".join(storage.read(key)))
        out.append(Point(int(data["seq"]), str(data["entry_hash"]), data["at"], "restored" in data))
    return sorted(out, key=lambda p: (p.seq, p.at))


def _valid(points: list[Point]) -> list[Point]:
    """Without the copies of entries that a recorded restore gave up."""
    restores = [p for p in points if p.restored]
    return [
        p for p in points
        if not any(p.seq > r.seq and p.at < r.at for r in restores)
    ]  # fmt: skip


def verify(db: TenantSession) -> audit.ChainResult:
    """Check the newest checkpoint, that no two disagree, and that each restore is in the trail."""
    points = _valid(_points(db.tenant_id))
    seen: dict[int, str] = {}
    for p in points:
        if seen.setdefault(p.seq, p.entry_hash) != p.entry_hash:
            problem = f"checkpoints disagree at entry {p.seq}"
            return audit.ChainResult(False, p.seq, p.entry_hash, problem)
        if p.restored and _entry(db, p.seq + 1) != "audit.restored":
            problem = f"the restore after entry {p.seq} is not in the audit trail"
            return audit.ChainResult(False, p.seq, p.entry_hash, problem)
    newest = points[-1] if points else None
    return audit.verify(db, (newest.seq, newest.entry_hash) if newest else None)


def _entry(db: TenantSession, seq: int, column: str = "action") -> str | None:
    found: str | None = db.scalar(
        select(getattr(AuditEntry, column)).where(
            AuditEntry.tenant_id == db.tenant_id, AuditEntry.seq == seq
        )
    )
    return found


def restored(db: TenantSession) -> int:
    """After a restore, by an operator. Returns the number of the last entry that was lost, or 0."""
    head = db.get(AuditHead, db.tenant_id, with_for_update=True)
    if head is None or not head.seq:
        return 0
    points = _points(db.tenant_id)
    lost = [
        p.seq for p in _valid(points)
        if _entry(db, p.seq, "entry_hash") != p.entry_hash
    ]  # fmt: skip
    # The marker was written, but the entry was not: the command stopped halfway.
    unfinished = any(p.restored and p.seq == head.seq for p in points)
    if not lost and not unfinished:
        return 0
    if not (chain := audit.verify(db)).ok:
        raise Conflict(f"The restored audit chain is broken: {chain.problem}", code="chain_broken")
    last = max(lost or [p.seq for p in points])
    kept = head.seq
    _put(db, head, restored=True)
    audit.record(
        db, "audit.restored", entity_type="organisation", entity_id=db.tenant_id, actor_ref=None,
        kept_to=kept, lost_to=last,
    )  # fmt: skip
    return last
