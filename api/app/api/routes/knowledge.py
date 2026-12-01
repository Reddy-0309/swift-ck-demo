from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import DB, CurrentPrincipal, requires
from app.api.serializers import (
    Names,
    audit_view,
    object_summary,
    variant_view,
    version_detail,
    version_summary,
)
from app.core.security import Capability
from app.models import (
    AuditEntry,
    DistributionClass,
    KnowledgeObject,
    ObjectVersion,
    RiskClass,
    VersionState,
)
from app.services import governance
from app.services.packaging import c3_reference

router = APIRouter(tags=["knowledge"], dependencies=[requires(Capability.KNOWLEDGE_READ)])


class BlockIn(BaseModel):
    id: str | None = None
    type: str
    text: str
    source_quote: str | None = None
    source_span: dict[str, Any] | None = None
    uncertain: bool = False
    uncertainty_note: str = ""


class ManualDraftIn(BaseModel):
    object_key: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=300)
    language: str = "en"
    blocks: list[BlockIn] = Field(min_length=1)
    applicability: dict[str, Any] = Field(default_factory=dict)
    source_document_id: str | None = None


class DraftPatch(BaseModel):
    title: str | None = None
    blocks: list[BlockIn] | None = None
    applicability: dict[str, Any] | None = None


class ReasonIn(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class PublishIn(BaseModel):
    risk_class: RiskClass | None = Field(
        default=None, description="Leave empty for unclassified; it is treated as HIGH"
    )
    distribution_class: DistributionClass
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    note: str = ""


class TranslationIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    blocks: list[dict[str, str]] = Field(min_length=1)


class NoteIn(BaseModel):
    note: str = ""


def _load(db: DB, principal: CurrentPrincipal, version_id: str) -> ObjectVersion:
    return governance.get_version(db, principal.tenant_id, version_id)


@router.get("/objects")
def list_objects(db: DB, principal: CurrentPrincipal) -> list[dict]:
    names = Names(db)
    rows = db.scalars(
        select(KnowledgeObject)
        .options(selectinload(KnowledgeObject.versions))
        .where(KnowledgeObject.tenant_id == principal.tenant_id)
        .order_by(KnowledgeObject.object_key)
    ).all()
    return [object_summary(o, names) for o in rows]


@router.get("/versions")
def list_versions(
    db: DB, principal: CurrentPrincipal, state: list[VersionState] | None = Query(default=None)
) -> list[dict]:
    names = Names(db)
    stmt = (
        select(ObjectVersion)
        .join(KnowledgeObject)
        .options(selectinload(ObjectVersion.variants), selectinload(ObjectVersion.knowledge_object))
        .where(KnowledgeObject.tenant_id == principal.tenant_id)
        .order_by(KnowledgeObject.object_key, ObjectVersion.version.desc())
    )
    if state:
        stmt = stmt.where(ObjectVersion.state.in_(state))
    return [version_summary(v, names) for v in db.scalars(stmt).all()]


@router.post("/versions", status_code=201)
def create_manual(body: ManualDraftIn, db: DB, principal: CurrentPrincipal) -> dict:
    source = (
        governance.get_source(db, principal.tenant_id, body.source_document_id)
        if body.source_document_id
        else None
    )
    version = governance.create_manual_draft(
        db,
        principal,
        object_key=body.object_key,
        title=body.title,
        language=body.language,
        blocks=[b.model_dump() for b in body.blocks],
        applicability=body.applicability,
        source=source,
    )
    return version_detail(version, Names(db))


@router.get("/versions/{version_id}")
def get_version(version_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    return version_detail(_load(db, principal, version_id), Names(db))


@router.patch("/versions/{version_id}")
def edit_version(version_id: str, body: DraftPatch, db: DB, principal: CurrentPrincipal) -> dict:
    version = governance.update_draft(
        db,
        principal,
        _load(db, principal, version_id),
        title=body.title,
        blocks=[b.model_dump() for b in body.blocks] if body.blocks is not None else None,
        applicability=body.applicability,
    )
    return version_detail(version, Names(db))


@router.delete("/versions/{version_id}", status_code=204)
def discard(version_id: str, db: DB, principal: CurrentPrincipal) -> Response:
    governance.delete_draft(db, principal, _load(db, principal, version_id))
    return Response(status_code=204)


@router.post("/versions/{version_id}/submit")
def submit(version_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    version = governance.submit_for_review(db, principal, _load(db, principal, version_id))
    return version_detail(version, Names(db))


@router.post("/versions/{version_id}/return")
def return_to_draft(version_id: str, body: ReasonIn, db: DB, principal: CurrentPrincipal) -> dict:
    version = governance.reject_version(
        db, principal, _load(db, principal, version_id), body.reason
    )
    return version_detail(version, Names(db))


@router.post("/versions/{version_id}/publish")
def publish(version_id: str, body: PublishIn, db: DB, principal: CurrentPrincipal) -> dict:
    version = governance.approve_and_publish(
        db,
        principal,
        _load(db, principal, version_id),
        risk_class=body.risk_class,
        distribution_class=body.distribution_class,
        effective_from=body.effective_from,
        effective_to=body.effective_to,
        note=body.note,
    )
    return version_detail(version, Names(db))


@router.post("/versions/{version_id}/withdraw")
def withdraw(version_id: str, body: ReasonIn, db: DB, principal: CurrentPrincipal) -> dict:
    version = governance.withdraw_version(
        db, principal, _load(db, principal, version_id), body.reason
    )
    return version_detail(version, Names(db))


@router.post("/versions/{version_id}/new-version", status_code=201)
def new_version(version_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    version = governance.new_version_from(db, principal, _load(db, principal, version_id))
    return version_detail(version, Names(db))


@router.get("/versions/{version_id}/c3")
def c3(version_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    return c3_reference(_load(db, principal, version_id)).model_dump(mode="json")


@router.get("/versions/{version_id}/audit", dependencies=[requires(Capability.AUDIT_VIEW)])
def version_audit(version_id: str, db: DB, principal: CurrentPrincipal) -> list[dict]:
    version = _load(db, principal, version_id)
    ids = [version.id] + [v.id for v in version.variants]
    rows = db.scalars(
        select(AuditEntry)
        .where(AuditEntry.tenant_id == principal.tenant_id, AuditEntry.entity_id.in_(ids))
        .order_by(AuditEntry.at)
    ).all()
    return [audit_view(a) for a in rows]


@router.put("/versions/{version_id}/translations/{language}")
def upsert_translation(
    version_id: str, language: str, body: TranslationIn, db: DB, principal: CurrentPrincipal
) -> dict:
    variant = governance.upsert_translation(
        db,
        principal,
        _load(db, principal, version_id),
        language=language,
        title=body.title,
        blocks=body.blocks,
    )
    return variant_view(variant, Names(db))


@router.post("/variants/{variant_id}/approve")
def approve_translation(variant_id: str, body: NoteIn, db: DB, principal: CurrentPrincipal) -> dict:
    variant = governance.bilingual_approve(
        db, principal, governance.get_variant(db, principal.tenant_id, variant_id), body.note
    )
    return variant_view(variant, Names(db))


@router.post("/variants/{variant_id}/hazard-check")
def hazard_check(variant_id: str, body: NoteIn, db: DB, principal: CurrentPrincipal) -> dict:
    variant = governance.hazard_check(
        db, principal, governance.get_variant(db, principal.tenant_id, variant_id), body.note
    )
    return variant_view(variant, Names(db))


@router.post("/variants/{variant_id}/withdraw")
def withdraw_translation(
    variant_id: str, body: ReasonIn, db: DB, principal: CurrentPrincipal
) -> dict:
    variant = governance.withdraw_variant(
        db, principal, governance.get_variant(db, principal.tenant_id, variant_id), body.reason
    )
    return variant_view(variant, Names(db))


@router.get("/audit", dependencies=[requires(Capability.AUDIT_VIEW)])
def audit_log(
    db: DB, principal: CurrentPrincipal, limit: int = Query(default=200, ge=1, le=1000)
) -> list[dict]:
    rows = db.scalars(
        select(AuditEntry)
        .where(AuditEntry.tenant_id == principal.tenant_id)
        .order_by(AuditEntry.at.desc())
        .limit(limit)
    ).all()
    return [audit_view(a) for a in rows]
