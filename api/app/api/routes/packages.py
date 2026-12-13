from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response
from sqlalchemy import select

from app.api.deps import DB, CurrentPrincipal, requires
from app.api.routes.sources import attachment
from app.core.security import Capability
from app.models import KnowledgePackage
from app.services import packaging, storage

router = APIRouter(
    prefix="/packages", tags=["packages"], dependencies=[requires(Capability.PACKAGE_DOWNLOAD)]
)


def _view(p: KnowledgePackage) -> dict:
    return {
        "id": p.id,
        "package_version": p.package_version,
        "generated_at": p.generated_at.isoformat(),
        "sha256": p.sha256,
        "object_count": p.object_count,
        "withdrawn_count": len(p.manifest.get("withdrawn", [])),
        "manifest": p.manifest,
        "download_uri": f"/api/packages/{p.id}/download",
    }


@router.get("")
def list_packages(db: DB, principal: CurrentPrincipal) -> list[dict]:
    rows = db.scalars(
        select(KnowledgePackage)
        .where(KnowledgePackage.tenant_id == principal.tenant_id)
        .order_by(KnowledgePackage.package_version.desc())
    ).all()
    return [_view(p) for p in rows]


@router.post("", status_code=201, dependencies=[requires(Capability.PACKAGE_EXPORT)])
def export(db: DB, principal: CurrentPrincipal) -> dict:
    return _view(packaging.export_package(db, principal))


@router.get("/schema")
def schema() -> dict:
    return packaging.KnowledgePackageV01.model_json_schema()


@router.get("/{package_id}")
def get_package(package_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    return _view(packaging.get_package(db, principal.tenant_id, package_id))


@router.get("/{package_id}/download")
def download(package_id: str, db: DB, principal: CurrentPrincipal) -> Response:
    row = packaging.get_package(db, principal.tenant_id, package_id)
    return Response(
        storage.read_bytes(row.storage_path),
        media_type="application/zip",
        headers={
            "Content-Disposition": attachment(f"knowledge-package-v{row.package_version}.zip")
        },
    )
