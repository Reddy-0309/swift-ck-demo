"""Knowledge governance: source intake, draft creation, review, publication,
translation approval, withdrawal, supersession and source revision.

All state changes go through this module so the rules in the documents are enforced
in one place and each change writes an audit entry.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePath
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import Conflict, Forbidden, InvalidState, NotFound, ValidationFailed
from app.core.security import Capability, Principal
from app.models import (
    BlockType,
    DistributionClass,
    KnowledgeObject,
    LanguageVariant,
    MediaAsset,
    ObjectVersion,
    RiskClass,
    SourceDocument,
    SourceStatus,
    VariantState,
    VersionState,
    utcnow,
)
from app.services import ingestion, storage
from app.services.common import audit, canonical_hash
from app.services.extraction import ExtractionError, Extractor
from app.services.indic import missing_protected_terms

APPLICABILITY_KEYS = (
    "roles",
    "task_ids",
    "asset_ids",
    "equipment_models",
    "situation_codes",
    "workflow_states",
    "screen_ids",
)
_VALID_BLOCK_TYPES = {t.value for t in BlockType}
_SLUG = re.compile(r"[^a-z0-9]+")


def block_snapshot(blocks: list[dict[str, Any]]) -> list[dict[str, str]]:
    """What the draft looked like before review; used to count SME corrections."""
    return [{"id": b["id"], "type": b["type"], "text": b["text"]} for b in blocks]


def require(principal: Principal, capability: Capability) -> None:
    if not principal.can(capability):
        raise Forbidden(f"Missing capability '{capability.value}'")


def slugify(value: str) -> str:
    return _SLUG.sub("-", value.lower()).strip("-")[:80] or "item"


def clean_applicability(raw: dict[str, Any] | None) -> dict[str, list[str]]:
    raw = raw or {}
    unknown = set(raw) - set(APPLICABILITY_KEYS) - {"escalation_route"}
    if unknown:
        raise ValidationFailed(f"Unknown applicability fields: {sorted(unknown)}")
    cleaned: dict[str, Any] = {}
    for key in APPLICABILITY_KEYS:
        values = raw.get(key) or []
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValidationFailed(f"Applicability '{key}' must be a list of strings")
        cleaned[key] = sorted({v.strip() for v in values if v.strip()})
    route = raw.get("escalation_route")
    if route is not None:
        if not isinstance(route, str):
            raise ValidationFailed("escalation_route must be a string")
        cleaned["escalation_route"] = route.strip() or None
    return cleaned


# ============================================================================ sources


def upload_source(
    db: Session,
    principal: Principal,
    *,
    filename: str,
    data: bytes,
    rights_cleared: bool,
    rights_note: str,
    synthetic: bool,
    document_key: str | None = None,
    title: str | None = None,
    language: str = "en",
) -> SourceDocument:
    """Ingest a source. Uploading an existing ``document_key`` registers a new revision."""
    require(principal, Capability.SOURCE_UPLOAD)
    if not rights_cleared:
        raise ValidationFailed(
            "Only synthetic or rights-cleared material may be ingested (data rule D-02)",
            code="rights_not_cleared",
        )
    media_type = ingestion.media_type_for(filename)
    parsed = ingestion.parse(filename, data, language)
    if parsed.ocr:
        parsed.metadata["ocr"] = parsed.ocr
    key = slugify(
        document_key or str(parsed.metadata.get("document_key") or PurePath(filename).stem)
    )

    previous = db.scalar(
        select(SourceDocument)
        .where(
            SourceDocument.tenant_id == principal.tenant_id,
            SourceDocument.document_key == key,
            SourceDocument.status == SourceStatus.ACTIVE,
        )
        .order_by(SourceDocument.revision.desc())
    )
    rel_path, digest = storage.save_bytes(
        principal.tenant_id, "sources", data, PurePath(filename).suffix
    )
    if previous and previous.sha256 == digest:
        raise Conflict("This exact file is already the active revision", code="duplicate_source")

    last_revision = db.scalar(
        select(func.max(SourceDocument.revision)).where(
            SourceDocument.tenant_id == principal.tenant_id, SourceDocument.document_key == key
        )
    )
    source = SourceDocument(
        tenant_id=principal.tenant_id,
        document_key=key,
        revision=(last_revision or 0) + 1,
        title=title or str(parsed.metadata.get("title") or PurePath(filename).stem),
        filename=PurePath(filename).name,
        media_type=media_type,
        sha256=digest,
        size_bytes=len(data),
        storage_path=rel_path,
        language=str(parsed.metadata.get("language") or language)[:8],
        rights_cleared=rights_cleared,
        rights_note=rights_note,
        synthetic=synthetic,
        text=parsed.text,
        sections=parsed.sections,
        metadata_fields=parsed.metadata,
        uploaded_by=principal.user_id,
    )
    db.add(source)
    db.flush()
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="source.uploaded",
        entity_type="source",
        entity_id=source.id,
        document_key=key,
        revision=source.revision,
        sha256=digest,
    )
    if previous:
        _supersede_source(db, principal, previous, source)
    return source


def _supersede_source(
    db: Session, principal: Principal, old: SourceDocument, new: SourceDocument
) -> None:
    """A new source hash suspends dependent published knowledge and marks media stale."""
    old.status = SourceStatus.SUPERSEDED
    old.superseded_by_id = new.id
    dependents = db.scalars(
        select(ObjectVersion).where(
            ObjectVersion.source_document_id == old.id,
            ObjectVersion.state.in_(
                [VersionState.PUBLISHED, VersionState.DRAFT, VersionState.IN_REVIEW]
            ),
        )
    ).all()
    for version in dependents:
        if version.state == VersionState.PUBLISHED:
            version.state = VersionState.SUSPENDED
            version.state_reason = (
                f"Source revised to revision {new.revision}; SME re-review required"
            )
            _mark_media_stale(db, version, "source document revised")
        else:
            version.state_reason = "Source revised; re-extract or rebase before approval"
        audit(
            db,
            actor=principal,
            tenant_id=principal.tenant_id,
            action="version.suspended",
            entity_type="version",
            entity_id=version.id,
            reason="source_revised",
            new_source_id=new.id,
        )
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="source.superseded",
        entity_type="source",
        entity_id=old.id,
        superseded_by=new.id,
        dependent_versions=len(dependents),
    )


def get_source(db: Session, tenant_id: str, source_id: str) -> SourceDocument:
    source = db.get(SourceDocument, source_id)
    if not source or source.tenant_id != tenant_id:
        raise NotFound("Source not found")
    return source


# ============================================================================ drafts


@dataclass
class ExtractionReport:
    method: str
    created_versions: list[ObjectVersion] = field(default_factory=list)
    rejected_blocks: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


def _locate(text: str, quote: str, used: set[tuple[int, int]]) -> tuple[int, int] | None:
    start = text.find(quote)
    while start != -1:
        span = (start, start + len(quote))
        if span not in used:
            return span
        start = text.find(quote, start + 1)
    return None


def _span_record(source: SourceDocument, start: int, end: int) -> dict[str, Any]:
    section = ingestion.section_for(source.sections, start)
    return {
        "start": start,
        "end": end,
        "section_id": section["id"] if section else None,
        "section": section["heading"] if section else None,
        "quote": source.text[start:end],
    }


def _next_version_number(db: Session, obj: KnowledgeObject) -> int:
    current = db.scalar(
        select(func.max(ObjectVersion.version)).where(ObjectVersion.object_id == obj.id)
    )
    return (current or 0) + 1


def _open_draft_exists(db: Session, obj: KnowledgeObject) -> bool:
    return bool(
        db.scalar(
            select(func.count())
            .select_from(ObjectVersion)
            .where(
                ObjectVersion.object_id == obj.id,
                ObjectVersion.state.in_([VersionState.DRAFT, VersionState.IN_REVIEW]),
            )
        )
    )


def extract_drafts(
    db: Session, principal: Principal, source: SourceDocument, extractor: Extractor
) -> ExtractionReport:
    """Run an extraction adapter and store its output as draft versions only."""
    require(principal, Capability.DRAFT_EDIT)
    if source.status != SourceStatus.ACTIVE:
        raise InvalidState("Only the active source revision can be extracted")
    report = ExtractionReport(method=extractor.name)
    parsed = ingestion.ParsedSource(
        text=source.text, sections=source.sections, metadata=source.metadata_fields
    )
    try:
        output = extractor.extract(parsed)
    except ExtractionError as exc:
        report.error = str(exc)
        audit(
            db,
            actor=principal,
            tenant_id=principal.tenant_id,
            action="extraction.rejected",
            entity_type="source",
            entity_id=source.id,
            method=extractor.name,
            error=str(exc),
        )
        return report

    read_by_ocr = bool(source.metadata_fields.get("ocr"))
    used: set[tuple[int, int]] = set()
    for extracted in output.objects:
        blocks: list[dict[str, Any]] = []
        for order, block in enumerate(extracted.blocks):
            span = _locate(source.text, block.source_quote, used)
            if span is None or block.text not in source.text[span[0] : span[1]]:
                report.rejected_blocks.append(
                    {
                        "object": extracted.title,
                        "type": block.type,
                        "reason": "quote_not_in_source",
                        "text": block.text[:200],
                    }
                )
                continue
            used.add(span)
            uncertain, note = block.uncertain, block.uncertainty_note
            if read_by_ocr:
                uncertain = True
                note = "; ".join(
                    filter(None, ["read by OCR: verify against the original page", note])
                )
            blocks.append(
                {
                    "id": f"b{order + 1}",
                    "type": block.type,
                    "order": len(blocks),
                    "text": block.text,
                    "source_span": _span_record(source, *span),
                    "uncertain": uncertain,
                    "uncertainty_note": note,
                }
            )
        if not blocks:
            continue
        key = f"{source.document_key}.{slugify(extracted.section_heading)}"
        obj = db.scalar(
            select(KnowledgeObject).where(
                KnowledgeObject.tenant_id == principal.tenant_id, KnowledgeObject.object_key == key
            )
        )
        if obj is None:
            obj = KnowledgeObject(
                tenant_id=principal.tenant_id,
                object_key=key,
                title=extracted.title,
                created_by=principal.user_id,
            )
            db.add(obj)
            db.flush()
        elif _open_draft_exists(db, obj):
            report.rejected_blocks.append(
                {
                    "object": extracted.title,
                    "type": "object",
                    "reason": "open_draft_exists",
                    "text": key,
                }
            )
            continue
        applicability = clean_applicability(
            {
                "roles": extracted.roles,
                "task_ids": extracted.task_ids,
                "asset_ids": extracted.asset_ids,
                "equipment_models": extracted.equipment_models,
                "situation_codes": extracted.situation_codes,
                "workflow_states": extracted.workflow_states,
                "escalation_route": extracted.escalation_route,
            }
        )
        version = ObjectVersion(
            object_id=obj.id,
            version=_next_version_number(db, obj),
            state=VersionState.DRAFT,
            applicability=applicability,
            source_document_id=source.id,
            source_hash=source.sha256,
            extraction_method=extractor.name,
            author_id=principal.user_id,
            change_reason=f"Extracted from {source.document_key} r{source.revision}",
        )
        db.add(version)
        db.flush()
        db.add(
            LanguageVariant(
                version_id=version.id,
                language=source.language,
                is_source=True,
                title=extracted.title,
                blocks=blocks,
                drafted_by=principal.user_id,
            )
        )
        db.flush()
        db.refresh(version)
        report.created_versions.append(version)
        audit(
            db,
            actor=principal,
            tenant_id=principal.tenant_id,
            action="version.drafted",
            entity_type="version",
            entity_id=version.id,
            object_key=key,
            method=extractor.name,
            blocks=len(blocks),
            uncertain=sum(1 for b in blocks if b["uncertain"]),
            snapshot=block_snapshot(blocks),
        )
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="extraction.completed",
        entity_type="source",
        entity_id=source.id,
        method=extractor.name,
        drafts=len(report.created_versions),
        rejected=len(report.rejected_blocks),
    )
    return report


def create_manual_draft(
    db: Session,
    principal: Principal,
    *,
    object_key: str,
    title: str,
    language: str,
    blocks: list[dict[str, Any]],
    applicability: dict[str, Any],
    source: SourceDocument | None,
) -> ObjectVersion:
    """Manually prepared draft through the identical review path (B1 fallback)."""
    require(principal, Capability.DRAFT_EDIT)
    key = slugify(object_key)
    obj = db.scalar(
        select(KnowledgeObject).where(
            KnowledgeObject.tenant_id == principal.tenant_id, KnowledgeObject.object_key == key
        )
    )
    if obj is None:
        obj = KnowledgeObject(
            tenant_id=principal.tenant_id, object_key=key, title=title, created_by=principal.user_id
        )
        db.add(obj)
        db.flush()
    elif _open_draft_exists(db, obj):
        raise Conflict("This object already has an open draft")
    if source is not None and source.status != SourceStatus.ACTIVE:
        raise InvalidState("Drafts can only cite the active source revision")
    version = ObjectVersion(
        object_id=obj.id,
        version=_next_version_number(db, obj),
        state=VersionState.DRAFT,
        applicability=clean_applicability(applicability),
        source_document_id=source.id if source else None,
        source_hash=source.sha256 if source else None,
        extraction_method="manual",
        author_id=principal.user_id,
        change_reason="Manual draft",
    )
    db.add(version)
    db.flush()
    db.add(
        LanguageVariant(
            version_id=version.id,
            language=language,
            is_source=True,
            title=title,
            blocks=_validate_blocks(blocks, source),
            drafted_by=principal.user_id,
        )
    )
    db.flush()
    db.refresh(version)
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="version.drafted",
        entity_type="version",
        entity_id=version.id,
        object_key=key,
        method="manual",
        snapshot=block_snapshot(version.source_variant.blocks if version.source_variant else []),
    )
    return version


def new_version_from(db: Session, principal: Principal, base: ObjectVersion) -> ObjectVersion:
    """Start a new draft from an existing version, rebased on the active source revision."""
    require(principal, Capability.DRAFT_EDIT)
    obj = base.knowledge_object
    if _open_draft_exists(db, obj):
        raise Conflict("This object already has an open draft")
    source = base.source_document
    if source is not None and source.status != SourceStatus.ACTIVE:
        source = (
            db.get(SourceDocument, source.superseded_by_id) if source.superseded_by_id else None
        )
        while source is not None and source.status != SourceStatus.ACTIVE:
            source = (
                db.get(SourceDocument, source.superseded_by_id) if source.superseded_by_id else None
            )
    src_variant = base.source_variant
    if src_variant is None:
        raise InvalidState("Base version has no source-language content")
    blocks = [dict(b) for b in src_variant.blocks]
    for block in blocks:
        span = block.get("source_span")
        if source is not None and span:
            located = _locate(source.text, span["quote"], set())
            if located:
                block["source_span"] = _span_record(source, *located)
            else:
                block["source_span"] = None
                block["uncertain"] = True
                block["uncertainty_note"] = "quoted text not found in revised source"
    version = ObjectVersion(
        object_id=obj.id,
        version=_next_version_number(db, obj),
        state=VersionState.DRAFT,
        applicability={
            k: list(v) if isinstance(v, list) else v for k, v in base.applicability.items()
        },
        risk_class=base.risk_class,
        distribution_class=base.distribution_class,
        source_document_id=source.id if source else None,
        source_hash=source.sha256 if source else None,
        extraction_method=f"rebase:v{base.version}",
        author_id=principal.user_id,
        change_reason=f"New draft from v{base.version}",
    )
    db.add(version)
    db.flush()
    db.add(
        LanguageVariant(
            version_id=version.id,
            language=src_variant.language,
            is_source=True,
            title=src_variant.title,
            blocks=blocks,
            drafted_by=principal.user_id,
        )
    )
    db.flush()
    db.refresh(version)
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="version.drafted",
        entity_type="version",
        entity_id=version.id,
        object_key=obj.object_key,
        method=version.extraction_method,
        snapshot=block_snapshot(blocks),
    )
    return version


def _validate_blocks(
    blocks: list[dict[str, Any]], source: SourceDocument | None
) -> list[dict[str, Any]]:
    if not blocks:
        raise ValidationFailed("At least one content block is required")
    seen: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    for order, raw in enumerate(blocks):
        btype = raw.get("type")
        text = (raw.get("text") or "").strip()
        if btype not in _VALID_BLOCK_TYPES:
            raise ValidationFailed(f"Invalid block type '{btype}'")
        if not text:
            raise ValidationFailed("Block text cannot be empty")
        block_id = str(raw.get("id") or f"b{uuid.uuid4().hex[:8]}")
        if block_id in seen:
            raise ValidationFailed(f"Duplicate block id '{block_id}'")
        seen.add(block_id)
        span = raw.get("source_span")
        quote = raw.get("source_quote")
        if source is not None:
            if quote and not span:
                located = _locate(source.text, quote, set())
                if not located:
                    raise ValidationFailed(f"Quoted text for block '{block_id}' is not in source")
                span = _span_record(source, *located)
            elif span:
                start, end = int(span.get("start", -1)), int(span.get("end", -1))
                if not (0 <= start < end <= len(source.text)):
                    raise ValidationFailed(f"Invalid source span for block '{block_id}'")
                span = _span_record(source, start, end)
        cleaned.append(
            {
                "id": block_id,
                "type": btype,
                "order": order,
                "text": text,
                "source_span": span,
                "uncertain": bool(raw.get("uncertain", False)),
                "uncertainty_note": str(raw.get("uncertainty_note") or ""),
            }
        )
    return cleaned


def update_draft(
    db: Session,
    principal: Principal,
    version: ObjectVersion,
    *,
    title: str | None = None,
    blocks: list[dict[str, Any]] | None = None,
    applicability: dict[str, Any] | None = None,
) -> ObjectVersion:
    require(principal, Capability.DRAFT_EDIT)
    if version.state not in (VersionState.DRAFT, VersionState.IN_REVIEW):
        raise InvalidState("Only draft or in-review versions can be edited")
    if version.state == VersionState.IN_REVIEW and not principal.can(Capability.VERSION_REVIEW):
        raise Forbidden("Only a reviewer can correct a version under review")
    variant = version.source_variant
    if variant is None:
        raise InvalidState("Version has no source-language content")
    changes: dict[str, Any] = {}
    if title is not None and title.strip() and title.strip() != variant.title:
        variant.title = title.strip()
        changes["title"] = True
    if blocks is not None:
        new_blocks = _validate_blocks(blocks, version.source_document)
        changes["blocks_before"] = len(variant.blocks)
        changes["blocks_after"] = len(new_blocks)
        variant.blocks = new_blocks
    if applicability is not None:
        version.applicability = clean_applicability(applicability)
        changes["applicability"] = version.applicability
    if changes:
        audit(
            db,
            actor=principal,
            tenant_id=principal.tenant_id,
            action="version.edited",
            entity_type="version",
            entity_id=version.id,
            state=version.state.value,
            **changes,
        )
    return version


def delete_draft(db: Session, principal: Principal, version: ObjectVersion) -> None:
    require(principal, Capability.DRAFT_EDIT)
    if version.state != VersionState.DRAFT:
        raise InvalidState("Only drafts can be discarded")
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="version.discarded",
        entity_type="version",
        entity_id=version.id,
    )
    db.delete(version)


# ============================================================================ review


def submit_for_review(db: Session, principal: Principal, version: ObjectVersion) -> ObjectVersion:
    require(principal, Capability.DRAFT_EDIT)
    if version.state != VersionState.DRAFT:
        raise InvalidState("Only drafts can be submitted")
    if not version.source_variant or not version.source_variant.blocks:
        raise ValidationFailed("Draft has no content")
    version.state = VersionState.IN_REVIEW
    version.submitted_at = utcnow()
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="version.submitted",
        entity_type="version",
        entity_id=version.id,
    )
    return version


def reject_version(
    db: Session, principal: Principal, version: ObjectVersion, reason: str
) -> ObjectVersion:
    require(principal, Capability.VERSION_REVIEW)
    if version.state != VersionState.IN_REVIEW:
        raise InvalidState("Only versions under review can be returned")
    if not reason.strip():
        raise ValidationFailed("A reason is required")
    version.state = VersionState.DRAFT
    version.state_reason = reason.strip()
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="version.returned",
        entity_type="version",
        entity_id=version.id,
        reason=reason.strip(),
    )
    return version


def version_content_hash(version: ObjectVersion) -> str:
    variant = version.source_variant
    return canonical_hash(
        {
            "object_id": version.object_id,
            "version": version.version,
            "applicability": version.applicability,
            "risk_class": version.risk_class.value if version.risk_class else None,
            "distribution_class": version.distribution_class.value
            if version.distribution_class
            else None,
            "source_hash": version.source_hash,
            "language": variant.language if variant else None,
            "title": variant.title if variant else None,
            "blocks": [
                {k: b[k] for k in ("id", "type", "order", "text")}
                for b in (variant.blocks if variant else [])
            ],
        }
    )


def variant_content_hash(variant: LanguageVariant) -> str:
    return canonical_hash(
        {
            "version_id": variant.version_id,
            "language": variant.language,
            "title": variant.title,
            "blocks": [{k: b[k] for k in ("id", "type", "order", "text")} for b in variant.blocks],
        }
    )


def approve_and_publish(
    db: Session,
    principal: Principal,
    version: ObjectVersion,
    *,
    risk_class: RiskClass | None,
    distribution_class: DistributionClass,
    effective_from: datetime | None = None,
    effective_to: datetime | None = None,
    note: str = "",
) -> ObjectVersion:
    """Named SME approval and immutable publication in one audited step."""
    require(principal, Capability.VERSION_REVIEW)
    if version.state != VersionState.IN_REVIEW:
        raise InvalidState("Only versions under review can be approved")
    if principal.user_id == version.author_id:
        raise Forbidden("An author cannot approve their own object", code="self_approval")
    variant = version.source_variant
    if variant is None or not variant.blocks:
        raise ValidationFailed("Version has no source-language content")
    if principal.user_id == variant.drafted_by:
        raise Forbidden("The drafter of this content cannot approve it", code="self_approval")
    if not version.applicability.get("task_ids") or not version.applicability.get("roles"):
        raise ValidationFailed("Applicability needs at least one task and one role")
    unresolved = [b["id"] for b in variant.blocks if b.get("uncertain")]
    if unresolved:
        raise ValidationFailed(
            "Resolve flagged uncertain blocks before approval", details={"blocks": unresolved}
        )
    if version.source_document_id:
        source = version.source_document
        if source is None or source.status != SourceStatus.ACTIVE:
            raise InvalidState("The cited source is no longer the active revision")
        if source.sha256 != version.source_hash:
            raise InvalidState("Source hash mismatch")
        missing = [b["id"] for b in variant.blocks if not b.get("source_span")]
        if missing:
            raise ValidationFailed(
                "Every block must link to a source span", details={"blocks": missing}
            )
    now = utcnow()
    start = effective_from or now
    if effective_to is not None and effective_to <= start:
        raise ValidationFailed("effective_to must be after effective_from")

    version.risk_class = risk_class
    version.distribution_class = distribution_class
    version.approver_id = principal.user_id
    version.approved_at = now
    version.effective_from = start
    version.effective_to = effective_to
    version.content_hash = version_content_hash(version)
    version.state = VersionState.PUBLISHED
    version.published_at = now
    version.state_reason = note

    variant.content_hash = variant_content_hash(variant)
    variant.reviewer_id = principal.user_id
    variant.reviewed_at = now
    variant.approved_at = now
    variant.state = VariantState.APPROVED

    previous = db.scalars(
        select(ObjectVersion).where(
            ObjectVersion.object_id == version.object_id,
            ObjectVersion.id != version.id,
            ObjectVersion.state.in_([VersionState.PUBLISHED, VersionState.SUSPENDED]),
        )
    ).all()
    for old in previous:
        old.state = VersionState.SUPERSEDED
        old.superseded_by_id = version.id
        old.state_reason = f"Superseded by v{version.version}"
        _mark_media_stale(db, old, f"superseded by v{version.version}")
        audit(
            db,
            actor=principal,
            tenant_id=principal.tenant_id,
            action="version.superseded",
            entity_type="version",
            entity_id=old.id,
            superseded_by=version.id,
        )
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="version.published",
        entity_type="version",
        entity_id=version.id,
        risk_class=risk_class.value if risk_class else None,
        effective_risk=version.effective_risk.value,
        distribution_class=distribution_class.value,
        content_hash=version.content_hash,
        review_seconds=int((now - version.submitted_at).total_seconds())
        if version.submitted_at
        else None,
    )
    return version


def withdraw_version(
    db: Session, principal: Principal, version: ObjectVersion, reason: str
) -> ObjectVersion:
    require(principal, Capability.VERSION_REVIEW)
    if version.state not in (VersionState.PUBLISHED, VersionState.SUSPENDED):
        raise InvalidState("Only published or suspended versions can be withdrawn")
    if not reason.strip():
        raise ValidationFailed("A withdrawal reason is required")
    now = utcnow()
    version.state = VersionState.WITHDRAWN
    version.withdrawn_at = now
    version.withdrawn_by = principal.user_id
    version.state_reason = reason.strip()
    for variant in version.variants:
        if variant.state == VariantState.APPROVED:
            variant.state = VariantState.WITHDRAWN
            variant.withdrawn_at = now
    _mark_media_stale(db, version, "version withdrawn")
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="version.withdrawn",
        entity_type="version",
        entity_id=version.id,
        reason=reason.strip(),
    )
    return version


def _mark_media_stale(db: Session, version: ObjectVersion, reason: str) -> None:
    for media in db.scalars(select(MediaAsset).where(MediaAsset.version_id == version.id)).all():
        if not media.stale:
            media.stale = True
            media.stale_reason = reason


# ============================================================================ languages


def upsert_translation(
    db: Session,
    principal: Principal,
    version: ObjectVersion,
    *,
    language: str,
    title: str,
    blocks: list[dict[str, Any]],
) -> LanguageVariant:
    """Create or edit a draft translation of a published version."""
    require(principal, Capability.LANGUAGE_DRAFT)
    if version.state != VersionState.PUBLISHED:
        raise InvalidState("Only published versions can be translated")
    source = version.source_variant
    if source is None:
        raise InvalidState("Version has no source-language content")
    if language == source.language:
        raise ValidationFailed("Translation language must differ from the source language")
    by_id = {b["id"]: b for b in blocks}
    if set(by_id) != {b["id"] for b in source.blocks} or len(by_id) != len(blocks):
        raise ValidationFailed("Translation must provide exactly one block per source block")
    if not title.strip():
        raise ValidationFailed("Title is required")
    translated: list[dict[str, Any]] = []
    problems: dict[str, list[str]] = {}
    for src in source.blocks:
        text = str(by_id[src["id"]].get("text") or "").strip()
        if not text:
            raise ValidationFailed(f"Block '{src['id']}' has no translated text")
        missing = missing_protected_terms(src["text"], text)
        if missing:
            problems[src["id"]] = missing
        translated.append(
            {
                "id": src["id"],
                "type": src["type"],
                "order": src["order"],
                "text": text,
                "source_block_hash": canonical_hash(src["text"]),
            }
        )
    if problems:
        raise ValidationFailed(
            "Protected codes, units or numbers were altered",
            code="protected_terms",
            details={"blocks": problems},
        )

    variant = version.variant(language)
    if variant is None:
        variant = LanguageVariant(
            version_id=version.id,
            language=language,
            is_source=False,
            title=title.strip(),
            blocks=translated,
            drafted_by=principal.user_id,
        )
        version.variants.append(variant)
        action = "translation.drafted"
    else:
        if variant.state != VariantState.DRAFT:
            raise InvalidState("Approved or withdrawn translations cannot be edited")
        variant.title = title.strip()
        variant.blocks = translated
        variant.drafted_by = principal.user_id
        variant.drafted_at = utcnow()
        variant.reviewer_id = None
        variant.reviewed_at = None
        variant.hazard_checker_id = None
        variant.hazard_checked_at = None
        action = "translation.edited"
    db.flush()
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action=action,
        entity_type="variant",
        entity_id=variant.id,
        version_id=version.id,
        language=language,
    )
    return variant


def hazard_check_required(variant: LanguageVariant) -> bool:
    return variant.has_hazard_text or variant.object_version.effective_risk == RiskClass.HIGH


def _maybe_complete_variant(db: Session, principal: Principal, variant: LanguageVariant) -> None:
    if variant.reviewer_id is None:
        return
    if hazard_check_required(variant) and variant.hazard_checker_id is None:
        return
    now = utcnow()
    variant.content_hash = variant_content_hash(variant)
    variant.approved_at = now
    variant.state = VariantState.APPROVED
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="translation.approved",
        entity_type="variant",
        entity_id=variant.id,
        language=variant.language,
        content_hash=variant.content_hash,
        review_seconds=int((now - variant.drafted_at).total_seconds()),
    )


def _check_variant_reviewable(variant: LanguageVariant) -> None:
    if variant.is_source:
        raise InvalidState("Source-language content is approved with the version")
    if variant.state != VariantState.DRAFT:
        raise InvalidState("Translation is not awaiting review")
    if variant.object_version.state != VersionState.PUBLISHED:
        raise InvalidState("The version is no longer published")


def bilingual_approve(
    db: Session, principal: Principal, variant: LanguageVariant, note: str = ""
) -> LanguageVariant:
    require(principal, Capability.LANGUAGE_APPROVE)
    _check_variant_reviewable(variant)
    if principal.user_id == variant.drafted_by:
        raise Forbidden("The translator cannot approve their own translation", code="self_approval")
    if principal.user_id == variant.hazard_checker_id:
        raise Forbidden("Bilingual review and hazard check need different people")
    variant.reviewer_id = principal.user_id
    variant.reviewed_at = utcnow()
    variant.review_notes = note
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="translation.reviewed",
        entity_type="variant",
        entity_id=variant.id,
        language=variant.language,
    )
    _maybe_complete_variant(db, principal, variant)
    return variant


def hazard_check(
    db: Session, principal: Principal, variant: LanguageVariant, note: str = ""
) -> LanguageVariant:
    """Independent second check of hazard, prohibition and escalation text."""
    require(principal, Capability.HAZARD_CHECK)
    _check_variant_reviewable(variant)
    if principal.user_id in (variant.drafted_by, variant.reviewer_id):
        raise Forbidden("The hazard check must be independent of translator and reviewer")
    variant.hazard_checker_id = principal.user_id
    variant.hazard_checked_at = utcnow()
    if note:
        variant.review_notes = (variant.review_notes + "\n" + note).strip()
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="translation.hazard_checked",
        entity_type="variant",
        entity_id=variant.id,
        language=variant.language,
    )
    _maybe_complete_variant(db, principal, variant)
    return variant


def withdraw_variant(
    db: Session, principal: Principal, variant: LanguageVariant, reason: str
) -> LanguageVariant:
    require(principal, Capability.VERSION_REVIEW)
    if variant.is_source:
        raise InvalidState("Withdraw the whole version to withdraw source-language content")
    if variant.state != VariantState.APPROVED:
        raise InvalidState("Only approved translations can be withdrawn")
    variant.state = VariantState.WITHDRAWN
    variant.withdrawn_at = utcnow()
    for media in db.scalars(
        select(MediaAsset).where(MediaAsset.language_variant_id == variant.id)
    ).all():
        media.stale = True
        media.stale_reason = "translation withdrawn"
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="translation.withdrawn",
        entity_type="variant",
        entity_id=variant.id,
        reason=reason,
    )
    return variant


# ============================================================================ queries


def get_version(db: Session, tenant_id: str, version_id: str) -> ObjectVersion:
    version = db.scalar(
        select(ObjectVersion)
        .options(selectinload(ObjectVersion.variants), selectinload(ObjectVersion.knowledge_object))
        .where(ObjectVersion.id == version_id)
    )
    if version is None or version.knowledge_object.tenant_id != tenant_id:
        raise NotFound("Version not found")
    return version


def get_variant(db: Session, tenant_id: str, variant_id: str) -> LanguageVariant:
    variant = db.get(LanguageVariant, variant_id)
    if variant is None or variant.object_version.knowledge_object.tenant_id != tenant_id:
        raise NotFound("Translation not found")
    return variant
