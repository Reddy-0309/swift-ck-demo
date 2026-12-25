"""Per-tenant hash chain (docs/ARCHITECTURE.md §12).

``record`` queues an entry; it is written just before commit. Details accept only fields
declared for the action, which keeps personal data out of a record that can never be edited.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core import telemetry
from app.core.db import TenantSession, tenant_scope
from app.core.security import sha256_hex, utcnow
from app.models.ops import AuditEntry, AuditHead

GENESIS = "0" * 64

ACTIONS: dict[str, frozenset[str]] = {
    "auth.signed_in": frozenset({"mfa"}),
    "auth.sign_in_failed": frozenset({"reason"}),
    "auth.signed_out": frozenset(),
    "auth.refresh_reused": frozenset(),
    "auth.reauthenticated": frozenset(),
    "auth.session_revoked": frozenset({"by_self"}),
    "auth.mfa_enrolled": frozenset(),
    "auth.mfa_removed": frozenset({"by_self"}),
    "auth.recovery_code_used": frozenset({"remaining"}),
    "auth.identity_linked": frozenset({"kind"}),
    "auth.identity_unlinked": frozenset({"kind"}),
    "sso.changed": frozenset({"enabled", "issuer", "create_accounts"}),
    "branding.changed": frozenset({"fields"}),
    "lti.platform_changed": frozenset({"enabled", "staff_role", "issuer"}),
    "lti.people_read": frozenset({"course_id", "found", "added"}),
    "webhook.changed": frozenset({"events", "enabled"}),
    "webhook.key_rotated": frozenset(),
    "webhook.deleted": frozenset(),
    "scim.token_made": frozenset(),
    "scim.token_ended": frozenset(),
    "privacy.requested": frozenset({"kind"}),
    "privacy.request_withdrawn": frozenset({"kind"}),
    "privacy.decided": frozenset({"kind", "state"}),
    "privacy.copy_made": frozenset(),
    "privacy.copy_downloaded": frozenset(),
    "privacy.erased": frozenset({"cause"}),
    "audit.restored": frozenset({"kept_to", "lost_to"}),
    "privacy.hold_placed": frozenset(),
    "privacy.hold_lifted": frozenset(),
    "consent.notice_published": frozenset({"version"}),
    "consent.given": frozenset({"purpose", "version", "method"}),
    "consent.withdrawn": frozenset({"purpose"}),
    "retention.changed": frozenset({"before", "after"}),
    "retention.planned": frozenset({"years", "count"}),
    "retention.approved": frozenset({"years"}),
    "retention.purged": frozenset({"years", "count"}),
    "auth.password_set": frozenset({"purpose"}),
    "auth.code_issued": frozenset({"purpose", "delivery"}),
    "user.created": frozenset({"roles", "is_minor", "source"}),
    "user.age_changed": frozenset({"is_minor"}),
    "user.updated": frozenset({"fields"}),
    "user.roles_changed": frozenset({"before", "after"}),
    "user.status_changed": frozenset({"before", "after"}),
    "org.created": frozenset({"kind", "region"}),
    "org.updated": frozenset({"fields"}),
    "staff.assigned": frozenset({"client"}),
    "staff.unassigned": frozenset({"client"}),
    "staff.entered": frozenset(),
    "upload.accepted": frozenset({"kind", "sha256", "size"}),
    "upload.rejected": frozenset({"kind", "reason"}),
    "source.added": frozenset({"document_key", "revision", "sha256", "language"}),
    "source.read": frozenset({"pages", "scanned_pages", "findings", "flagged_guides"}),
    "source.failed": frozenset({"reason"}),
    "extraction.done": frozenset({"engine", "guides", "blocks", "warnings", "fell_back"}),
    "extraction.failed": frozenset({"reason"}),
    "guide.created": frozenset({"key", "source_id"}),
    "guide.version_created": frozenset({"number", "based_on", "source_id", "extracted"}),
    "guide.edited": frozenset({"number", "blocks"}),
    "guide.draft_discarded": frozenset({"number"}),
    "guide.risk_changed": frozenset({"number", "before", "after", "by_rule", "comment_id"}),
    "guide.submitted": frozenset(
        {"number", "round", "risk", "hazard_check", "minor", "content_hash"}
    ),
    "guide.recalled": frozenset({"number", "round"}),
    "guide.approved": frozenset({"number", "round", "role", "minor", "content_hash"}),
    "guide.returned": frozenset({"number", "round", "role"}),
    "guide.published": frozenset({"number", "minor", "content_hash", "effective_from"}),
    "guide.superseded": frozenset({"number", "by"}),
    "guide.suspended": frozenset({"number"}),
    "guide.resumed": frozenset({"number"}),
    "guide.readers_listed": frozenset({"readers", "phones"}),
    "guide.withdrawn": frozenset({"number", "content_hash", "translations", "media", "packages"}),
    "guide.source_confirmed": frozenset({"source_id"}),
    "translation.started": frozenset({"number", "language", "revision", "origin"}),
    "translation.edited": frozenset({"number", "language", "revision"}),
    "translation.submitted": frozenset(
        {"number", "language", "revision", "round", "hazard_check", "content_hash"}
    ),
    "translation.recalled": frozenset({"number", "language", "revision", "round"}),
    "translation.approved": frozenset(
        {"number", "language", "revision", "round", "role", "content_hash"}
    ),
    "translation.returned": frozenset({"number", "language", "revision", "round", "role"}),
    "translation.withdrawn": frozenset({"number", "language", "revision", "cause"}),
    "media.created": frozenset({"kind", "language", "number", "rights_id"}),
    "media.built": frozenset({"sha256", "slides"}),
    "media.build_failed": frozenset({"reason"}),
    "media.listened": frozenset({"language"}),
    "media.approved": frozenset({"kind", "language", "sha256"}),
    "media.kept": frozenset({"kind", "language", "number"}),
    "media.minor_revision": frozenset({"number"}),
    "media.stale": frozenset({"cause"}),
    "media.withdrawn": frozenset({"kind", "language"}),
    "rights.recorded": frozenset({"expires"}),
    "rights.changed": frozenset({"expires"}),
    "template.added": frozenset({"sha256"}),
    "host.created": frozenset({"work_roles"}),
    "host.changed": frozenset({"fields", "status"}),
    "host.key_rotated": frozenset(),
    "host.claim_refused": frozenset({"reason"}),
    "host.package_reported": frozenset({"package_id", "host_version", "status"}),
    "package.created": frozenset({"guides", "languages", "key_id", "sha256", "expires_at"}),
    "package.downloaded": frozenset(),
    "course.created": frozenset({"code", "track"}),
    "course.changed": frozenset({"fields"}),
    "course.archived": frozenset(),
    "course.published": frozenset({"number", "steps", "guides"}),
    "course.draft_discarded": frozenset({"number"}),
    "bank.changed": frozenset({"questions"}),
    "courseware.added": frozenset({"sha256"}),
    "courseware.ready": frozenset({"standard", "files", "warnings"}),
    "courseware.failed": frozenset({"reason"}),
    "video.added": frozenset({"sha256", "watermark"}),
    "video.ready": frozenset({"seconds", "renditions"}),
    "video.failed": frozenset({"reason"}),
    "video.captioned": frozenset({"language", "cues"}),
    "group.changed": frozenset({"members", "teachers"}),
    "group.deleted": frozenset(),
    "path.changed": frozenset({"courses"}),
    "path.joined": frozenset({"source"}),
    "rule.changed": frozenset({"active", "target"}),
    "rule.deleted": frozenset(),
    "enrolment.added": frozenset({"course_id", "source", "due"}),
    "enrolment.changed": frozenset({"course_id", "due"}),
    "enrolment.removed": frozenset({"course_id"}),
    "enrolment.started": frozenset({"course_id", "number"}),
    "enrolment.moved": frozenset({"course_id", "number"}),
    "enrolment.completed": frozenset({"course_id", "number"}),
    "enrolment.imported": frozenset({"rows", "added"}),
    "submission.graded": frozenset({"result"}),
    "flag.reviewed": frozenset({"code"}),
    "session.created": frozenset({"course_id", "capacity"}),
    "session.changed": frozenset({"fields"}),
    "session.cancelled": frozenset({"people"}),
    "session.booked": frozenset({"state", "by_self"}),
    "session.left": frozenset({"by_self"}),
    "engagement.changed": frozenset({"on"}),
    "card.moved": frozenset({"state"}),
    "question.moderated": frozenset({"state"}),
    "certificate.issued": frozenset({"course_id", "number", "expires"}),
    "certificate.revoked": frozenset({"number", "reason"}),
    "skill.changed": frozenset({"roles"}),
    "skill.deleted": frozenset(),
    "course.outcomes_changed": frozenset({"certificate", "months", "skills"}),
    "attendance.recorded": frozenset({"session_id", "attended", "how"}),
    "attendance.corrected": frozenset({"session_id", "before", "after"}),
    "project.created": frozenset({"number", "format", "tool", "deliverables"}),
    "project.changed": frozenset({"fields"}),
    "project.order_linked": frozenset({"order"}),
    "project.start_waived": frozenset({"missing"}),
    "project.stages_changed": frozenset({"stages", "gates"}),
    "deliverable.linked": frozenset({"course_id", "guide_id"}),
    "deliverable.moved": frozenset({"project", "position", "back"}),
    "task.approved": frozenset({"project"}),
    "enquiry.registered": frozenset({"number", "source"}),
    "enquiry.changed": frozenset({"fields"}),
    "enquiry.proposed": frozenset({"client"}),
    "enquiry.returned": frozenset(),
    "enquiry.approved": frozenset({"client"}),
    "enquiry.lost": frozenset({"reason"}),
    "nda_template.written": frozenset({"number", "sha256"}),
    "nda_template.approved": frozenset({"number", "sha256"}),
    "nda.sent": frozenset({"number", "sha256", "template"}),
    "nda.signed": frozenset({"number", "sha256", "side"}),
    "nda.completed": frozenset({"number", "sha256"}),
    "nda.cancelled": frozenset({"number", "sha256"}),
    "quotation.written": frozenset({"total"}),
    "quotation.dropped": frozenset(),
    "quotation.sent": frozenset({"number", "total", "sha256"}),
    "quotation.withdrawn": frozenset({"number"}),
    "quotation.accepted": frozenset({"number", "total", "sha256"}),
    "quotation.declined": frozenset({"number", "total", "sha256"}),
    "order.placed": frozenset({"amount", "quotation"}),
    "order.verified": frozenset({"amount", "quotation"}),
    "order.returned": frozenset({"amount", "quotation"}),
    "billing.settings_written": frozenset({"number"}),
    "billing.settings_approved": frozenset({"number"}),
    "billing.profile_changed": frozenset({"state", "registered"}),
    "invoice.issued": frozenset({"code", "total"}),
    "invoice.credited": frozenset({"code", "credit", "total"}),
    "invoice.paid": frozenset({"code", "amount", "tds"}),
    "invoice.payment_struck": frozenset({"code", "amount", "tds"}),
    "invoice.exported": frozenset({"month", "rows"}),
    "care.delivered": frozenset({"day", "until"}),
    "care.corrected": frozenset({"day", "until"}),
    "care.year_ordered": frozenset({"year", "amount"}),
    "ticket.raised": frozenset({"number", "kind"}),
    "ticket.replied": frozenset({"number", "state"}),
    "ticket.checked": frozenset({"number", "kind", "cover", "minutes"}),
    "ticket.solved": frozenset({"number"}),
    "ticket.moved": frozenset({"number", "change"}),
    "tests.finished": frozenset({"build", "passed", "failed", "blocked"}),
    "defect.reported": frozenset({"number", "severity"}),
    "defect.fixed": frozenset({"number"}),
    "defect.closed": frozenset({"number", "how"}),
    "defect.reopened": frozenset({"number"}),
    "defect.severity": frozenset({"number", "severity"}),
    "message.to_client": frozenset({"project"}),
    "message.from_client": frozenset({"project"}),
    "meeting.shared": frozenset({"project"}),
    "hours.closed": frozenset({"project", "day"}),
    "hours.exported": frozenset({"project", "month", "rows"}),
    "lesson.shared": frozenset({"project"}),
    "lesson.collected": frozenset(),
    "lesson.withdrawn": frozenset(),
    "build.added": frozenset({"kind", "number", "sha256"}),
    "build.failed": frozenset({"reason"}),
    "build.shared": frozenset({"number", "sha256"}),
    "build.signed": frozenset({"kind", "decision", "sha256"}),
    "release.checked": frozenset({"code", "state"}),
    "change.asked": frozenset({"number"}),
    "change.estimated": frozenset({"billing", "minutes", "days"}),
    "change.decided": frozenset({"accepted", "billing", "minutes", "days"}),
    "glossary.locked": frozenset({"locked", "language"}),
    "strings.created": frozenset({"kind", "strings", "languages"}),
    "strings.refreshed": frozenset({"added", "changed", "removed"}),
    "strings.submitted": frozenset({"language", "strings"}),
    "strings.approved": frozenset({"language", "strings"}),
    "strings.returned": frozenset({"language", "strings"}),
    "strings.imported": frozenset({"language", "format", "strings"}),
    "strings.applied": frozenset({"language", "course_id"}),
    "voice.queued": frozenset({"language", "strings"}),
    "voice.checked": frozenset({"ok", "language"}),
    "asset.added": frozenset({"kind", "rights_id"}),
    "asset.changed": frozenset({"kind", "rights_id", "archived"}),
    "asset.use_declared": frozenset({"kind", "rights_id", "declared"}),
    "conversion.drafted": frozenset({"engine", "items"}),
    "conversion.exported": frozenset({"kind", "drafts"}),
    "change.moved": frozenset({"state"}),
    "survey.changed": frozenset({"questions", "open"}),
    "checklist.changed": frozenset({"items"}),
    "checklist.archived": frozenset(),
    "observation.recorded": frozenset({"checklist_id"}),
    "kpi.changed": frozenset(),
    "kpi.imported": frozenset({"rows"}),
    "report.requested": frozenset({"quarter"}),
    "report.made": frozenset({"quarter"}),
    "report.downloaded": frozenset({"quarter"}),
    "report.exported": frozenset({"quarter"}),
    "report.readers_changed": frozenset({"count"}),
    "grievance.received": frozenset({"topic", "number"}),
    "grievance.acknowledged": frozenset(),
    "grievance.answered": frozenset({"waiting"}),
    "grievance.replied": frozenset(),
    "grievance.missed": frozenset({"clock"}),
    "grievance.resolved": frozenset({"outcome"}),
    "grievance.officer_changed": frozenset(),
    "usage.warned": frozenset({"meter", "level"}),
    "usage.limit_changed": frozenset({"meter", "included"}),
    "usage.exported": frozenset({"month", "kind", "clients"}),
    "learner.nudged": frozenset({"course_id"}),
    "scenario.created": frozenset({"version"}),
    "scenario.submitted": frozenset({"version"}),
    "scenario.recalled": frozenset({"version"}),
    "scenario.returned": frozenset({"version"}),
    "scenario.published": frozenset({"version", "content_hash"}),
    "scenario.withdrawn": frozenset({"version"}),
}


@dataclass(frozen=True)
class Queued:
    tenant_id: str
    actor_ref: str | None
    action: str
    entity_type: str
    entity_id: str
    details: dict[str, Any]


def _check(action: str, details: dict[str, Any]) -> None:
    allowed = ACTIONS.get(action)
    if allowed is None:
        raise ValueError(f"Undeclared audit action '{action}'")
    if extra := set(details) - allowed:
        raise ValueError(f"Undeclared audit fields for {action}: {sorted(extra)}")
    for key, value in details.items():
        items = value if isinstance(value, list) else [value]
        for item in items:
            if not isinstance(item, str | int | bool | None) or len(str(item)) > 128:
                raise ValueError(f"Audit field '{key}' must be a short scalar or list of them")


def record(
    db: TenantSession,
    action: str,
    *,
    entity_type: str,
    entity_id: str,
    actor_ref: str | None,
    tenant_id: str | None = None,
    **details: Any,
) -> None:
    _check(action, details)
    telemetry.audited(action, details)
    db.info.setdefault("audit_queue", []).append(
        Queued(tenant_id or db.tenant_id, actor_ref, action, entity_type, entity_id, details)
    )
    # Make sure a transaction exists, so before_commit has something to commit.
    db.connection()


def entry_hash(
    prev_hash: str,
    *,
    seq: int,
    tenant_id: str,
    at: datetime,
    actor_ref: str | None,
    action: str,
    entity_type: str,
    entity_id: str,
    details: dict[str, Any],
) -> str:
    body = json.dumps(
        {
            "seq": seq,
            "tenant_id": tenant_id,
            "at": at.isoformat(timespec="microseconds"),
            "actor_ref": actor_ref,
            "action": action,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "details": details,
        },
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return sha256_hex(prev_hash + body)


def write_queued(db: TenantSession) -> None:
    db.flush()
    queue: list[Queued] = db.info.pop("audit_queue", [])
    by_tenant: dict[str, list[Queued]] = defaultdict(list)
    for item in queue:
        by_tenant[item.tenant_id].append(item)
    for tenant_id in sorted(by_tenant):  # fixed order, so two transactions cannot deadlock
        with tenant_scope(db, tenant_id):
            _append(db, tenant_id, by_tenant[tenant_id])


def _append(db: TenantSession, tenant_id: str, items: Iterable[Queued]) -> None:
    db.execute(
        insert(AuditHead)
        .values(tenant_id=tenant_id, seq=0, entry_hash=GENESIS)
        .on_conflict_do_nothing()
    )
    head = db.scalars(
        select(AuditHead)
        .where(AuditHead.tenant_id == tenant_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    for q in items:
        at, seq = utcnow(), head.seq + 1
        digest = entry_hash(
            head.entry_hash,
            seq=seq,
            tenant_id=tenant_id,
            at=at,
            actor_ref=q.actor_ref,
            action=q.action,
            entity_type=q.entity_type,
            entity_id=q.entity_id,
            details=q.details,
        )
        db.add(
            AuditEntry(
                tenant_id=tenant_id,
                seq=seq,
                at=at,
                actor_ref=q.actor_ref,
                action=q.action,
                entity_type=q.entity_type,
                entity_id=q.entity_id,
                details=q.details,
                prev_hash=head.entry_hash,
                entry_hash=digest,
            )
        )
        head.seq, head.entry_hash = seq, digest


@dataclass(frozen=True)
class ChainResult:
    ok: bool
    entries: int
    head_hash: str
    problem: str | None = None


def verify(db: TenantSession, checkpoint: tuple[int, str] | None = None) -> ChainResult:
    """Recompute the chain. ``checkpoint`` comes from write-once storage, outside the database."""
    prev, expected = GENESIS, 1
    seen_checkpoint = checkpoint is None or checkpoint[0] == 0
    rows = db.scalars(
        select(AuditEntry)
        .where(AuditEntry.tenant_id == db.tenant_id)
        .order_by(AuditEntry.seq)
        .execution_options(yield_per=1000)
    )
    for e in rows:
        if e.seq != expected:
            return ChainResult(False, expected - 1, prev, f"entry {expected} is missing")
        digest = entry_hash(
            prev,
            seq=e.seq,
            tenant_id=e.tenant_id,
            at=e.at,
            actor_ref=e.actor_ref,
            action=e.action,
            entity_type=e.entity_type,
            entity_id=e.entity_id,
            details=e.details,
        )
        if e.prev_hash != prev or e.entry_hash != digest:
            return ChainResult(False, expected - 1, prev, f"entry {e.seq} was changed")
        if checkpoint and e.seq == checkpoint[0]:
            if digest != checkpoint[1]:
                return ChainResult(False, e.seq, digest, "history differs from the checkpoint")
            seen_checkpoint = True
        prev, expected = digest, expected + 1
    head = db.get(AuditHead, db.tenant_id, populate_existing=True)
    if head and (head.seq != expected - 1 or head.entry_hash != prev):
        return ChainResult(False, expected - 1, prev, "newest entries are missing")
    if not seen_checkpoint:
        return ChainResult(False, expected - 1, prev, "entries before the checkpoint are missing")
    return ChainResult(True, expected - 1, prev)
