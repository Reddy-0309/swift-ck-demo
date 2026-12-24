"""What workers read: approved, in effect, in the language they asked for, or a reason why not.

Reads the database on every call and keeps no cache, so a withdrawal counts from its commit.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from app.core.capabilities import Cap
from app.core.config import get_settings
from app.core.db import TenantSession
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Guide, GuideBlock, GuideVersion, Source
from app.repositories import knowledge as repo
from app.schemas.contracts import (
    OUTCOME_OF,
    C2KnowledgeResponse,
    C4MediaReference,
    ContentBlock,
    Outcome,
    Reason,
    SourceCitation,
)
from app.services.knowledge import media, people, texts


@dataclass(frozen=True)
class Reader:
    """Who asks: a signed-in person, or a host's user whose claim was verified."""

    actor: str
    #: Staff who work on guides may read every one of them.
    reads_all: bool = False
    work_roles: frozenset[str] = frozenset()
    #: What people under 18 do is not recorded.
    minor: bool = False

    def may_read(self, version: GuideVersion) -> bool:
        if self.reads_all or not version.audience:
            return True
        return bool(self.work_roles & {a.casefold() for a in version.audience})


def reader(db: TenantSession, who: Principal) -> Reader:
    role, minor = people.work_role(db, who)
    known = frozenset({(role or "").casefold()} - {""})
    return Reader(who.actor_ref, Cap.KNOWLEDGE_READ in who.caps, known, minor)


@dataclass
class Item:
    guide_id: uuid.UUID
    key: str
    title: str
    #: The language of ``title``. The guide's own language if the wanted one is not approved.
    title_language: str
    risk: str
    languages: list[str]
    task_ids: list[str]
    situation_codes: list[str]
    equipment_models: list[str]
    asset_ids: list[str]


def library(db: TenantSession, who: Principal, language: str) -> list[Item]:
    me = reader(db, who)
    versions = [v for v in repo.effective(db, utcnow()) if me.may_read(v)]
    guides = {g.id: g for g in repo.guides(db, [v.guide_id for v in versions])}
    titles: dict[tuple[object, str], str] = {}
    for t in repo.translations(db, [v.id for v in versions], "approved"):
        titles[(t.version_id, t.language)] = t.title
    out = []
    for v in versions:
        other = titles.get((v.id, language))
        out.append(
            Item(
                v.guide_id,
                guides[v.guide_id].key,
                other or v.title,
                language if other else v.language,
                v.risk,
                [v.language, *sorted(x for i, x in titles if i == v.id)],
                v.task_ids,
                v.situation_codes,
                v.equipment_models,
                v.asset_ids,
            )
        )
    return sorted(out, key=lambda i: i.title.casefold())


@dataclass(frozen=True)
class Keepable:
    key: str
    version: GuideVersion
    #: None: not approved in the wanted language.
    title: str | None
    text_hash: str | None

    @property
    def restricted(self) -> bool:
        return bool(self.version.audience)


def keepable(db: TenantSession, who: Principal, language: str) -> list[Keepable]:
    """What this person may read now, for the copy on their phone."""
    me = reader(db, who)
    versions = [v for v in repo.effective(db, utcnow()) if me.may_read(v)]
    keys = {g.id: g.key for g in repo.guides(db, [v.guide_id for v in versions])}
    found = {
        t.version_id: t
        for t in repo.translations(db, [v.id for v in versions], "approved")
        if t.language == language
    }
    out = []
    for v in versions:
        t = found.get(v.id)
        title = v.title if v.language == language else t.title if t else None
        text_hash = None if v.language == language or t is None else f"{t.id}:{t.content_hash}"
        out.append(Keepable(keys[v.guide_id], v, title, text_hash))
    return out


def is_person(actor: str) -> bool:
    """Host applications send a digest that belongs to nobody we know."""
    try:
        uuid.UUID(actor)
    except ValueError:
        return False
    return True


def live_titles(db: TenantSession) -> list[tuple[uuid.UUID, str, str, str]]:
    """Id, key, title and language of each guide in effect. For staff who link to guides."""
    versions = list(repo.effective(db, utcnow()))
    keys = {g.id: g.key for g in repo.guides(db, [v.guide_id for v in versions])}
    rows = [(v.guide_id, keys[v.guide_id], v.title, v.language) for v in versions]
    return sorted(rows, key=lambda r: r[2].casefold())


def live_guides(db: TenantSession, guide_ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """Which of these guides have a version in effect now."""
    if not guide_ids:
        return set()
    return {v.guide_id for v in repo.effective(db, utcnow())} & guide_ids


def guides_exist(db: TenantSession, guide_ids: set[uuid.UUID]) -> bool:
    return not guide_ids or len(repo.guides(db, guide_ids)) == len(guide_ids)


def no(
    request_id: str,
    reason: Reason,
    detail: str,
    languages: list[str] | None = None,
    required: list[str] | None = None,
) -> C2KnowledgeResponse:
    return C2KnowledgeResponse(
        request_id=request_id,
        outcome=OUTCOME_OF[reason],
        reason=reason,
        reason_detail=detail,
        available_languages=languages,
        required_context=required,
    )


def read(
    db: TenantSession, me: Reader, *, key: str, language: str, request_id: str
) -> C2KnowledgeResponse:
    guide = repo.guide_by_key(db, key)
    live = repo.effective(db, utcnow(), guide.id) if guide else []
    if guide is None or not live:
        return _not_live(db, guide, me, request_id)
    if not me.may_read(live[0]):
        return no(request_id, Reason.RESTRICTED_ROLE, "role_not_permitted")
    return answer(db, live[0], language, request_id)


def answer(
    db: TenantSession, version: GuideVersion, language: str, request_id: str
) -> C2KnowledgeResponse:
    """The stored words in the wanted language, or which languages there are. Never another one."""
    text = texts.approved(db, version, language)
    if text is None:
        others = [t.language for t in repo.translations(db, [version.id], "approved")]
        return no(
            request_id,
            Reason.LANGUAGE_NOT_APPROVED,
            "language_not_approved",
            [version.language, *sorted(others)],
        )
    blocks = repo.blocks(db, version.id)
    return C2KnowledgeResponse(
        request_id=request_id,
        outcome=Outcome.ANSWER,
        object_id=str(version.guide_id),
        object_version=version.number,
        language_version_id=str(text.translation.id if text.translation else version.id),
        risk_class=version.risk,
        title=text.title,
        content=[
            ContentBlock(id=str(x.key), type=x.type, order=i, text=x.text)
            for i, x in enumerate(text.lines)
        ],
        source_citation=_citation(db, version, list(blocks)),
        effective_from=version.effective_from,
        effective_to=version.effective_to,
        media_refs=_media(db, version, language),
        escalation_route=text.escalation_route,
    )


def stopped(db: TenantSession, live: Sequence[GuideVersion]) -> list[GuideVersion]:
    """Guides without a live version whose last started version was withdrawn or paused."""
    has_live, now = {v.guide_id for v in live}, utcnow()
    gone = {
        v.guide_id
        for v in repo.in_state(db, "withdrawn", "suspended")
        if v.guide_id not in has_live
    }
    last: dict[object, GuideVersion] = {}
    for v in repo.versions(db, gone):  # newest first
        if v.published_at and v.effective_from and v.effective_from <= now:
            last.setdefault(v.guide_id, v)
    return [v for v in last.values() if v.state in ("withdrawn", "suspended")]


def _not_live(
    db: TenantSession, guide: Guide | None, me: Reader, request_id: str
) -> C2KnowledgeResponse:
    """Only someone who could read a withdrawn guide learns that there was one."""
    for v in stopped(db, []) if guide else []:
        if guide and v.guide_id == guide.id and me.may_read(v):
            return no(request_id, Reason.WITHDRAWN, v.state)
    return no(request_id, Reason.NO_APPROVED_MATCH, "no_applicable_object")


def _citation(
    db: TenantSession, version: GuideVersion, blocks: list[GuideBlock]
) -> SourceCitation | None:
    source = repo.one(db, Source, version.source_id) if version.source_id else None
    if source is None:
        return None
    position = {p.number: p.position for p in repo.pages(db, source.id)}
    spans = [
        (position[b.page] + b.span_start, position[b.page] + b.span_end)
        for b in blocks
        if b.source_id == source.id and b.page in position
        if b.span_start is not None and b.span_end is not None
    ]
    return SourceCitation(
        source_document_id=str(source.id),
        document_key=source.document_key,
        title=source.title,
        revision=source.revision,
        section=version.section,
        span_start=min((s for s, _ in spans), default=None),
        span_end=max((e for _, e in spans), default=None),
    )


def _media(db: TenantSession, version: GuideVersion, language: str) -> list[C4MediaReference]:
    expires = utcnow() + timedelta(seconds=get_settings().presign_ttl_seconds)
    made_from = {v.id: v.content_hash for v in repo.versions(db, [version.guide_id])}
    return [
        C4MediaReference(
            media_id=str(m.asset.id),
            type=m.asset.kind,
            title=m.asset.title,
            object_version_hash=made_from[m.asset.version_id] or "",
            language_version_id=str(m.asset.translation_id) if m.asset.translation_id else None,
            rights_license_id=str(m.asset.rights_id),
            approval_state=m.asset.state,
            rendition_uri=m.url or "",
            expires_at=expires,
        )
        for m in media.served(db, version, language)
    ]
