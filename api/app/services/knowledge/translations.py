"""Block-aligned translations with their own review (docs/PRD.md §5)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.core import audit
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import GuideBlock, GuideVersion, Translation, TranslationBlock
from app.repositories import knowledge as repo
from app.repositories import ops
from app.services.knowledge import guides, media, people, review, search, wording
from app.services.knowledge.wording import Line

OPEN = ("draft", "bilingual_review", "hazard_check")


def get(
    db: TenantSession, translation_id: uuid.UUID, *, lock: bool = False
) -> tuple[Translation, GuideVersion]:
    """The source version is locked first, so it cannot reopen while this text is decided."""
    row = repo.one(db, Translation, translation_id)
    if row is None:
        raise NotFound("Translation not found")
    version = guides.get_version(db, row.version_id, lock=lock)
    if lock:
        row = repo.one(db, Translation, translation_id, lock=True)
        assert row
    return row, version


def lines(blocks: Sequence[GuideBlock], text: dict[uuid.UUID, TranslationBlock]) -> list[Line]:
    return [Line(b.key, b.type, text[b.key].text if b.key in text else "") for b in blocks]


def _event(
    db: TenantSession, action: str, t: Translation, v: GuideVersion, ref: str, **kw: Any
) -> None:
    audit.record(
        db,
        action,
        entity_type="translation",
        entity_id=str(t.id),
        actor_ref=ref,
        number=v.number,
        language=t.language,
        revision=t.revision,
        **kw,
    )


def _earlier(db: TenantSession, version: GuideVersion, language: str) -> Translation | None:
    """The approved text to start from: this version's own, or the last one before it."""
    ids = [v.id for v in repo.versions(db, [version.guide_id]) if v.number <= version.number]
    rows = [t for t in repo.translations(db, ids) if t.language == language]
    order = {version_id: i for i, version_id in enumerate(ids)}
    rows.sort(key=lambda t: (order[t.version_id], -t.revision))
    return next((t for t in rows if t.approved_at), rows[0] if rows else None)


def start(db: TenantSession, actor: Principal, version_id: uuid.UUID, language: str) -> Translation:
    people.check_language(language)
    version = guides.get_version(db, version_id, lock=True)
    if language == version.language:
        raise Invalid("The guide is written in this language", code="invalid_language")
    if version.state not in ("draft", "in_review", "published", "suspended"):
        raise Conflict("This version is closed", code="version_closed")
    mine = [t for t in repo.translations(db, [version.id]) if t.language == language]
    if any(t.state in OPEN for t in mine):
        raise Conflict("This translation is already open", code="draft_exists")
    return create(db, version, language, actor.actor_ref, copy=_earlier(db, version, language))


def create(
    db: TenantSession,
    version: GuideVersion,
    language: str,
    actor_ref: str,
    *,
    copy: Translation | None = None,
    sample: dict[str, Any] | None = None,
) -> Translation:
    """``sample`` marks synthetic demonstration text, which no native reader has checked."""
    origin = "sample" if sample else "copied" if copy else "person"
    row = Translation(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        version_id=version.id,
        language=language,
        revision=ops.next_number(db, f"tr:{version.id}:{language}"),
        state="draft",
        title=copy.title if copy else (sample or {}).get("title", ""),
        escalation_route=(
            copy.escalation_route if copy else (sample or {}).get("escalation_route")
        ),
        origin=origin,
        # A copy keeps the people behind its words, so they cannot approve them later.
        translator_refs=sorted({actor_ref, *(copy.translator_refs if copy else [])}),
        round=0,
        hazard_check_required=True,
    )
    db.add(row)
    db.flush()
    blocks = repo.blocks(db, version.id)
    if copy:
        before = {b.key: b.text for b in repo.blocks(db, copy.version_id)}
        old = repo.translated(db, copy.id)
        # Only text whose source did not change is carried over. The rest starts empty.
        text = {
            b.key: old[b.key].text for b in blocks if b.key in old and before.get(b.key) == b.text
        }
    else:
        given = (sample or {}).get("blocks", [])
        text = {b.key: t for b, t in zip(blocks, given, strict=False)}
    db.add_all(
        TranslationBlock(tenant_id=db.tenant_id, translation_id=row.id, block_key=k, text=t)
        for k, t in text.items()
    )
    db.flush()
    _event(db, "translation.started", row, version, actor_ref, origin=origin)
    return row


def save(
    db: TenantSession,
    actor: Principal,
    translation_id: uuid.UUID,
    *,
    row_version: int,
    title: str,
    escalation_route: str | None,
    text: dict[uuid.UUID, str],
) -> Translation:
    row, version = get(db, translation_id, lock=True)
    if row.state != "draft":
        raise Conflict("Only a draft can be edited", code="not_a_draft")
    if row.row_version != row_version:
        raise Conflict("Someone else saved this translation first", code="stale")
    if set(text) - {b.key for b in repo.blocks(db, version.id)}:
        raise Invalid("The blocks do not match this guide", code="invalid_blocks")
    if actor.actor_ref not in row.translator_refs:
        row.translator_refs = [*row.translator_refs, actor.actor_ref]
    row.title, row.escalation_route = title, escalation_route
    row.updated_at = utcnow()
    existing = repo.translated(db, row.id)
    for key, value in text.items():
        if key in existing:
            existing[key].text = value
        else:
            db.add(
                TranslationBlock(
                    tenant_id=db.tenant_id, translation_id=row.id, block_key=key, text=value
                )
            )
    db.flush()
    _event(db, "translation.edited", row, version, actor.actor_ref)
    return row


# ---------------------------------------------------------------------------- checks


@dataclass(frozen=True)
class Problem:
    code: str  # empty, values_changed
    #: None for the title and the escalation route.
    block_key: uuid.UUID | None
    missing: tuple[str, ...] = ()
    added: tuple[str, ...] = ()


def problems(
    row: Translation,
    version: GuideVersion,
    blocks: Sequence[GuideBlock],
    text: dict[uuid.UUID, TranslationBlock],
) -> list[Problem]:
    """What stops approval. Numbers, units and codes must be the same in both languages."""
    pairs: list[tuple[uuid.UUID | None, str, str]] = [(None, version.title, row.title)]
    if version.escalation_route:
        pairs.append((None, version.escalation_route, row.escalation_route or ""))
    pairs += [(b.key, b.text, text[b.key].text if b.key in text else "") for b in blocks]
    out = []
    for key, source, target in pairs:
        if not target.strip():
            out.append(Problem("empty", key))
        elif gap := wording.compare(source, target, version.language, row.language):
            out.append(Problem("values_changed", key, tuple(gap.missing), tuple(gap.added)))
    return out


def _refuse_problems(
    db: TenantSession, row: Translation, version: GuideVersion
) -> tuple[Sequence[GuideBlock], dict[uuid.UUID, TranslationBlock]]:
    blocks, text = repo.blocks(db, version.id), repo.translated(db, row.id)
    found = problems(row, version, blocks, text)
    if any(p.code == "empty" for p in found):
        raise Invalid("Some text is not translated yet", code="translation_incomplete")
    if found:
        raise Invalid("A number, unit or code differs from the source", code="values_changed")
    return blocks, text


# ---------------------------------------------------------------------------- review


def submit(
    db: TenantSession, actor: Principal, translation_id: uuid.UUID, row_version: int
) -> Translation:
    row, version = get(db, translation_id, lock=True)
    if row.state != "draft":
        raise Conflict("This translation is not a draft", code="not_a_draft")
    if row.row_version != row_version:
        raise Conflict("Someone else saved this translation first", code="stale")
    if version.state not in ("in_review", "published"):
        raise Conflict("Submit the guide itself for review first", code="source_not_final")
    blocks, text = _refuse_problems(db, row, version)
    found = lines(blocks, text)
    assert version.content_hash and version.hazard_hash
    fields = {
        "source": version.content_hash,
        "language": row.language,
        "title": row.title,
        "escalation_route": row.escalation_route,
    }
    row.content_hash = wording.content_hash(fields, found)
    row.hazard_hash = wording.hazard_hash(found, version.hazard_hash)
    last = repo.last_checked_hazards(db, version.guide_id, row.language)
    row.hazard_check_required = version.risk == "HIGH" or (
        version.risk == "MEDIUM" and last != row.hazard_hash
    )
    row.round += 1
    db.flush()
    row.state = "bilingual_review"
    db.flush()
    _event(
        db,
        "translation.submitted",
        row,
        version,
        actor.actor_ref,
        round=row.round,
        hazard_check=row.hazard_check_required,
        content_hash=row.content_hash,
    )
    return row


def recall(db: TenantSession, actor: Principal, translation_id: uuid.UUID) -> Translation:
    row, version = get(db, translation_id, lock=True)
    if row.state not in ("bilingual_review", "hazard_check"):
        raise Conflict("This translation is not in review", code="not_in_review")
    if actor.actor_ref not in row.translator_refs:
        raise Forbidden("Only a translator can take it back", code="not_an_author")
    row.state = "draft"
    db.flush()
    _event(db, "translation.recalled", row, version, actor.actor_ref, round=row.round)
    return row


def decide(
    db: TenantSession,
    actor: Principal,
    translation_id: uuid.UUID,
    *,
    content_hash: str,
    approve: bool,
    note: str,
) -> Translation:
    row, version = get(db, translation_id, lock=True)
    kind = {"bilingual_review": "bilingual", "hazard_check": "hazard"}.get(row.state)
    if kind is None:
        raise Conflict("This translation is not in review", code="not_in_review")
    if row.content_hash != content_hash:
        raise Conflict("The text changed after you opened it", code="stale")
    own = [*row.translator_refs, *(version.editor_refs if kind == "hazard" else [])]
    have = review.given(repo.approvals(db, version.id), row.round, row.id)
    review.check_reviewer(actor, kind, own, have)
    people.require_language(db, actor, row.language)
    if not approve:
        if not note.strip():
            raise Invalid("Write what needs to change", code="reason_required")
        review._record(db, actor, version, row, kind, False, note)
        row.state = "draft"
        db.flush()
        _event(
            db, "translation.returned", row, version, actor.actor_ref, round=row.round, role=kind
        )
        return row
    _refuse_problems(db, row, version)
    review._record(db, actor, version, row, kind, True, note)
    if kind == "bilingual" and (version.risk == "HIGH" or row.hazard_check_required):
        row.state = "hazard_check"
    else:
        _approved(db, row, version, actor.actor_ref)
    db.flush()
    _event(
        db,
        "translation.approved",
        row,
        version,
        actor.actor_ref,
        round=row.round,
        role=kind,
        content_hash=content_hash,
    )
    return row


def _approved(db: TenantSession, row: Translation, version: GuideVersion, ref: str) -> None:
    for old in repo.translations(db, [version.id], "approved"):
        if old.language == row.language:
            old.state, old.stop_reason = "withdrawn", "Replaced by a corrected translation"
            _event(db, "translation.withdrawn", old, version, ref, cause="replaced")
            search.forget(db, old.id)
    db.flush()
    row.state, row.approved_at = "approved", utcnow()
    db.flush()
    search.index_translation(db, version, row)
    media.translation_approved(db, row, version)


def withdraw(
    db: TenantSession, actor: Principal, translation_id: uuid.UUID, reason: str
) -> Translation:
    """Stops one language and leaves the others."""
    actor.require(Cap.LANGUAGE_APPROVE, Cap.VERSION_REVIEW)
    if not reason.strip():
        raise Invalid("Write why it is being stopped", code="reason_required")
    row, version = get(db, translation_id, lock=True)
    if row.state != "approved":
        raise Conflict("Only an approved translation can be withdrawn", code="not_published")
    row.state, row.stop_reason = "withdrawn", reason.strip()[:500]
    db.flush()
    search.forget(db, row.id)
    media.translation_withdrawn(db, row, version, actor.actor_ref)
    _event(db, "translation.withdrawn", row, version, actor.actor_ref, cause="person")
    return row


# ---------------------------------------------------------------------------- the source moved


def source_reopened(db: TenantSession, version: GuideVersion) -> None:
    """The source went back to draft, so nothing decided about its translations still holds."""
    for row in repo.translations(db, [version.id]):
        if row.state in ("bilingual_review", "hazard_check"):
            row.state = "draft"
        elif row.state == "approved":
            row.state, row.stop_reason = "withdrawn", "The source text went back to draft"
    db.flush()


def guide_withdrawn(db: TenantSession, version: GuideVersion, ref: str) -> int:
    count = 0
    for row in repo.translations(db, [version.id], *OPEN, "approved"):
        row.state, row.stop_reason, count = "withdrawn", "The guide was withdrawn", count + 1
        _event(db, "translation.withdrawn", row, version, ref, cause="guide")
    db.flush()
    return count
