"""Knowledge delivery: C1 context request → C2 knowledge response.

Order of operations (CN §4.2):
1. contract version and signed identity;
2. candidates limited to published, effective, approved-language knowledge;
3. deterministic permission and applicability checks;
4. context-key lookup, or hybrid retrieval when a free-text query is supplied;
5. verbatim rendering with citation — there is no generative answer path;
6. one C5 event recorded with the exact object version.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import CONTRACT_VERSION, get_settings
from app.core.errors import ContractVersionError
from app.core.security import Principal
from app.models import (
    AnalyticsEvent,
    DistributionClass,
    KnowledgeObject,
    LanguageVariant,
    MediaAsset,
    MediaState,
    ObjectVersion,
    VariantState,
    VersionState,
    utcnow,
)
from app.schemas.contracts import (
    C1ContextRequest,
    C2KnowledgeResponse,
    ContentBlock,
    MediaRef,
    Outcome,
    SourceCitation,
)
from app.services import retrieval
from app.services.common import pseudonym

AMBIGUITY_MARGIN = 0.05


@dataclass
class _Decision:
    outcome: Outcome
    version: ObjectVersion | None = None
    variant: LanguageVariant | None = None
    required_context: list[str] = field(default_factory=list)
    reason: str | None = None
    score: float | None = None


def eligible_versions(db: Session, tenant_id: str) -> list[ObjectVersion]:
    now = utcnow()
    rows = db.scalars(
        select(ObjectVersion)
        .join(KnowledgeObject)
        .options(
            selectinload(ObjectVersion.variants),
            selectinload(ObjectVersion.source_document),
            selectinload(ObjectVersion.knowledge_object),
        )
        .where(
            KnowledgeObject.tenant_id == tenant_id,
            ObjectVersion.state == VersionState.PUBLISHED,
            ObjectVersion.withdrawn_at.is_(None),
            ObjectVersion.effective_from <= now,
            or_(ObjectVersion.effective_to.is_(None), ObjectVersion.effective_to > now),
        )
    ).all()
    return list(rows)


def _matches_specific(values: list[str], requested: str | None) -> bool:
    """Screen-specific knowledge applies only when that screen is requested."""
    return requested in values if values else True


def _matches_situation(values: list[str], requested: str | None) -> bool:
    """Situation-specific knowledge needs that situation; a reported situation is never
    answered with general task guidance, because the general steps may not apply."""
    if requested is None:
        return not values
    return requested in values


def _decide(
    req: C1ContextRequest, principal: Principal, versions: list[ObjectVersion]
) -> _Decision:
    if req.tenant_id != principal.tenant_id:
        return _Decision(Outcome.NOT_PERMITTED, reason="tenant_mismatch")
    if not req.task_id and not req.query:
        return _Decision(Outcome.NEED_CONTEXT, required_context=["task_id"], reason="missing_task")

    role = principal.work_role
    by_task = [
        v
        for v in versions
        if req.task_id is None or req.task_id in v.applicability.get("task_ids", [])
    ]

    role_ok: list[ObjectVersion] = []
    restricted_refused = False
    for v in by_task:
        if role and role in v.applicability.get("roles", []):
            role_ok.append(v)
        elif v.distribution_class != DistributionClass.GENERAL:
            restricted_refused = True

    applicable: list[ObjectVersion] = []
    missing: set[str] = set()
    situation_uncovered = False
    for v in role_ok:
        app = v.applicability
        assets, models = app.get("asset_ids", []), app.get("equipment_models", [])
        if assets or models:
            if req.asset_id is None and req.equipment_model is None:
                missing.add("asset_id")
                continue
            if req.asset_id not in assets and req.equipment_model not in models:
                continue
        states = app.get("workflow_states", [])
        if states:
            if req.workflow_state is None:
                missing.add("workflow_state")
                continue
            if req.workflow_state not in states:
                continue
        free_text_search = req.query is not None and req.situation_code is None
        if not free_text_search and not _matches_situation(
            app.get("situation_codes", []), req.situation_code
        ):
            if req.situation_code and not app.get("situation_codes"):
                situation_uncovered = True
            continue
        if not _matches_specific(app.get("screen_ids", []), req.screen_id):
            continue
        applicable.append(v)

    # Prefer knowledge written for the exact screen over general task knowledge.
    specific = [
        v
        for v in applicable
        if req.screen_id and req.screen_id in v.applicability.get("screen_ids", [])
    ]
    if specific:
        applicable = specific

    if not applicable:
        if missing:
            return _Decision(
                Outcome.NEED_CONTEXT, required_context=sorted(missing), reason="missing_context"
            )
        if restricted_refused and not role_ok:
            return _Decision(Outcome.NOT_PERMITTED, reason="role_not_permitted")
        if situation_uncovered:
            return _Decision(Outcome.ABSTAIN, reason="situation_not_covered")
        return _Decision(Outcome.ABSTAIN, reason="no_applicable_object")

    in_language = [(v, v.variant(req.language)) for v in applicable]
    in_language = [
        (v, var) for v, var in in_language if var is not None and var.state == VariantState.APPROVED
    ]
    if not in_language:
        return _Decision(Outcome.ABSTAIN, reason="language_not_approved")

    if req.query:
        candidates = []
        for v, var in in_language:
            texts = {var.language: " ".join([var.title] + [b["text"] for b in var.blocks])}
            src = v.source_variant
            if src is not None and src.language != var.language:
                texts[src.language] = " ".join([src.title] + [b["text"] for b in src.blocks])
            candidates.append(retrieval.Candidate(key=v.id, texts=texts))
        ranked = retrieval.rank(req.query, candidates)
        threshold = get_settings().retrieval_min_score
        if not ranked or ranked[0].score < threshold:
            return _Decision(
                Outcome.ABSTAIN,
                reason="no_confident_match",
                score=ranked[0].score if ranked else 0.0,
            )
        if (
            len(ranked) > 1
            and ranked[1].score >= threshold
            and ranked[0].score - ranked[1].score < AMBIGUITY_MARGIN
        ):
            return _Decision(
                Outcome.NEED_CONTEXT,
                required_context=_distinguishing(in_language),
                reason="ambiguous_match",
                score=ranked[0].score,
            )
        chosen = next(pair for pair in in_language if pair[0].id == ranked[0].key)
        return _Decision(
            Outcome.ANSWER, version=chosen[0], variant=chosen[1], score=ranked[0].score
        )

    if len(in_language) > 1:
        return _Decision(
            Outcome.NEED_CONTEXT,
            required_context=_distinguishing(in_language),
            reason="several_objects_apply",
        )
    version, variant = in_language[0]
    return _Decision(Outcome.ANSWER, version=version, variant=variant)


def _distinguishing(pairs: list[tuple[ObjectVersion, LanguageVariant]]) -> list[str]:
    fields = {
        "situation_codes": "situation_code",
        "screen_ids": "screen_id",
        "asset_ids": "asset_id",
        "workflow_states": "workflow_state",
    }
    needed = [
        c1
        for key, c1 in fields.items()
        if len({tuple(v.applicability.get(key, [])) for v, _ in pairs}) > 1
    ]
    return needed or ["query"]


def _media_refs(db: Session, version: ObjectVersion, variant: LanguageVariant) -> list[MediaRef]:
    rows = db.scalars(
        select(MediaAsset)
        .where(
            MediaAsset.version_id == version.id,
            MediaAsset.state == MediaState.APPROVED,
            MediaAsset.stale.is_(False),
            MediaAsset.object_version_hash == version.content_hash,
            or_(
                MediaAsset.language_variant_id == variant.id,
                MediaAsset.language_variant_id.is_(None),
            ),
        )
        .order_by(MediaAsset.created_at)
    ).all()
    return [
        MediaRef(
            media_id=m.id,
            type=m.media_type.value,
            title=m.title,
            rendition_uri=f"/api/media/{m.id}/file",
            object_version_hash=m.object_version_hash,
        )
        for m in rows
    ]


def _citation(version: ObjectVersion, variant: LanguageVariant) -> SourceCitation:
    source = version.source_document
    spans = [
        b.get("source_span")
        for b in (version.source_variant or variant).blocks
        if b.get("source_span")
    ]
    first = spans[0] if spans else None
    if source is None:
        return SourceCitation(
            source_document_id="manual",
            document_key=version.knowledge_object.object_key,
            title=variant.title,
            revision=version.version,
            section=None,
            span_start=None,
            span_end=None,
        )
    return SourceCitation(
        source_document_id=source.id,
        document_key=source.document_key,
        title=source.title,
        revision=source.revision,
        section=first.get("section") if first else None,
        span_start=min(s["start"] for s in spans) if spans else None,
        span_end=max(s["end"] for s in spans) if spans else None,
    )


_EVENT_FOR = {
    Outcome.ANSWER: "knowledge.viewed",
    Outcome.ABSTAIN: "knowledge.abstained",
    Outcome.NEED_CONTEXT: "knowledge.need_context",
    Outcome.NOT_PERMITTED: "knowledge.not_permitted",
}


def build_event(
    principal: Principal,
    req: C1ContextRequest,
    response: C2KnowledgeResponse,
    *,
    occurred_at: datetime | None = None,
) -> AnalyticsEvent:
    """The C5 event the server records for one answered request."""
    return AnalyticsEvent(
        event_id=f"srv-{uuid.uuid4().hex}",
        event_name=_EVENT_FOR[response.outcome],
        schema_version=CONTRACT_VERSION,
        tenant_id=principal.tenant_id,
        actor=pseudonym(principal.user_id),
        occurred_at=occurred_at or utcnow(),
        context={
            k: v
            for k, v in {
                "request_id": req.request_id,
                "task_id": req.task_id,
                "asset_id": req.asset_id,
                "situation_code": req.situation_code,
                "screen_id": req.screen_id,
                "workflow_state": req.workflow_state,
                "role": principal.work_role,
                "reason": response.reason,
                "query_mode": "free_text" if req.query else "context_key",
            }.items()
            if v is not None
        },
        task_id=req.task_id,
        detail=response.reason,
        object_id=response.object_id,
        object_version=response.object_version,
        language=req.language,
        outcome=response.outcome.value,
        channel=req.host_app_id[:32],
        synthetic=get_settings().synthetic_mode,
    )


def resolve(
    db: Session, principal: Principal, req: C1ContextRequest, *, record: bool = True
) -> C2KnowledgeResponse:
    if req.contract_version != CONTRACT_VERSION:
        raise ContractVersionError(
            f"Unsupported contract_version '{req.contract_version}'; expected {CONTRACT_VERSION}"
        )
    decision = _decide(req, principal, eligible_versions(db, principal.tenant_id))

    if decision.outcome is Outcome.ANSWER:
        version, variant = decision.version, decision.variant
        assert version is not None and variant is not None
        response = C2KnowledgeResponse(
            request_id=req.request_id,
            outcome=Outcome.ANSWER,
            object_id=version.object_id,
            object_version=version.version,
            language_version_id=variant.id,
            risk_class=version.effective_risk.value,
            title=variant.title,
            content=[
                ContentBlock(id=b["id"], type=b["type"], order=b["order"], text=b["text"])
                for b in sorted(variant.blocks, key=lambda b: b["order"])
            ],
            source_citation=_citation(version, variant),
            effective_from=version.effective_from,
            effective_to=version.effective_to,
            media_refs=_media_refs(db, version, variant),
            escalation_route=version.applicability.get("escalation_route"),
        )
    else:
        response = C2KnowledgeResponse(
            request_id=req.request_id,
            outcome=decision.outcome,
            required_context=decision.required_context or None,
            reason=decision.reason,
        )
    if record:
        db.add(build_event(principal, req, response))
    return response
