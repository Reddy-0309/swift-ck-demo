"""Guides and their drafts. Deciding and publishing are in ``review``."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from app.core import audit
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.models import (
    ExtractionRun,
    Guide,
    GuideBlock,
    GuideComment,
    GuideVersion,
    Source,
)
from app.models.knowledge import BLOCK_TYPES, HAZARD_TYPES, RISKS
from app.repositories import knowledge as repo
from app.repositories import ops
from app.services.knowledge import sources, wording
from app.services.knowledge.rules import Section
from app.services.knowledge.wording import Line

LISTS = (
    "audience",
    "task_ids",
    "situation_codes",
    "equipment_models",
    "asset_ids",
    "zone_ids",
    "workflow_states",
    "screen_ids",
)
MAX_BLOCKS = 300


# ---------------------------------------------------------------------------- reading


def get_version(db: TenantSession, version_id: uuid.UUID, *, lock: bool = False) -> GuideVersion:
    row = repo.one(db, GuideVersion, version_id, lock=lock)
    if row is None:
        raise NotFound("Guide version not found")
    return row


def get_guide(db: TenantSession, guide_id: uuid.UUID, *, lock: bool = False) -> Guide:
    row = repo.one(db, Guide, guide_id, lock=lock)
    if row is None:
        raise NotFound("Guide not found")
    return row


def blocks_of(db: TenantSession, version_id: uuid.UUID) -> Sequence[GuideBlock]:
    return repo.blocks(db, version_id)


def history(db: TenantSession, guide_id: uuid.UUID) -> tuple[Guide, Sequence[GuideVersion]]:
    guide = get_guide(db, guide_id)
    return guide, repo.versions(db, [guide.id])


def lines(rows: Iterable[GuideBlock]) -> list[Line]:
    return [Line(b.key, b.type, b.text) for b in rows]


def details(version: GuideVersion) -> dict[str, Any]:
    """Everything a reader or matcher sees besides the blocks."""
    return {
        "title": version.title,
        "language": version.language,
        "risk": version.risk,
        "escalation_route": version.escalation_route,
        **{name: sorted(getattr(version, name)) for name in LISTS},
    }


def hashes(version: GuideVersion, rows: Iterable[GuideBlock]) -> tuple[str, str]:
    found = lines(rows)
    fields = details(version) | {"source": version.source_id, "section": version.section}
    return wording.content_hash(fields, found), wording.hazard_hash(found)


@dataclass
class Listed:
    guide: Guide
    latest: GuideVersion
    published: GuideVersion | None
    languages: list[str]


def listing(db: TenantSession) -> list[Listed]:
    by_guide: dict[uuid.UUID, list[GuideVersion]] = {}
    guides = repo.guides(db)
    for v in repo.versions(db, [g.id for g in guides]):
        by_guide.setdefault(v.guide_id, []).append(v)
    now = utcnow()
    live = {v.guide_id: v for v in reversed(repo.effective(db, now))}
    approved: dict[uuid.UUID, list[str]] = {}
    for t in repo.translations(db, [v.id for v in live.values()], "approved"):
        approved.setdefault(t.version_id, []).append(t.language)
    out = []
    for g in guides:
        if versions := by_guide.get(g.id):
            current = live.get(g.id)
            languages = [current.language, *approved.get(current.id, [])] if current else []
            out.append(Listed(g, versions[0], current, languages))
    return out


# ---------------------------------------------------------------------------- drafts


@dataclass
class NewBlock:
    type: str
    text: str
    origin: str
    key: uuid.UUID = field(default_factory=uuid.uuid4)
    doubt: str | None = None
    source_id: uuid.UUID | None = None
    page: int | None = None
    span_start: int | None = None
    span_end: int | None = None
    excerpt: str | None = None
    uncited_reason: str | None = None


def _add_version(
    db: TenantSession,
    guide: Guide,
    *,
    actor_ref: str,
    source: Source | None,
    base: GuideVersion | None,
    run: ExtractionRun | None,
    values: dict[str, Any],
    blocks: list[NewBlock],
) -> GuideVersion:
    version = GuideVersion(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        guide_id=guide.id,
        number=ops.next_number(db, f"guide:{guide.id}"),
        state="draft",
        source_id=source.id if source else None,
        run_id=run.id if run else None,
        based_on_id=base.id if base else None,
        editor_refs=[actor_ref],
        minor=False,
        round=0,
        hazard_check_required=True,
        **values,
    )
    if version.risk == "LOW" and any(b.type in HAZARD_TYPES for b in blocks):
        version.risk = "MEDIUM"
    db.add(version)
    db.flush()
    db.add_all(
        GuideBlock(tenant_id=db.tenant_id, version_id=version.id, position=i, **vars(b))
        for i, b in enumerate(blocks)
    )
    db.flush()
    audit.record(
        db,
        "guide.version_created",
        entity_type="guide_version",
        entity_id=str(version.id),
        actor_ref=actor_ref,
        number=version.number,
        source_id=str(source.id) if source else None,
        extracted=run is not None,
        based_on=base.number if base else None,
    )
    return version


def _new_guide(db: TenantSession, key: str, actor_ref: str, source: Source) -> Guide:
    guide = Guide(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        key=key,
        source_changed=False,
        created_by_ref=actor_ref,
    )
    db.add(guide)
    db.flush()
    audit.record(
        db,
        "guide.created",
        entity_type="guide",
        entity_id=str(guide.id),
        actor_ref=actor_ref,
        key=key,
        source_id=str(source.id),
    )
    return guide


def make_key(source: Source, title: str, number: int) -> str:
    """Readable where the title has Latin letters, and stable for the same section in any case."""
    words = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    letters = sum(c.isalpha() for c in title)
    if letters and sum(c.isascii() and c.isalpha() for c in title) < letters / 2:
        words = f"section-{sha256_hex(wording.squash(title))[:10]}"
    document = source.document_key.lower()
    return f"{document}.{words or f'section-{number}'}"[:120].rstrip("-.")


def align(old: Sequence[GuideBlock], new: list[NewBlock]) -> None:
    """Give blocks that are still the same block their old key."""
    free = {b.key: b for b in old}
    for exact in (True, False):
        for block in new:
            if block.key in {b.key for b in old}:
                continue
            best, score = None, 0.6
            for candidate in free.values():
                if exact:
                    if candidate.text == block.text and candidate.type == block.type:
                        best = candidate
                        break
                    continue
                if candidate.type != block.type:
                    continue
                likeness = SequenceMatcher(None, candidate.text, block.text, autojunk=False).ratio()
                if likeness > score:
                    best, score = candidate, likeness
            if best:
                block.key = best.key
                del free[best.key]


def from_section(
    db: TenantSession, run: ExtractionRun, source: Source, section: Section, number: int
) -> str | None:
    """A draft from one section of a document, or the reason there is none."""
    key = make_key(source, section.title, number)
    guide = repo.guide_by_key(db, key, lock=True)
    previous = repo.versions(db, [guide.id]) if guide else []
    if any(v.state in ("draft", "in_review") for v in previous):
        return "guide_has_open_draft"
    base = previous[0] if previous else None
    old = repo.blocks(db, base.id) if base else []
    blocks = [
        NewBlock(
            type=b.type,
            text=b.text,
            origin="extracted",
            doubt=b.doubt or None,
            source_id=source.id,
            page=b.page,
            span_start=b.start,
            span_end=b.end,
            excerpt=b.excerpt,
        )
        for b in section.blocks[:MAX_BLOCKS]
    ]
    align(old, blocks)
    found = {k: v for k, v in section.fields.items() if k in LISTS}
    route = section.fields.get("escalation_route")
    hazards = any(b.type in HAZARD_TYPES for b in blocks)
    values: dict[str, Any] = {
        "title": section.title,
        "section": section.title,
        "language": source.language,
        "risk": base.risk if base else ("HIGH" if hazards else "MEDIUM"),
        "escalation_route": route[0][:300] if route else (base.escalation_route if base else None),
        **{name: found.get(name, getattr(base, name) if base else []) for name in LISTS},
    }
    if base and base.state in ("published", "suspended"):
        same_text = [(b.key, b.type, b.text) for b in old] == [
            (b.key, b.type, b.text) for b in blocks
        ]
        if same_text and all(
            (sorted(v) if isinstance(v, list) else v) == details(base).get(k, base.section)
            for k, v in values.items()
        ):
            return "guide_unchanged"
    if guide is None:
        guide = _new_guide(db, key, run.created_by_ref, source)
    _add_version(
        db,
        guide,
        actor_ref=run.created_by_ref,
        source=source,
        base=base,
        run=run,
        values=values,
        blocks=blocks,
    )
    return None


def create(
    db: TenantSession, actor: Principal, *, source_id: uuid.UUID, title: str, risk: str
) -> GuideVersion:
    """An empty draft about a document, for text a person will write or pick out."""
    source = sources.get(db, source_id)
    if source.status != "ready":
        raise Conflict("The document has not been read yet", code="source_not_ready")
    key = make_key(source, title, 0)
    guide = repo.guide_by_key(db, key, lock=True)
    if guide and repo.versions(db, [guide.id]):
        raise Conflict("This document already has a guide with this title", code="guide_exists")
    return _add_version(
        db,
        guide or _new_guide(db, key, actor.actor_ref, source),
        actor_ref=actor.actor_ref,
        source=source,
        base=None,
        run=None,
        values={
            "title": title,
            "section": None,
            "language": source.language,
            "risk": risk,
            "escalation_route": None,
            **{name: [] for name in LISTS},
        },
        blocks=[],
    )


def new_version(db: TenantSession, actor: Principal, guide_id: uuid.UUID) -> GuideVersion:
    """Copy the latest version into a draft. Citations move to the newest document revision."""
    guide = get_guide(db, guide_id, lock=True)
    versions = repo.versions(db, [guide.id])
    if not versions:
        raise NotFound("Guide not found")
    if any(v.state in ("draft", "in_review") for v in versions):
        raise Conflict("This guide already has an open draft", code="draft_exists")
    base = next((v for v in versions if v.state in ("published", "suspended")), versions[0])
    old = repo.blocks(db, base.id)
    source = sources.get(db, base.source_id) if base.source_id else None
    newest = repo.newer_ready_revision(db, source) if source else None
    pages = {p.number: p.text for p in repo.pages(db, newest.id)} if newest else {}
    names = [c.name for c in GuideBlock.__table__.columns]
    blocks = []
    for b in old:
        copy = {n: getattr(b, n) for n in names if n not in ("tenant_id", "version_id", "position")}
        if newest and b.excerpt:
            copy |= _cite_again(newest, pages, b.excerpt)
        blocks.append(NewBlock(**copy))
    version = _add_version(
        db,
        guide,
        actor_ref=actor.actor_ref,
        source=newest or source,
        base=base,
        run=None,
        values={
            "title": base.title,
            "section": base.section,
            "language": base.language,
            "risk": base.risk,
            "escalation_route": base.escalation_route,
            **{name: list(getattr(base, name)) for name in LISTS},
        },
        blocks=blocks,
    )
    return version


def _cite_again(source: Source, pages: dict[int, str], excerpt: str) -> dict[str, Any]:
    pattern = re.compile(r"\s+".join(re.escape(w) for w in excerpt.split()))
    for number, text in pages.items():
        if m := pattern.search(text):
            return {
                "source_id": source.id,
                "page": number,
                "span_start": m.start(),
                "span_end": m.end(),
                "excerpt": m.group(0),
            }
    empty: dict[str, Any] = dict.fromkeys(
        ("source_id", "page", "span_start", "span_end", "excerpt"), None
    )
    return empty | {"doubt": "The new document no longer has this passage"}


# ---------------------------------------------------------------------------- editing


@dataclass(frozen=True)
class Citation:
    page: int
    start: int
    end: int


@dataclass(frozen=True)
class BlockEdit:
    key: uuid.UUID | None
    type: str
    text: str
    #: A new passage. Left out, the block keeps the one it has.
    cite: Citation | None = None
    uncited_reason: str | None = None


def _editable(
    db: TenantSession, actor: Principal, version_id: uuid.UUID, row_version: int
) -> GuideVersion:
    version = get_version(db, version_id, lock=True)
    if version.state != "draft":
        raise Conflict("Only a draft can be edited", code="not_a_draft")
    if version.row_version != row_version:
        raise Conflict("Someone else saved this draft first", code="stale")
    if actor.actor_ref not in version.editor_refs:
        version.editor_refs = [*version.editor_refs, actor.actor_ref]
    version.updated_at = utcnow()
    return version


def save(
    db: TenantSession,
    actor: Principal,
    version_id: uuid.UUID,
    *,
    row_version: int,
    fields: dict[str, Any],
    blocks: list[BlockEdit],
) -> GuideVersion:
    """Replace the draft's text. Where each passage came from is kept, never taken on trust."""
    version = _editable(db, actor, version_id, row_version)
    if len(blocks) > MAX_BLOCKS:
        raise Invalid(f"A guide can have {MAX_BLOCKS} blocks at most", code="too_many_blocks")
    for name in ("title", "escalation_route", *LISTS):
        if name in fields:
            setattr(version, name, fields[name])
    existing = {b.key: b for b in repo.blocks(db, version.id)}
    keys = [b.key for b in blocks if b.key]
    if len(set(keys)) != len(keys) or set(keys) - existing.keys():
        raise Invalid("The blocks do not match this draft", code="invalid_blocks")
    repo.delete_blocks(db, version.id, set(keys))
    pages = (
        {p.number: p.text for p in repo.pages(db, version.source_id)} if version.source_id else {}
    )
    for position, edit in enumerate(blocks):
        if edit.type not in BLOCK_TYPES or not edit.text.strip():
            raise Invalid("Every block needs a type and text", code="invalid_blocks")
        row = existing.get(edit.key) if edit.key else None
        if row is None:
            row = GuideBlock(
                tenant_id=db.tenant_id, version_id=version.id, key=uuid.uuid4(), origin="written"
            )
            db.add(row)
        elif row.origin == "extracted" and (row.text, row.type) != (edit.text, edit.type):
            row.origin = "edited"
        row.position, row.type, row.text = position, edit.type, edit.text
        row.uncited_reason = edit.uncited_reason or None
        if edit.cite:
            text = pages.get(edit.cite.page, "")
            excerpt = text[edit.cite.start : edit.cite.end]
            if not excerpt.strip() or edit.cite.start < 0:
                raise Invalid("The passage is not in the document", code="invalid_citation")
            row.source_id, row.page, row.excerpt = version.source_id, edit.cite.page, excerpt
            row.span_start, row.span_end = edit.cite.start, edit.cite.end
            row.doubt = None
    if version.risk == "LOW" and any(b.type in HAZARD_TYPES for b in blocks):
        _change_risk(db, version, "MEDIUM", actor.actor_ref, by_rule=True)
    audit.record(
        db,
        "guide.edited",
        entity_type="guide_version",
        entity_id=str(version.id),
        actor_ref=actor.actor_ref,
        number=version.number,
        blocks=len(blocks),
    )
    db.flush()
    return version


def _change_risk(
    db: TenantSession,
    version: GuideVersion,
    risk: str,
    actor_ref: str,
    *,
    by_rule: bool = False,
    comment_id: uuid.UUID | None = None,
) -> None:
    before, version.risk = version.risk, risk
    audit.record(
        db,
        "guide.risk_changed",
        entity_type="guide_version",
        entity_id=str(version.id),
        actor_ref=actor_ref,
        number=version.number,
        before=before,
        after=risk,
        by_rule=by_rule,
        comment_id=str(comment_id) if comment_id else None,
    )


def set_risk(
    db: TenantSession,
    actor: Principal,
    version_id: uuid.UUID,
    *,
    row_version: int,
    risk: str,
    reason: str,
) -> GuideVersion:
    """Anyone who edits may raise the risk. Lowering it needs an expert who is not an author."""
    version = get_version(db, version_id, lock=True)
    if version.state != "draft":
        raise Conflict("Only a draft can be edited", code="not_a_draft")
    if version.row_version != row_version:
        raise Conflict("Someone else saved this draft first", code="stale")
    if risk == version.risk:
        return version
    if risk == "LOW" and any(b.type in HAZARD_TYPES for b in repo.blocks(db, version.id)):
        raise Invalid("A guide with hazard text cannot be low risk", code="hazard_floor")
    comment = None
    if RISKS.index(risk) < RISKS.index(version.risk):
        actor.require(Cap.VERSION_REVIEW)
        if actor.actor_ref in version.editor_refs:
            raise Forbidden("An author cannot lower the risk of their own guide", code="own_work")
        if not reason.strip():
            raise Invalid("Write why the risk is lower", code="reason_required")
        comment = _comment(
            db, actor, version, body=f"{version.risk} → {risk}: {reason.strip()}", block_key=None
        )
    else:
        actor.require(Cap.DRAFT_EDIT)
    _change_risk(db, version, risk, actor.actor_ref, comment_id=comment.id if comment else None)
    db.flush()
    return version


def discard(db: TenantSession, actor: Principal, version_id: uuid.UUID, row_version: int) -> None:
    version = get_version(db, version_id, lock=True)
    if version.state != "draft" or version.round:
        raise Conflict("Only a draft that was never submitted can be discarded", code="not_a_draft")
    if version.row_version != row_version:
        raise Conflict("Someone else saved this draft first", code="stale")
    audit.record(
        db,
        "guide.draft_discarded",
        entity_type="guide_version",
        entity_id=str(version.id),
        actor_ref=actor.actor_ref,
        number=version.number,
    )
    db.delete(version)
    db.flush()


def confirm_source(db: TenantSession, actor: Principal, guide_id: uuid.UUID) -> Guide:
    """An expert has read the new document revision and the guide is still right."""
    guide = get_guide(db, guide_id, lock=True)
    if not guide.source_changed:
        return guide
    guide.source_changed = False
    versions = [v for v in repo.versions(db, [guide.id]) if v.source_id]
    source = sources.get(db, versions[0].source_id) if versions and versions[0].source_id else None
    newest = repo.newer_ready_revision(db, source) if source else None
    audit.record(
        db,
        "guide.source_confirmed",
        entity_type="guide",
        entity_id=str(guide.id),
        actor_ref=actor.actor_ref,
        source_id=str((newest or source).id) if source else None,
    )
    return guide


# ---------------------------------------------------------------------------- comments


def _comment(
    db: TenantSession,
    actor: Principal,
    version: GuideVersion,
    *,
    body: str,
    block_key: uuid.UUID | None,
    language: str | None = None,
) -> GuideComment:
    row = GuideComment(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        version_id=version.id,
        block_key=block_key,
        language=language or version.language,
        body=body[:2000],
        actor_ref=actor.actor_ref,
        created_at=utcnow(),
    )
    db.add(row)
    return row


def comment(
    db: TenantSession,
    actor: Principal,
    version_id: uuid.UUID,
    *,
    body: str,
    block_key: uuid.UUID | None,
    language: str | None,
) -> GuideComment:
    version = get_version(db, version_id)
    if block_key and block_key not in {b.key for b in repo.blocks(db, version_id)}:
        raise Invalid("This block is not in the version", code="invalid_blocks")
    return _comment(db, actor, version, body=body, block_key=block_key, language=language)


def resolve_comment(db: TenantSession, actor: Principal, comment_id: uuid.UUID) -> GuideComment:
    row = repo.one(db, GuideComment, comment_id, lock=True)
    if row is None:
        raise NotFound("Comment not found")
    if row.resolved_at is None:
        row.resolved_at, row.resolved_by_ref = utcnow(), actor.actor_ref
    return row


# ---------------------------------------------------------------------------- checks


@dataclass(frozen=True)
class Problem:
    code: str
    block_key: uuid.UUID | None = None


def problems(version: GuideVersion, rows: Sequence[GuideBlock]) -> list[Problem]:
    """What stops this draft from being submitted."""
    out = []
    if version.source_id is None:
        out.append(Problem("no_source"))
    if not rows:
        out.append(Problem("no_blocks"))
    for b in rows:
        if b.excerpt is None and not (b.uncited_reason or "").strip():
            out.append(Problem("uncited", b.key))
    return out


def differs_from_source(block: GuideBlock, language: str) -> tuple[str, ...]:
    """Numbers, units and codes in the block that its passage does not have, and the reverse."""
    if not block.excerpt:
        return ()
    # The number of a step belongs to the list, not to the instruction.
    passage = re.sub(r"^\s*(?:step\s*)?\d{1,3}[.):]\s+", "", block.excerpt, flags=re.IGNORECASE)
    gap = wording.compare(passage, block.text, language, language)
    return (*gap.missing, *gap.added)
