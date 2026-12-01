"""Response shaping. Kept separate from ORM models so internal fields never leak."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AuditEntry,
    KnowledgeObject,
    LanguageVariant,
    MediaAsset,
    ObjectVersion,
    SourceDocument,
    User,
)
from app.services.governance import hazard_check_required


class Names:
    """Resolves user ids to display names once per request."""

    def __init__(self, db: Session) -> None:
        self._names = {u.id: u.display_name for u in db.scalars(select(User)).all()}

    def __call__(self, user_id: str | None) -> str | None:
        return self._names.get(user_id) if user_id else None


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def source_summary(s: SourceDocument, names: Names) -> dict[str, Any]:
    return {
        "id": s.id,
        "document_key": s.document_key,
        "revision": s.revision,
        "title": s.title,
        "filename": s.filename,
        "media_type": s.media_type,
        "sha256": s.sha256,
        "size_bytes": s.size_bytes,
        "language": s.language,
        "rights_cleared": s.rights_cleared,
        "rights_note": s.rights_note,
        "synthetic": s.synthetic,
        "status": s.status.value,
        "superseded_by_id": s.superseded_by_id,
        "uploaded_by": names(s.uploaded_by),
        "uploaded_at": _iso(s.uploaded_at),
        "metadata": s.metadata_fields,
        "section_count": len(s.sections),
    }


def source_detail(s: SourceDocument, names: Names) -> dict[str, Any]:
    return {**source_summary(s, names), "text": s.text, "sections": s.sections}


def variant_view(v: LanguageVariant, names: Names) -> dict[str, Any]:
    return {
        "id": v.id,
        "language": v.language,
        "is_source": v.is_source,
        "title": v.title,
        "blocks": sorted(v.blocks, key=lambda b: b["order"]),
        "state": v.state.value,
        "content_hash": v.content_hash,
        "drafted_by": names(v.drafted_by),
        "drafted_by_id": v.drafted_by,
        "drafted_at": _iso(v.drafted_at),
        "reviewer": names(v.reviewer_id),
        "reviewer_id": v.reviewer_id,
        "reviewed_at": _iso(v.reviewed_at),
        "hazard_checker": names(v.hazard_checker_id),
        "hazard_checker_id": v.hazard_checker_id,
        "hazard_checked_at": _iso(v.hazard_checked_at),
        "hazard_check_required": hazard_check_required(v) if not v.is_source else False,
        "approved_at": _iso(v.approved_at),
        "withdrawn_at": _iso(v.withdrawn_at),
        "review_notes": v.review_notes,
    }


def version_summary(v: ObjectVersion, names: Names) -> dict[str, Any]:
    src = v.source_variant
    return {
        "id": v.id,
        "object_id": v.object_id,
        "object_key": v.knowledge_object.object_key,
        "title": src.title if src else v.knowledge_object.title,
        "version": v.version,
        "state": v.state.value,
        "risk_class": v.risk_class.value if v.risk_class else None,
        "effective_risk": v.effective_risk.value,
        "distribution_class": v.distribution_class.value if v.distribution_class else None,
        "applicability": v.applicability,
        "extraction_method": v.extraction_method,
        "author": names(v.author_id),
        "author_id": v.author_id,
        "approver": names(v.approver_id),
        "approved_at": _iso(v.approved_at),
        "published_at": _iso(v.published_at),
        "effective_from": _iso(v.effective_from),
        "effective_to": _iso(v.effective_to),
        "withdrawn_at": _iso(v.withdrawn_at),
        "state_reason": v.state_reason,
        "content_hash": v.content_hash,
        "languages": sorted({x.language: x.state.value for x in v.variants}.items()),
        "uncertain_blocks": sum(1 for b in (src.blocks if src else []) if b.get("uncertain")),
        "block_count": len(src.blocks) if src else 0,
        "created_at": _iso(v.created_at),
        "source_document_id": v.source_document_id,
    }


def version_detail(v: ObjectVersion, names: Names) -> dict[str, Any]:
    source = v.source_document
    return {
        **version_summary(v, names),
        "source": {
            "id": source.id,
            "document_key": source.document_key,
            "revision": source.revision,
            "title": source.title,
            "status": source.status.value,
            "sha256": source.sha256,
        }
        if source
        else None,
        "source_hash": v.source_hash,
        "superseded_by_id": v.superseded_by_id,
        "change_reason": v.change_reason,
        "submitted_at": _iso(v.submitted_at),
        "variants": [
            variant_view(x, names)
            for x in sorted(v.variants, key=lambda x: (not x.is_source, x.language))
        ],
        "siblings": [
            {"id": s.id, "version": s.version, "state": s.state.value}
            for s in v.knowledge_object.versions
        ],
    }


def object_summary(o: KnowledgeObject, names: Names) -> dict[str, Any]:
    versions = sorted(o.versions, key=lambda v: v.version)
    return {
        "id": o.id,
        "object_key": o.object_key,
        "title": o.title,
        "created_at": _iso(o.created_at),
        "versions": [
            {
                "id": v.id,
                "version": v.version,
                "state": v.state.value,
                "approver": names(v.approver_id),
            }
            for v in versions
        ],
    }


def media_view(m: MediaAsset, names: Names) -> dict[str, Any]:
    return {
        "id": m.id,
        "version_id": m.version_id,
        "language_variant_id": m.language_variant_id,
        "type": m.media_type.value,
        "title": m.title,
        "object_version_hash": m.object_version_hash,
        "language_content_hash": m.language_content_hash,
        "rights_id": m.rights_id,
        "license_note": m.license_note,
        "state": m.state.value,
        "stale": m.stale,
        "stale_reason": m.stale_reason,
        "mime_type": m.mime_type,
        "sha256": m.sha256,
        "size_bytes": m.size_bytes,
        "script_text": m.script_text,
        "annotations": m.annotations,
        "verification": m.verification,
        "source_figure_id": m.source_figure_id,
        "created_by": names(m.created_by),
        "created_by_id": m.created_by,
        "created_at": _iso(m.created_at),
        "approved_by": names(m.approved_by),
        "approved_at": _iso(m.approved_at),
        "file_uri": f"/api/media/{m.id}/file",
    }


def audit_view(a: AuditEntry) -> dict[str, Any]:
    return {
        "id": a.id,
        "at": _iso(a.at),
        "actor": a.actor_name,
        "action": a.action,
        "entity_type": a.entity_type,
        "entity_id": a.entity_id,
        "details": a.details,
    }
