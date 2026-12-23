"""What workers read: approved, in effect, in the language they asked for, or a reason why not.

Reads the database on every call and keeps no cache, so a withdrawal counts from its commit.
"""

from __future__ import annotations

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


def _may_read(db: TenantSession, who: Principal) -> tuple[bool, str]:
    return Cap.KNOWLEDGE_READ in who.caps, (people.work_role(db, who) or "").casefold()


def _allowed(version: GuideVersion, reader: tuple[bool, str]) -> bool:
    sees_all, role = reader
    return sees_all or not version.audience or role in {a.casefold() for a in version.audience}


@dataclass
class Item:
    key: str
    title: str
    #: The language of ``title``. The guide's own language if the wanted one is not approved.
    title_language: str
    risk: str
    languages: list[str]


def library(db: TenantSession, who: Principal, language: str) -> list[Item]:
    reader = _may_read(db, who)
    versions = [v for v in repo.effective(db, utcnow()) if _allowed(v, reader)]
    guides = {g.id: g for g in repo.guides(db, [v.guide_id for v in versions])}
    titles: dict[tuple[object, str], str] = {}
    for t in repo.translations(db, [v.id for v in versions], "approved"):
        titles[(t.version_id, t.language)] = t.title
    out = []
    for v in versions:
        other = titles.get((v.id, language))
        out.append(
            Item(
                guides[v.guide_id].key,
                other or v.title,
                language if other else v.language,
                v.risk,
                [v.language, *sorted(x for i, x in titles if i == v.id)],
            )
        )
    return sorted(out, key=lambda i: i.title.casefold())


def _no(
    request_id: str, reason: Reason, detail: str, languages: list[str] | None = None
) -> C2KnowledgeResponse:
    return C2KnowledgeResponse(
        request_id=request_id,
        outcome=OUTCOME_OF[reason],
        reason=reason,
        reason_detail=detail,
        available_languages=languages,
    )


def read(
    db: TenantSession, who: Principal, *, key: str, language: str, request_id: str
) -> C2KnowledgeResponse:
    reader, now = _may_read(db, who), utcnow()
    guide = repo.guide_by_key(db, key)
    live = repo.effective(db, now, guide.id) if guide else []
    if guide is None or not live:
        return _not_live(db, guide, reader, request_id)
    version = live[0]
    if not _allowed(version, reader):
        return _no(request_id, Reason.RESTRICTED_ROLE, "role_not_permitted")
    text = texts.approved(db, version, language)
    if text is None:
        others = [t.language for t in repo.translations(db, [version.id], "approved")]
        return _no(
            request_id,
            Reason.LANGUAGE_NOT_APPROVED,
            "language_not_approved",
            [version.language, *sorted(others)],
        )
    blocks = repo.blocks(db, version.id)
    return C2KnowledgeResponse(
        request_id=request_id,
        outcome=Outcome.ANSWER,
        object_id=str(guide.id),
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


def _not_live(
    db: TenantSession, guide: Guide | None, reader: tuple[bool, str], request_id: str
) -> C2KnowledgeResponse:
    """Only someone who could read a withdrawn guide learns that there was one."""
    if guide:
        past = [v for v in repo.versions(db, [guide.id]) if v.published_at]
        started = [v for v in past if v.effective_from and v.effective_from <= utcnow()]
        if started and started[0].state in ("withdrawn", "suspended"):
            if _allowed(started[0], reader):
                return _no(request_id, Reason.WITHDRAWN, started[0].state)
    return _no(request_id, Reason.NO_APPROVED_MATCH, "no_applicable_object")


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
