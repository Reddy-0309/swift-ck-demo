"""One version or translation with everything a reviewer needs on one screen."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.principal import Principal
from app.models import (
    Approval,
    Guide,
    GuideBlock,
    GuideComment,
    GuideVersion,
    Source,
    Translation,
    TranslationBlock,
)
from app.repositories import knowledge as repo
from app.schemas.contracts import C3VersionReference, SourceSpan
from app.services.knowledge import guides, people, review, translations


@dataclass
class VersionView:
    guide: Guide
    version: GuideVersion
    source: Source | None
    #: A newer revision of the document than the one this version cites.
    newer_source: Source | None
    blocks: Sequence[GuideBlock]
    #: Block key to the numbers and codes that differ from the cited passage.
    differs: dict[uuid.UUID, tuple[str, ...]]
    problems: list[guides.Problem]
    not_minor: list[str]
    approvals: Sequence[Approval]
    comments: Sequence[GuideComment]
    translations: Sequence[Translation]
    next_role: str | None
    actions: list[str]
    names: dict[str, str] = field(default_factory=dict)


def version(db: TenantSession, who: Principal, version_id: uuid.UUID) -> VersionView:
    v = guides.get_version(db, version_id)
    blocks = repo.blocks(db, v.id)
    approvals = [a for a in repo.approvals(db, v.id) if a.translation_id is None]
    comments = repo.comments(db, v.id)
    source = repo.one(db, Source, v.source_id) if v.source_id else None
    open_ = v.state == "draft"
    out = VersionView(
        guide=guides.get_guide(db, v.guide_id),
        version=v,
        source=source,
        newer_source=repo.newer_ready_revision(db, source) if source else None,
        blocks=blocks,
        differs={b.key: d for b in blocks if (d := guides.differs_from_source(b, v.language))},
        problems=guides.problems(v, blocks) if open_ else [],
        not_minor=review.why_not_minor(db, v) if open_ else [],
        approvals=approvals,
        comments=comments,
        translations=repo.translations(db, [v.id]),
        next_role=review.outstanding(v, approvals) if v.state == "in_review" else None,
        actions=[],
    )
    out.actions = _version_actions(db, who, out)
    refs = {*v.editor_refs, *(a.actor_ref for a in approvals), *(c.actor_ref for c in comments)}
    out.names = people.names(db, refs | ({v.published_by_ref} if v.published_by_ref else set()))
    return out


def _version_actions(db: TenantSession, who: Principal, view: VersionView) -> list[str]:
    """Buttons worth showing. The services check every rule again."""
    v, own = view.version, who.actor_ref in view.version.editor_refs
    can = who.caps
    out = []
    if v.state == "draft" and Cap.DRAFT_EDIT in can:
        out += ["edit", "submit", *(["discard"] if v.round == 0 else [])]
    if v.state == "in_review":
        if own and Cap.DRAFT_EDIT in can:
            out.append("recall")
        if not own and view.next_role:
            given = review.given(view.approvals, v.round, None)
            second = any(
                a.actor_ref == who.actor_ref for k, a in given.items() if k != view.next_role
            )
            speaks = view.next_role != "hazard" or v.language in people.languages(db, who)
            if review.ROLE_CAP[view.next_role] in can and not second and speaks:
                out.append("decide")
        if not own and view.next_role is None:
            if Cap.VERSION_REVIEW in can:
                out.append("publish")
            if Cap.VERSION_REVIEW in can or Cap.HAZARD_CHECK in can:
                out.append("return")
    if Cap.VERSION_REVIEW in can:
        out += {
            "published": ["suspend", "withdraw"],
            "suspended": ["resume", "withdraw"],
            "superseded": ["withdraw"],
        }.get(v.state, [])
        if v.state == "draft" and not own:
            out.append("lower_risk")
    if Cap.LANGUAGE_DRAFT in can and v.state in ("draft", "in_review", "published", "suspended"):
        out.append("translate")
    return out


@dataclass
class TranslationView:
    guide: Guide
    version: GuideVersion
    translation: Translation
    blocks: Sequence[GuideBlock]
    text: dict[uuid.UUID, TranslationBlock]
    problems: list[translations.Problem]
    approvals: list[Approval]
    comments: list[GuideComment]
    actions: list[str]
    names: dict[str, str]


def translation(db: TenantSession, who: Principal, translation_id: uuid.UUID) -> TranslationView:
    t, v = translations.get(db, translation_id)
    blocks, text = repo.blocks(db, v.id), repo.translated(db, t.id)
    approvals = [a for a in repo.approvals(db, v.id) if a.translation_id == t.id]
    comments = [c for c in repo.comments(db, v.id) if c.language == t.language]
    own, can = who.actor_ref in t.translator_refs, who.caps
    actions = []
    if t.state == "draft" and Cap.LANGUAGE_DRAFT in can:
        actions += ["edit", *(["submit"] if v.state in ("in_review", "published") else [])]
    kind = {"bilingual_review": "bilingual", "hazard_check": "hazard"}.get(t.state)
    if kind:
        given = review.given(approvals, t.round, t.id)
        blocked = (
            own
            or any(a.actor_ref == who.actor_ref for a in given.values())
            or (kind == "hazard" and who.actor_ref in v.editor_refs)
        )
        if own and Cap.LANGUAGE_DRAFT in can:
            actions.append("recall")
        if not blocked and review.ROLE_CAP[kind] in can and t.language in people.languages(db, who):
            actions.append("decide")
    if t.state == "approved" and (Cap.LANGUAGE_APPROVE in can or Cap.VERSION_REVIEW in can):
        actions.append("withdraw")
    refs = {
        *t.translator_refs,
        *(a.actor_ref for a in approvals),
        *(c.actor_ref for c in comments),
    }
    return TranslationView(
        guide=guides.get_guide(db, v.guide_id),
        version=v,
        translation=t,
        blocks=blocks,
        text=text,
        problems=translations.problems(t, v, blocks, text) if t.state != "withdrawn" else [],
        approvals=approvals,
        comments=comments,
        actions=actions,
        names=people.names(db, refs),
    )


def reference(db: TenantSession, version_id: uuid.UUID) -> C3VersionReference:
    """The C3 record of one version: where its words come from and who approved them."""
    v = guides.get_version(db, version_id)
    source = repo.one(db, Source, v.source_id) if v.source_id else None
    given = review.given(repo.approvals(db, v.id), v.round, None)
    later = [
        x.number
        for x in repo.versions(db, [v.guide_id])
        if x.number > v.number and x.published_at is not None
    ]
    return C3VersionReference(
        object_id=str(v.guide_id),
        version=v.number,
        source_document_id=str(source.id) if source else None,
        source_hash=source.sha256 if source else None,
        spans=[
            SourceSpan(
                block_id=str(b.key), page=b.page, span_start=b.span_start, span_end=b.span_end
            )
            for b in repo.blocks(db, v.id)
            if b.page is not None and b.span_start is not None and b.span_end is not None
        ],
        approval_state=v.state,
        approver=uuid.UUID(given["sme"].actor_ref) if "sme" in given else None,
        effective_from=v.effective_from,
        effective_to=v.effective_to,
        superseded_by=min(later) if v.state == "superseded" and later else None,
        withdrawn_at=v.stopped_at if v.state == "withdrawn" else None,
    )
