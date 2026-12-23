"""Submitting, deciding, publishing and stopping a guide version (docs/PRD.md §5)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.core import audit
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Approval, Guide, GuideVersion, Translation
from app.repositories import knowledge as repo
from app.services.knowledge import guides, media, people, search, wording
from app.services.knowledge.guides import get_version
from app.services.studio import gate

ROLE_CAP = {
    "sme": Cap.VERSION_REVIEW,
    "bilingual": Cap.LANGUAGE_APPROVE,
    "hazard": Cap.HAZARD_CHECK,
}


def _current(db: TenantSession, guide_id: uuid.UUID) -> GuideVersion | None:
    """The version people read now, or would read if it were not paused."""
    found = [v for v in repo.versions(db, [guide_id]) if v.state in ("published", "suspended")]
    return found[0] if found else None


def why_not_minor(db: TenantSession, version: GuideVersion) -> list[str]:
    before = _current(db, version.guide_id)
    if before is None:
        return ["first_version"]
    old, new = guides.details(before), guides.details(version)
    return wording.why_not_minor(
        guides.lines(repo.blocks(db, before.id)),
        guides.lines(repo.blocks(db, version.id)),
        fields_before=old,
        fields_after=new,
        names=[*before.equipment_models, *before.asset_ids],
        language=version.language,
    )


def needs_hazard_check(db: TenantSession, version: GuideVersion, hazard_hash: str) -> bool:
    if version.risk == "HIGH":
        return True
    if version.risk == "LOW":
        return False
    last = repo.last_checked_hazards(db, version.guide_id, version.language)
    return last != hazard_hash


def _event(db: TenantSession, action: str, version: GuideVersion, ref: str, **details: Any) -> None:
    audit.record(
        db,
        action,
        entity_type="guide_version",
        entity_id=str(version.id),
        actor_ref=ref,
        number=version.number,
        **details,
    )


def submit(
    db: TenantSession, actor: Principal, version_id: uuid.UUID, *, row_version: int, minor: bool
) -> GuideVersion:
    version = get_version(db, version_id, lock=True)
    if version.state != "draft":
        raise Conflict("This version is not a draft", code="not_a_draft")
    if version.row_version != row_version:
        raise Conflict("Someone else saved this draft first", code="stale")
    rows = repo.blocks(db, version.id)
    if guides.problems(version, rows):
        raise Invalid("Some blocks are not ready to submit", code="draft_incomplete")
    if minor and (why := why_not_minor(db, version)):
        raise Invalid(f"This is not a minor change: {', '.join(why)}", code="not_minor")
    version.minor = minor
    version.round += 1
    version.content_hash, version.hazard_hash = guides.hashes(version, rows)
    version.hazard_check_required = needs_hazard_check(db, version, version.hazard_hash)
    db.flush()  # the frozen fields first: from here on the database refuses to change them
    version.state = "in_review"
    db.flush()
    _event(
        db,
        "guide.submitted",
        version,
        actor.actor_ref,
        round=version.round,
        risk=version.risk,
        hazard_check=version.hazard_check_required,
        minor=minor,
        content_hash=version.content_hash,
    )
    return version


def _back_to_draft(db: TenantSession, version: GuideVersion) -> None:
    from app.services.knowledge import translations

    version.state = "draft"
    db.flush()
    translations.source_reopened(db, version)


def recall(db: TenantSession, actor: Principal, version_id: uuid.UUID) -> GuideVersion:
    """An author takes a submitted version back to keep working on it."""
    version = get_version(db, version_id, lock=True)
    if version.state != "in_review":
        raise Conflict("This version is not in review", code="not_in_review")
    if actor.actor_ref not in version.editor_refs:
        raise Forbidden("Only an author can take it back. Return it instead.", code="not_an_author")
    _back_to_draft(db, version)
    _event(db, "guide.recalled", version, actor.actor_ref, round=version.round)
    return version


# ---------------------------------------------------------------------------- decisions


def given(
    rows: Sequence[Approval], round_: int, translation_id: uuid.UUID | None
) -> dict[str, Approval]:
    return {
        a.kind: a
        for a in rows
        if a.round == round_ and a.translation_id == translation_id and a.decision == "approved"
    }


def outstanding(version: GuideVersion, rows: Sequence[Approval]) -> str | None:
    """The role whose decision is next. The hazard reviewer comes after the SME."""
    have = given(rows, version.round, None)
    if "sme" not in have:
        return "sme"
    if (version.risk == "HIGH" or version.hazard_check_required) and "hazard" not in have:
        return "hazard"
    return None


def check_reviewer(
    actor: Principal, kind: str, own: Sequence[str], others: dict[str, Approval]
) -> None:
    actor.require(ROLE_CAP[kind])
    if actor.actor_ref in own:
        raise Forbidden("You worked on this text, so someone else must review it", code="own_work")
    if any(a.actor_ref == actor.actor_ref for k, a in others.items() if k != kind):
        raise Forbidden("You already reviewed this in another role", code="second_role")


def decide(
    db: TenantSession,
    actor: Principal,
    version_id: uuid.UUID,
    *,
    content_hash: str,
    approve: bool,
    note: str,
    confirm_minor: bool = False,
) -> GuideVersion:
    version = get_version(db, version_id, lock=True)
    if version.state != "in_review":
        raise Conflict("This version is not in review", code="not_in_review")
    if version.content_hash != content_hash:
        raise Conflict("The text changed after you opened it", code="stale")
    rows = repo.approvals(db, version.id)
    kind = outstanding(version, rows)
    if kind is None:
        # Everything is approved. Before publishing, an expert may still send it back.
        if approve:
            raise Conflict("This version already has every approval", code="already_approved")
        kind = "sme" if Cap.VERSION_REVIEW in actor.caps else "hazard"
        actor.require(ROLE_CAP[kind])
        if actor.actor_ref in version.editor_refs:
            raise Forbidden("You worked on this text", code="own_work")
        _returned(db, actor, version, kind, note, record_row=False)
        return version
    check_reviewer(actor, kind, version.editor_refs, given(rows, version.round, None))
    if kind == "hazard":
        people.require_language(db, actor, version.language)
    if not approve:
        _returned(db, actor, version, kind, note, record_row=True)
        return version
    if kind == "sme" and version.minor and not confirm_minor:
        raise Invalid("Confirm that the change is minor, or return it", code="minor_not_confirmed")
    _record(db, actor, version, None, kind, True, note)
    _event(
        db,
        "guide.approved",
        version,
        actor.actor_ref,
        round=version.round,
        role=kind,
        minor=version.minor,
        content_hash=content_hash,
    )
    return version


def _record(
    db: TenantSession,
    actor: Principal,
    version: GuideVersion,
    translation: Translation | None,
    kind: str,
    approved: bool,
    note: str,
) -> None:
    text = translation or version
    assert text.content_hash and text.hazard_hash
    db.add(
        Approval(
            id=uuid.uuid4(),
            tenant_id=db.tenant_id,
            version_id=version.id,
            translation_id=translation.id if translation else None,
            round=text.round,
            kind=kind,
            decision="approved" if approved else "returned",
            language=text.language,
            content_hash=text.content_hash,
            hazard_hash=text.hazard_hash,
            actor_ref=actor.actor_ref,
            note=note.strip()[:1000] or None,
            at=utcnow(),
        )
    )
    db.flush()


def _returned(
    db: TenantSession,
    actor: Principal,
    version: GuideVersion,
    kind: str,
    note: str,
    *,
    record_row: bool,
) -> None:
    if not note.strip():
        raise Invalid("Write what needs to change", code="reason_required")
    if record_row:
        _record(db, actor, version, None, kind, False, note)
    else:
        guides._comment(db, actor, version, body=note.strip(), block_key=None)
    _back_to_draft(db, version)
    _event(db, "guide.returned", version, actor.actor_ref, round=version.round, role=kind)


# ---------------------------------------------------------------------------- publishing


def publish(
    db: TenantSession,
    actor: Principal,
    version_id: uuid.UUID,
    *,
    content_hash: str,
    effective_from: datetime | None = None,
) -> GuideVersion:
    actor.require(Cap.VERSION_REVIEW)
    version = get_version(db, version_id)
    guide = guides.get_guide(db, version.guide_id, lock=True)
    version = get_version(db, version_id, lock=True)
    if version.state != "in_review":
        raise Conflict("This version is not in review", code="not_in_review")
    if version.content_hash != content_hash:
        raise Conflict("The text changed after you opened it", code="stale")
    if actor.actor_ref in version.editor_refs:
        raise Forbidden("You worked on this text, so someone else must publish it", code="own_work")
    if outstanding(version, repo.approvals(db, version.id)):
        raise Conflict("Some approvals are still missing", code="approvals_missing")
    gate.check_publish(db, content_hash, guide_id=guide.id)
    now = utcnow()
    start = effective_from if effective_from and effective_from > now else now
    if start > now + timedelta(days=366):
        raise Invalid("Choose a date within a year", code="invalid_date")
    for old in repo.versions(db, [guide.id]):
        if old.id == version.id or old.state not in ("published", "suspended"):
            continue
        assert old.effective_from
        # A version that was waiting for a later date never starts if this one comes first.
        old.effective_to = max(start, old.effective_from)
    version.state = "published"
    version.published_at, version.published_by_ref = now, actor.actor_ref
    version.effective_from = start
    guide.source_changed = guide.source_changed and not _uses_newest(db, version)
    db.flush()
    search.index_version(db, version)
    _event(
        db,
        "guide.published",
        version,
        actor.actor_ref,
        minor=version.minor,
        content_hash=content_hash,
        effective_from=start.isoformat(),
    )
    if start <= now:
        take_over(db, version)
    return version


def _uses_newest(db: TenantSession, version: GuideVersion) -> bool:
    if version.source_id is None:
        return False
    from app.services.knowledge import sources

    return repo.newer_ready_revision(db, sources.get(db, version.source_id)) is None


def take_over(db: TenantSession, version: GuideVersion) -> None:
    """The new version is now the one in use: close the older ones and settle their media."""
    assert version.published_by_ref
    for old in repo.versions(db, [version.guide_id]):
        if old.number >= version.number or old.state not in ("published", "suspended"):
            continue
        old.state = "superseded"
        _event(db, "guide.superseded", old, version.published_by_ref, by=version.number)
    db.flush()
    media.follow(db, version)


def start_due(db: TenantSession) -> int:
    """Hourly: versions whose start date has passed. Answers already follow the dates."""
    done = 0
    for version in repo.effective(db, utcnow()):
        older = [
            v
            for v in repo.versions(db, [version.guide_id])
            if v.number < version.number and v.state in ("published", "suspended")
        ]
        if older:
            guides.get_guide(db, version.guide_id, lock=True)
            take_over(db, version)
            done += 1
    return done


# ---------------------------------------------------------------------------- stopping


def _stoppable(
    db: TenantSession, actor: Principal, version_id: uuid.UUID, reason: str
) -> GuideVersion:
    actor.require(Cap.VERSION_REVIEW)
    if not reason.strip():
        raise Invalid("Write why it is being stopped", code="reason_required")
    version = get_version(db, version_id)
    guides.get_guide(db, version.guide_id, lock=True)
    return get_version(db, version_id, lock=True)


def suspend(
    db: TenantSession, actor: Principal, version_id: uuid.UUID, reason: str
) -> GuideVersion:
    version = _stoppable(db, actor, version_id, reason)
    if version.state != "published":
        raise Conflict("Only a published version can be paused", code="not_published")
    version.state, version.stop_reason, version.stopped_at = "suspended", reason.strip(), utcnow()
    _event(db, "guide.suspended", version, actor.actor_ref)
    db.flush()
    return version


def resume(db: TenantSession, actor: Principal, version_id: uuid.UUID) -> GuideVersion:
    version = get_version(db, version_id, lock=True)
    if version.state != "suspended":
        raise Conflict("This version is not paused", code="not_suspended")
    version.state, version.stop_reason, version.stopped_at = "published", None, None
    _event(db, "guide.resumed", version, actor.actor_ref)
    db.flush()
    return version


def withdraw(
    db: TenantSession, actor: Principal, version_id: uuid.UUID, reason: str
) -> GuideVersion:
    """Stops with this transaction: answers, translations and media all read these rows."""
    from app.services.knowledge import translations

    version = _stoppable(db, actor, version_id, reason)
    if version.state not in ("published", "suspended", "superseded"):
        raise Conflict("Only a published version can be withdrawn", code="not_published")
    version.state, version.stop_reason, version.stopped_at = "withdrawn", reason.strip(), utcnow()
    db.flush()
    languages = translations.guide_withdrawn(db, version, actor.actor_ref)
    assets = media.guide_withdrawn(db, version, actor.actor_ref)
    packages = 0
    for d in repo.dependents(db, version.guide_id):
        if d.version_id == version.id and d.state == "active":
            d.state, packages = "withdrawn_content", packages + 1
    _event(
        db,
        "guide.withdrawn",
        version,
        actor.actor_ref,
        content_hash=version.content_hash,
        translations=languages,
        media=assets,
        packages=packages,
    )
    db.flush()
    return version


# ---------------------------------------------------------------------------- waiting for me


@dataclass
class Task:
    kind: str  # sme, hazard, bilingual, publish
    version: GuideVersion
    guide: Guide
    translation: Translation | None = None


def waiting(db: TenantSession, actor: Principal) -> list[Task]:
    """Reviews this person may do now. Work they may not judge is left out."""
    versions = {v.id: v for v in repo.in_state(db, "in_review", "published")}
    open_translations = repo.translations_in(db, "bilingual_review", "hazard_check")
    guide_of = {g.id: g for g in repo.guides(db, {v.guide_id for v in versions.values()})}
    spoken = people.languages(db, actor)
    out = []
    for v in versions.values():
        if v.state != "in_review" or actor.actor_ref in v.editor_refs:
            continue
        rows = repo.approvals(db, v.id)
        kind = outstanding(v, rows)
        if kind is None:
            if Cap.VERSION_REVIEW in actor.caps:
                out.append(Task("publish", v, guide_of[v.guide_id]))
            continue
        already = {a.actor_ref for k, a in given(rows, v.round, None).items() if k != kind}
        allowed = ROLE_CAP[kind] in actor.caps and actor.actor_ref not in already
        if allowed and (kind != "hazard" or v.language in spoken):
            out.append(Task(kind, v, guide_of[v.guide_id]))
    for t in open_translations:
        source = versions.get(t.version_id)
        if source is None or t.language not in spoken or actor.actor_ref in t.translator_refs:
            continue
        kind = "bilingual" if t.state == "bilingual_review" else "hazard"
        have = given(repo.approvals(db, source.id), t.round, t.id)
        second = any(a.actor_ref == actor.actor_ref for a in have.values())
        own = kind == "hazard" and actor.actor_ref in source.editor_refs
        if ROLE_CAP[kind] in actor.caps and not second and not own:
            out.append(Task(kind, source, guide_of[source.guide_id], t))
    return out
