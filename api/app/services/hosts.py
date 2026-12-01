"""Host applications that embed Swift knowledge (Stage B and C).

A host authenticates server-to-server with an API key and vouches for its end user with a
short-lived claim signed by a secret only the host and Swift hold. Neither value is ever
sent to a browser. A host receives a Model A package, a live Model B answer, or both.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Conflict, DomainError, NotFound, ValidationFailed
from app.core.security import Principal
from app.models import (
    Host,
    HostDeployment,
    KnowledgeObject,
    KnowledgePackage,
    ObjectVersion,
    VersionState,
    utcnow,
)
from app.services.common import audit

KEY_PREFIX = "sck_host_"
KINDS = {"bank_help", "gov_form", "generic"}


class HostAuthError(DomainError):
    status_code = 401
    code = "host_unauthenticated"


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create_host(
    db: Session,
    principal: Principal,
    *,
    host_key: str,
    name: str,
    kind: str = "generic",
    delivery_model: str = "A",
    note: str = "",
    credentials: tuple[str, str] | None = None,
) -> tuple[Host, str]:
    """Create a host and return it with its API key. The key is shown once.

    ``credentials`` (API key, signing secret) lets a seeded demonstration use agreed values."""
    if kind not in KINDS:
        raise ValidationFailed(f"kind must be one of {sorted(KINDS)}")
    if delivery_model not in {"A", "B"}:
        raise ValidationFailed("delivery_model must be 'A' or 'B'")
    if db.scalar(
        select(Host.id).where(Host.tenant_id == principal.tenant_id, Host.host_key == host_key)
    ):
        raise Conflict(f"Host '{host_key}' already exists")
    key, signing = credentials or (
        f"{KEY_PREFIX}{secrets.token_hex(4)}_{secrets.token_hex(24)}",
        secrets.token_hex(32),
    )
    if not key.startswith(KEY_PREFIX):
        raise ValidationFailed(f"Host API keys start with {KEY_PREFIX}")
    host = Host(
        tenant_id=principal.tenant_id,
        host_key=host_key,
        name=name,
        kind=kind,
        delivery_model=delivery_model,
        key_prefix=key[: len(KEY_PREFIX) + 8],
        key_hash=_hash(key),
        signing_secret=signing,
        note=note,
    )
    db.add(host)
    db.flush()
    audit(
        db,
        actor=principal,
        tenant_id=host.tenant_id,
        action="host.created",
        entity_type="host",
        entity_id=host.id,
        host_key=host_key,
        delivery_model=delivery_model,
    )
    return host, key


def rotate_key(db: Session, principal: Principal, host: Host) -> str:
    key = f"{KEY_PREFIX}{secrets.token_hex(4)}_{secrets.token_hex(24)}"
    host.key_prefix = key[: len(KEY_PREFIX) + 8]
    host.key_hash = _hash(key)
    host.signing_secret = secrets.token_hex(32)
    audit(
        db,
        actor=principal,
        tenant_id=host.tenant_id,
        action="host.key_rotated",
        entity_type="host",
        entity_id=host.id,
    )
    return key


def authenticate(db: Session, key: str) -> Host:
    if not key.startswith(KEY_PREFIX):
        raise HostAuthError("Invalid host key")
    host = db.scalar(select(Host).where(Host.key_prefix == key[: len(KEY_PREFIX) + 8]))
    if host is None or not host.active or not hmac.compare_digest(host.key_hash, _hash(key)):
        raise HostAuthError("Invalid host key")
    host.last_seen_at = utcnow()
    return host


def sign_claim(host: Host, *, subject: str, role: str | None) -> str:
    """What the host's backend does for each end user request (also used by the demo hosts)."""
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "iss": host.host_key,
            "sub": subject,
            "role": role,
            "iat": int(now.timestamp()),
            "exp": int(now.timestamp()) + get_settings().host_claim_max_age_seconds,
        },
        host.signing_secret,
        algorithm="HS256",
    )


def verify_claim(host: Host, token: str | None) -> Principal:
    """Turn the host's signed end-user claim into the principal the delivery service checks."""
    if not token:
        raise HostAuthError("Missing signed user claim (X-Host-Claim)")
    try:
        claim = jwt.decode(
            token,
            host.signing_secret,
            algorithms=["HS256"],
            issuer=host.host_key,
            options={"require": ["exp", "iat", "sub", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise HostAuthError(f"Invalid user claim: {exc}") from exc
    if claim["exp"] - claim["iat"] > get_settings().host_claim_max_age_seconds:
        raise HostAuthError("User claim lifetime is too long")
    subject = f"{host.host_key}:{claim['sub']}"
    return Principal(
        user_id="h_" + hashlib.sha256(subject.encode()).hexdigest()[:30],
        tenant_id=host.tenant_id,
        home_org=host.tenant_id,
        display_name=str(claim["sub"])[:60],
        roles=("worker",),
        work_role=claim.get("role"),
    )


@dataclass
class DeploymentCheck:
    status: str
    latest_version: int | None
    deployed_version: int
    withdrawn_in_use: list[str]
    action: str


def latest_package(db: Session, tenant_id: str) -> KnowledgePackage | None:
    return db.scalar(
        select(KnowledgePackage)
        .where(KnowledgePackage.tenant_id == tenant_id)
        .order_by(KnowledgePackage.package_version.desc())
        .limit(1)
    )


def check_deployment(
    db: Session, host: Host, *, package_version: int, package_sha256: str, record: bool = True
) -> DeploymentCheck:
    """Compare what a host runs against the latest package and against content withdrawn since."""
    deployed = db.scalar(
        select(KnowledgePackage).where(
            KnowledgePackage.tenant_id == host.tenant_id,
            KnowledgePackage.package_version == package_version,
        )
    )
    if deployed is None or deployed.sha256 != package_sha256:
        raise ValidationFailed("Reported package is not a package issued to this organisation")
    latest = latest_package(db, host.tenant_id)
    live = {
        o.object_key
        for o in db.scalars(
            select(KnowledgeObject)
            .join(ObjectVersion)
            .where(
                KnowledgeObject.tenant_id == host.tenant_id,
                ObjectVersion.state == VersionState.PUBLISHED,
                ObjectVersion.withdrawn_at.is_(None),
            )
        )
    }
    packaged = [o["object_key"] for o in deployed.manifest.get("objects", [])]
    withdrawn_in_use = sorted(k for k in packaged if k not in live)
    if withdrawn_in_use:
        status, action = "withdrawn_content", "replace_package_now"
    elif latest is not None and latest.package_version > deployed.package_version:
        status, action = "stale", "install_latest_package"
    else:
        status, action = "current", "none"
    if record:
        db.add(
            HostDeployment(
                host_id=host.id,
                tenant_id=host.tenant_id,
                package_version=deployed.package_version,
                package_sha256=deployed.sha256,
                status=status,
                withdrawn_in_use=withdrawn_in_use,
            )
        )
        audit(
            db,
            actor=None,
            tenant_id=host.tenant_id,
            action="host.deployment_reported",
            entity_type="host",
            entity_id=host.id,
            status=status,
            package_version=deployed.package_version,
        )
    return DeploymentCheck(
        status=status,
        latest_version=latest.package_version if latest else None,
        deployed_version=deployed.package_version,
        withdrawn_in_use=withdrawn_in_use,
        action=action,
    )


def host_view(db: Session, host: Host) -> dict[str, Any]:
    last = db.scalar(
        select(HostDeployment)
        .where(HostDeployment.host_id == host.id)
        .order_by(HostDeployment.reported_at.desc())
        .limit(1)
    )
    latest = latest_package(db, host.tenant_id)
    return {
        "id": host.id,
        "host_key": host.host_key,
        "name": host.name,
        "kind": host.kind,
        "delivery_model": host.delivery_model,
        "key_prefix": host.key_prefix,
        "active": host.active,
        "note": host.note,
        "created_at": host.created_at,
        "last_seen_at": host.last_seen_at,
        "latest_package_version": latest.package_version if latest else None,
        "deployment": (
            {
                "status": last.status,
                "package_version": last.package_version,
                "withdrawn_in_use": last.withdrawn_in_use,
                "reported_at": last.reported_at,
            }
            if last
            else None
        ),
    }


def get_host(db: Session, tenant_id: str, host_id: str) -> Host:
    host = db.get(Host, host_id)
    if host is None or host.tenant_id != tenant_id:
        raise NotFound("Host not found")
    return host
