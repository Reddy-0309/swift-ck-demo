"""Host applications. Console routes manage hosts; ``/host/*`` routes are what a host's own
backend calls with its API key and a signed end-user claim (never from a browser)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentPrincipal, requires
from app.core.errors import Forbidden, NotFound, ValidationFailed
from app.core.security import Capability
from app.models import (
    Host,
    HostDeployment,
    KnowledgeObject,
    MediaAsset,
    MediaState,
    ObjectVersion,
    VersionState,
)
from app.schemas.contracts import C1ContextRequest, C2KnowledgeResponse, C5AnalyticsEvent
from app.services import analytics, delivery, hosts, storage
from app.services.common import pseudonym

console = APIRouter(prefix="/hosts", tags=["hosts"])
host_api = APIRouter(prefix="/host", tags=["host-api (server-to-server)"])


# ------------------------------------------------------------------ console


class HostIn(BaseModel):
    host_key: str = Field(pattern=r"^[a-z][a-z0-9-]{2,40}$")
    name: str = Field(min_length=2, max_length=200)
    kind: str = "generic"
    delivery_model: str = Field(default="A", pattern="^[AB]$")
    note: str = ""


@console.get("", dependencies=[requires(Capability.KNOWLEDGE_READ)])
def list_hosts(db: DB, principal: CurrentPrincipal) -> list[dict]:
    rows = db.scalars(
        select(Host).where(Host.tenant_id == principal.tenant_id).order_by(Host.name)
    ).all()
    return [hosts.host_view(db, h) for h in rows]


@console.post("", status_code=201, dependencies=[requires(Capability.HOST_MANAGE)])
def create_host(body: HostIn, db: DB, principal: CurrentPrincipal) -> dict:
    host, key = hosts.create_host(db, principal, **body.model_dump())
    # The key and signing secret are returned once and cannot be read back.
    return {**hosts.host_view(db, host), "api_key": key, "signing_secret": host.signing_secret}


@console.post("/{host_id}/rotate", dependencies=[requires(Capability.HOST_MANAGE)])
def rotate(host_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    host = hosts.get_host(db, principal.tenant_id, host_id)
    key = hosts.rotate_key(db, principal, host)
    return {**hosts.host_view(db, host), "api_key": key, "signing_secret": host.signing_secret}


@console.post("/{host_id}/disable", dependencies=[requires(Capability.HOST_MANAGE)])
def disable(host_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    host = hosts.get_host(db, principal.tenant_id, host_id)
    host.active = False
    return hosts.host_view(db, host)


@console.get("/{host_id}/deployments", dependencies=[requires(Capability.KNOWLEDGE_READ)])
def deployments(host_id: str, db: DB, principal: CurrentPrincipal) -> list[dict]:
    host = hosts.get_host(db, principal.tenant_id, host_id)
    rows = db.scalars(
        select(HostDeployment)
        .where(HostDeployment.host_id == host.id)
        .order_by(HostDeployment.reported_at.desc())
        .limit(50)
    ).all()
    return [
        {
            "package_version": r.package_version,
            "status": r.status,
            "withdrawn_in_use": r.withdrawn_in_use,
            "reported_at": r.reported_at,
        }
        for r in rows
    ]


# ------------------------------------------------------------------ host-facing


def current_host(db: DB, authorization: Annotated[str | None, Header()] = None) -> Host:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise hosts.HostAuthError("Missing host API key")
    return hosts.authenticate(db, authorization.split(" ", 1)[1].strip())


CurrentHost = Annotated[Host, Depends(current_host)]
HostClaim = Annotated[str | None, Header(alias="X-Host-Claim")]


@host_api.post("/knowledge", response_model=C2KnowledgeResponse)
def knowledge(
    body: C1ContextRequest, host: CurrentHost, db: DB, x_host_claim: HostClaim = None
) -> C2KnowledgeResponse:
    """Governed answer for the host's end user (C1 → C2). Restricted knowledge is served here,
    server-to-server, only to a user whose signed claim carries a permitted work role."""
    principal = hosts.verify_claim(host, x_host_claim)
    if body.tenant_id != host.tenant_id:
        raise Forbidden("tenant_id does not match this host's organisation")
    if body.host_app_id != host.host_key:
        raise ValidationFailed("host_app_id must equal the calling host's key")
    response = delivery.resolve(db, principal, body)
    if response.media_refs:
        for ref in response.media_refs:
            ref.rendition_uri = f"/api/host/media/{ref.media_id}/file"
    return response


@host_api.get("/package/latest")
def latest_package(host: CurrentHost, db: DB) -> dict:
    row = hosts.latest_package(db, host.tenant_id)
    if row is None:
        raise NotFound("No package has been issued yet")
    return {
        "package_version": row.package_version,
        "sha256": row.sha256,
        "generated_at": row.generated_at,
        "object_count": row.object_count,
        "withdrawn": row.manifest.get("withdrawn", []),
        "download_uri": "/api/host/package/download",
    }


@host_api.get("/package/download")
def download_latest(host: CurrentHost, db: DB) -> Response:
    row = hosts.latest_package(db, host.tenant_id)
    if row is None:
        raise NotFound("No package has been issued yet")
    return Response(
        storage.read_bytes(row.storage_path),
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="swift-knowledge-v{row.package_version}.zip"'
            ),
            "X-Package-Sha256": row.sha256,
        },
    )


class DeploymentIn(BaseModel):
    package_version: int = Field(ge=1)
    package_sha256: str = Field(min_length=64, max_length=64)


@host_api.post("/package/status")
def package_status(body: DeploymentIn, host: CurrentHost, db: DB) -> dict:
    check = hosts.check_deployment(
        db, host, package_version=body.package_version, package_sha256=body.package_sha256
    )
    return {
        "status": check.status,
        "action": check.action,
        "deployed_version": check.deployed_version,
        "latest_version": check.latest_version,
        "withdrawn_in_use": check.withdrawn_in_use,
    }


class EventsIn(BaseModel):
    events: list[C5AnalyticsEvent] = Field(min_length=1, max_length=200)


@host_api.post("/events", status_code=202)
def events(body: EventsIn, host: CurrentHost, db: DB, x_host_claim: HostClaim = None) -> dict:
    principal = hosts.verify_claim(host, x_host_claim)
    results = {"accepted": 0, "duplicate": 0}
    for event in body.events:
        event = event.model_copy(
            update={
                "tenant": host.tenant_id,
                "actor": pseudonym(principal.user_id),
                "channel": host.host_key[:32],
            }
        )
        results[analytics.ingest_event(db, principal, event)] += 1
    return results


@host_api.get("/media/{media_id}/file")
def media_file(media_id: str, host: CurrentHost, db: DB) -> Response:
    item = db.get(MediaAsset, media_id)
    if (
        item is None
        or item.tenant_id != host.tenant_id
        or item.state != MediaState.APPROVED
        or item.stale
    ):
        raise NotFound("Media not available")
    live = db.scalar(
        select(ObjectVersion.id)
        .join(KnowledgeObject)
        .where(ObjectVersion.id == item.version_id, ObjectVersion.state == VersionState.PUBLISHED)
    )
    if live is None:
        raise NotFound("Media not available")
    return Response(storage.read_bytes(item.storage_path), media_type=item.mime_type)
