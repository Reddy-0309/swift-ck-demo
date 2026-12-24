"""Client applications (Model B) and signed packages (Model A)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, HostCall, HostUser, by_host, needs, public
from app.core.capabilities import Cap
from app.core.db import session_scope
from app.schemas import delivery as s
from app.schemas.contracts import C1ContextRequest, C2KnowledgeResponse
from app.services.knowledge import hosts, packages

router = APIRouter(prefix="/api", tags=["hosts"])


# ---------------------------------------------------------------------------- administration


@router.get("/hosts", dependencies=needs(Cap.HOST_MANAGE))
def list_hosts(db: DB) -> list[s.HostListed]:
    rows, reported = hosts.listing(db)
    known = {x.package.id: x for x in packages.listing(db)}
    return [
        s.HostListed(
            **s.HostOut.model_validate(h).model_dump(),
            deployments=[
                s.DeploymentOut(
                    package_id=d.package_id,
                    package_name=known[d.package_id].package.name,
                    content=known[d.package_id].content,
                    host_version=d.host_version,
                    reported_at=d.reported_at,
                )
                for d in reported
                if d.host_app_id == h.id and d.package_id in known
            ],
        )
        for h in rows
    ]


@router.post("/hosts", status_code=201, dependencies=needs(Cap.HOST_MANAGE))
def create_host(body: s.HostNew, who: CurrentUser, db: DB) -> s.HostSecrets:
    host, made = hosts.create(db, who, name=body.name, work_roles=body.work_roles)
    return s.HostSecrets(
        host=s.HostOut.model_validate(host), api_key=made.api_key, claim_secret=made.claim_secret
    )


@router.put("/hosts/{host_id}", dependencies=needs(Cap.HOST_MANAGE))
def change_host(host_id: uuid.UUID, body: s.HostChange, who: CurrentUser, db: DB) -> s.HostOut:
    return s.HostOut.model_validate(hosts.change(db, who, host_id, **body.model_dump()))


@router.post("/hosts/{host_id}/key", dependencies=needs(Cap.HOST_MANAGE))
def rotate_host_key(host_id: uuid.UUID, who: CurrentUser, db: DB) -> s.HostSecrets:
    host, made = hosts.rotate(db, who, host_id)
    return s.HostSecrets(
        host=s.HostOut.model_validate(host), api_key=made.api_key, claim_secret=made.claim_secret
    )


# ---------------------------------------------------------------------------- packages


def _status(x: packages.Status) -> dict[str, object]:
    return {
        "package_id": x.package.id,
        "status": x.content,
        "expires_at": x.package.expires_at,
        "expired": x.expired,
        "key_revoked": x.key_revoked,
        "usable": packages.usable(x),
    }


def _package(x: packages.Status) -> s.PackageOut:
    own = ("name", "languages", "size", "sha256", "key_id", "issued_at")
    return s.PackageOut.model_validate(
        _status(x) | {k: getattr(x.package, k) for k in own} | {"guides": x.guides}
    )


@router.get("/packages", dependencies=needs(Cap.PACKAGE_EXPORT, Cap.PACKAGE_DOWNLOAD))
def list_packages(db: DB) -> list[s.PackageOut]:
    return [_package(x) for x in packages.listing(db)]


@router.get("/packages/options", dependencies=needs(Cap.PACKAGE_EXPORT))
def package_options(db: DB) -> list[s.PackageOption]:
    return [s.PackageOption.model_validate(x) for x in packages.options(db)]


@router.post("/packages", status_code=201, dependencies=needs(Cap.PACKAGE_EXPORT))
def create_package(body: s.PackageNew, who: CurrentUser, db: DB) -> s.PackageOut:
    row = packages.create(db, who, **body.model_dump())
    return _package(packages.statuses(db, [row])[0])


@router.post(
    "/packages/{package_id}/download", dependencies=needs(Cap.PACKAGE_EXPORT, Cap.PACKAGE_DOWNLOAD)
)
def download_package(package_id: uuid.UUID, who: CurrentUser, db: DB) -> s.PackageLink:
    return s.PackageLink(url=packages.download(db, who, package_id))


@router.get(
    "/package-keys", dependencies=public("Public keys, which a host needs to check a signature")
)
def package_keys() -> list[s.PublicKeyOut]:
    with session_scope("") as db:
        return [s.PublicKeyOut.model_validate(k) for k in packages.keys(db)]


# ---------------------------------------------------------------------------- the applications


@router.post("/host/knowledge", dependencies=by_host)
def host_question(body: C1ContextRequest, call: HostUser) -> C2KnowledgeResponse:
    return hosts.ask(call.db, call.host, call.user, body)


@router.post("/host/deployments", dependencies=by_host)
def host_deployment(body: s.DeploymentNew, call: HostCall) -> s.PackageStatus:
    found = packages.report(call.db, call.host, body.package_id, body.host_version)
    return s.PackageStatus.model_validate(_status(found))
