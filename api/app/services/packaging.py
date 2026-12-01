"""Model A knowledge package (format v0.1): approved, general-distribution knowledge,
help mappings, media and a manifest, exported for a host application to build in.

The package contains no telemetry and no model dependency. Restricted objects are never
included — visibility is not authorisation — and the export re-scans its own bytes to
prove no restricted text leaked.
"""

from __future__ import annotations

import io
import itertools
import json
import zipfile
from datetime import datetime
from pathlib import PurePath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import CONTRACT_VERSION
from app.core.errors import NotFound
from app.core.security import Capability, Principal
from app.models import (
    DistributionClass,
    KnowledgeObject,
    KnowledgePackage,
    MediaAsset,
    MediaState,
    ObjectVersion,
    VariantState,
    VersionState,
    utcnow,
)
from app.schemas.contracts import C3ContentVersionReference, C4MediaReference, ContentBlock
from app.services import storage
from app.services.common import audit
from app.services.governance import require

FORMAT = "swift-ck-knowledge-package"
FORMAT_VERSION = "0.1"


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PackageVariant(_M):
    language: str
    language_version_id: str
    content_hash: str
    title: str
    blocks: list[ContentBlock] = Field(min_length=1)


class HelpMapping(_M):
    task_id: str
    role: str
    screen_id: str | None = None
    asset_id: str | None = None
    equipment_model: str | None = None
    situation_code: str | None = None
    workflow_state: str | None = None


class PackageObject(_M):
    reference: C3ContentVersionReference
    object_key: str
    content_hash: str
    risk_class: Literal["LOW", "MEDIUM", "HIGH"]
    distribution_class: Literal["general"]
    publication_status: Literal["published"]
    escalation_route: str | None
    help_mappings: list[HelpMapping] = Field(min_length=1)
    variants: list[PackageVariant] = Field(min_length=1)
    media: list[C4MediaReference]


class WithdrawnEntry(_M):
    object_id: str
    object_key: str
    last_packaged_version: int | None
    status: str
    since: datetime | None


class Manifest(_M):
    format: Literal["swift-ck-knowledge-package"]
    format_version: Literal["0.1"]
    contract_version: Literal["0.1-demo"]
    package_version: int = Field(ge=1)
    tenant_id: str
    generated_at: datetime
    generated_by: str
    distribution: Literal["general"]
    role_scope: list[str]
    languages: list[str]
    object_count: int
    objects: list[dict]
    withdrawn: list[WithdrawnEntry]
    update_responsibility: dict[str, str]
    update_instructions: list[str]
    license_notes: list[str]
    runtime_requirements: dict[str, bool]


class KnowledgePackageV01(_M):
    manifest: Manifest
    objects: list[PackageObject]


UPDATE_INSTRUCTIONS = [
    "Replace the previous package as a whole; never merge object files by hand.",
    "Remove every object listed in manifest.withdrawn from the host before release.",
    "Display each object's version and effective date with the guidance.",
    "Deployed packages cannot be revoked remotely; withdrawn guidance stays visible until "
    "the host releases this update unless a publication-status check is implemented.",
    "Show only content whose help mapping matches the host's screen, task and role; the host "
    "must enforce role visibility.",
]


def _help_mappings(version: ObjectVersion) -> list[HelpMapping]:
    app = version.applicability
    dims = {
        "screen_id": app.get("screen_ids") or [None],
        "asset_id": app.get("asset_ids") or [None],
        "equipment_model": app.get("equipment_models") or [None],
        "situation_code": app.get("situation_codes") or [None],
        "workflow_state": app.get("workflow_states") or [None],
    }
    mappings: list[HelpMapping] = []
    for task, role in itertools.product(app.get("task_ids", []), app.get("roles", [])):
        for combo in itertools.product(*dims.values()):
            mappings.append(
                HelpMapping(task_id=task, role=role, **dict(zip(dims, combo, strict=True)))
            )
    return mappings


def c3_reference(version: ObjectVersion) -> C3ContentVersionReference:
    spans = [
        b.get("source_span")
        for b in (version.source_variant.blocks if version.source_variant else [])
    ]
    return C3ContentVersionReference(
        object_id=version.object_id,
        version=version.version,
        source_document_id=version.source_document_id,
        source_hash=version.source_hash,
        span=[s for s in spans if s] or None,
        approval_state=version.state.value,
        approver=version.approver_id,
        effective_from=version.effective_from,
        effective_to=version.effective_to,
        superseded_by=version.superseded_by_id,
        withdrawn_at=version.withdrawn_at,
    )


def _latest_versions(db: Session, tenant_id: str) -> dict[str, ObjectVersion]:
    rows = db.scalars(
        select(ObjectVersion)
        .join(KnowledgeObject)
        .options(selectinload(ObjectVersion.variants), selectinload(ObjectVersion.knowledge_object))
        .where(
            KnowledgeObject.tenant_id == tenant_id,
            ObjectVersion.state != VersionState.DRAFT,
            ObjectVersion.state != VersionState.IN_REVIEW,
        )
        .order_by(ObjectVersion.version)
    ).all()
    latest: dict[str, ObjectVersion] = {}
    for v in rows:
        latest[v.object_id] = v
    return latest


def export_package(db: Session, principal: Principal) -> KnowledgePackage:
    require(principal, Capability.PACKAGE_EXPORT)
    tenant = principal.tenant_id
    now = utcnow()
    previous = db.scalar(
        select(KnowledgePackage)
        .where(KnowledgePackage.tenant_id == tenant)
        .order_by(KnowledgePackage.package_version.desc())
    )
    next_version = (previous.package_version + 1) if previous else 1

    objects: list[PackageObject] = []
    media_files: list[tuple[str, MediaAsset]] = []
    restricted_texts: list[str] = []
    included: set[str] = set()

    for object_id, version in _latest_versions(db, tenant).items():
        all_text = [b["text"] for var in version.variants for b in var.blocks]
        eligible = (
            version.state == VersionState.PUBLISHED
            and version.distribution_class == DistributionClass.GENERAL
            and version.effective_from is not None
            and version.effective_from <= now
            and (version.effective_to is None or version.effective_to > now)
        )
        if not eligible:
            if version.distribution_class != DistributionClass.GENERAL:
                restricted_texts.extend(all_text)
            continue
        variants = [
            PackageVariant(
                language=var.language,
                language_version_id=var.id,
                content_hash=var.content_hash or "",
                title=var.title,
                blocks=[
                    ContentBlock(**{k: b[k] for k in ("id", "type", "order", "text")})
                    for b in sorted(var.blocks, key=lambda b: b["order"])
                ],
            )
            for var in version.variants
            if var.state == VariantState.APPROVED
        ]
        mappings = _help_mappings(version)
        if not variants or not mappings:
            continue
        media_rows = db.scalars(
            select(MediaAsset).where(
                MediaAsset.version_id == version.id,
                MediaAsset.state == MediaState.APPROVED,
                MediaAsset.stale.is_(False),
                MediaAsset.object_version_hash == version.content_hash,
            )
        ).all()
        media_refs = []
        for m in media_rows:
            name = f"media/{m.id}{PurePath(m.storage_path).suffix}"
            media_files.append((name, m))
            media_refs.append(
                C4MediaReference(
                    media_id=m.id,
                    type=m.media_type.value,
                    object_version_hash=m.object_version_hash,
                    language_version_id=m.language_variant_id,
                    rights_license_id=m.rights_id,
                    approval_state=m.state.value,
                    rendition_uri=name,
                )
            )
        objects.append(
            PackageObject(
                reference=c3_reference(version),
                object_key=version.knowledge_object.object_key,
                content_hash=version.content_hash or "",
                risk_class=version.effective_risk.value,
                distribution_class="general",
                publication_status="published",
                escalation_route=version.applicability.get("escalation_route"),
                help_mappings=mappings,
                variants=variants,
                media=media_refs,
            )
        )
        included.add(object_id)

    withdrawn: list[WithdrawnEntry] = []
    previously = {
        o["object_id"]: o for o in (previous.manifest.get("objects", []) if previous else [])
    }
    latest = _latest_versions(db, tenant)
    for object_id, version in latest.items():
        if object_id in included:
            continue
        was_packaged = object_id in previously
        if was_packaged or version.state == VersionState.WITHDRAWN:
            withdrawn.append(
                WithdrawnEntry(
                    object_id=object_id,
                    object_key=version.knowledge_object.object_key,
                    last_packaged_version=previously.get(object_id, {}).get("version"),
                    status=version.state.value
                    if version.distribution_class == DistributionClass.GENERAL
                    else "restricted",
                    since=version.withdrawn_at,
                )
            )

    manifest = Manifest(
        format=FORMAT,
        format_version=FORMAT_VERSION,
        contract_version=CONTRACT_VERSION,
        package_version=next_version,
        tenant_id=tenant,
        generated_at=now,
        generated_by=principal.display_name,
        distribution="general",
        role_scope=sorted({m.role for o in objects for m in o.help_mappings}),
        languages=sorted({v.language for o in objects for v in o.variants}),
        object_count=len(objects),
        objects=[
            {
                "object_id": o.reference.object_id,
                "object_key": o.object_key,
                "version": o.reference.version,
                "content_hash": o.content_hash,
                "languages": [v.language for v in o.variants],
                "media": [m.media_id for m in o.media],
            }
            for o in objects
        ],
        withdrawn=withdrawn,
        update_responsibility={
            "swift": "revise, re-approve and issue a new package version with change notes",
            "host_team": "install, test and release the package",
            "customer_smes": "approve authoritative content",
        },
        update_instructions=UPDATE_INSTRUCTIONS,
        license_notes=sorted(
            {f"{m.rights_id}: {m.license_note or 'see rights register'}" for _, m in media_files}
        ),
        runtime_requirements={"generative_ai": False, "network_service": False, "telemetry": False},
    )
    package = KnowledgePackageV01(manifest=manifest, objects=objects)
    package_json = package.model_dump_json(indent=2).encode("utf-8")

    general_texts = {b.text for o in objects for v in o.variants for b in v.blocks}
    for text_value in restricted_texts:  # defence in depth: prove nothing restricted leaked
        if text_value in general_texts:
            continue  # identical wording also approved for general distribution
        if (
            text_value
            and json.dumps(text_value, ensure_ascii=False)[1:-1].encode("utf-8") in package_json
        ):
            raise RuntimeError("Restricted text detected in package export; export aborted")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("package.json", package_json)
        zf.writestr("schema.json", json.dumps(KnowledgePackageV01.model_json_schema(), indent=2))
        for name, media in media_files:
            zf.writestr(name, storage.read_bytes(media.storage_path))
    data = buffer.getvalue()
    rel, digest = storage.save_bytes(tenant, "packages", data, ".zip")
    row = KnowledgePackage(
        tenant_id=tenant,
        package_version=next_version,
        generated_by=principal.user_id,
        manifest=json.loads(manifest.model_dump_json()),
        sha256=digest,
        storage_path=rel,
        object_count=len(objects),
    )
    db.add(row)
    db.flush()
    audit(
        db,
        actor=principal,
        tenant_id=tenant,
        action="package.exported",
        entity_type="package",
        entity_id=row.id,
        package_version=next_version,
        objects=len(objects),
        withdrawn=len(withdrawn),
        sha256=digest,
    )
    return row


def validate_package_bytes(data: bytes) -> KnowledgePackageV01:
    """Schema-validate an exported package (used by tests and by host teams)."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return KnowledgePackageV01.model_validate_json(zf.read("package.json"))


def get_package(db: Session, tenant_id: str, package_id: str) -> KnowledgePackage:
    row = db.get(KnowledgePackage, package_id)
    if row is None or row.tenant_id != tenant_id:
        raise NotFound("Package not found")
    return row


def package_count(db: Session, tenant_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(KnowledgePackage)
            .where(KnowledgePackage.tenant_id == tenant_id)
        )
        or 0
    )
