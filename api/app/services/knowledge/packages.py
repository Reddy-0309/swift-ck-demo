"""Signed content packages for client applications that work without a connection (Model A).

A package is a fixed copy. Its signature shows who made it, and its expiry limits how long a host
may use it, because Swift cannot reach into a host to take a page back.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import uuid
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.adapters.storage import private_storage
from app.core import audit
from app.core.config import get_settings
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.models import (
    Guide,
    GuideDependent,
    GuideVersion,
    HostApp,
    Package,
    PackageItem,
    SigningKey,
)
from app.repositories import delivery as repo
from app.repositories import knowledge as guides_repo
from app.services.knowledge import delivery, people

FORMAT = "swift-package/1"
MAX_GUIDES = 200
MAX_DAYS = 90
CONTEXT = (
    "task_ids", "situation_codes", "equipment_models", "asset_ids", "zone_ids",
    "workflow_states", "screen_ids",
)  # fmt: skip


# ---------------------------------------------------------------------------- keys


def key_id_of(public: bytes) -> str:
    return hashlib.sha256(public).hexdigest()[:16]


def _signer(db: TenantSession) -> tuple[Any, str]:
    private = get_settings().signing_key
    public = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    key_id = key_id_of(public)
    repo.remember_signing_key(db, key_id, base64.b64encode(public).decode(), utcnow())
    row = repo.signing_key(db, key_id)
    if row is None or row.revoked_at:
        raise Conflict(
            "The signing key was revoked. An operator must set a new one", code="key_revoked"
        )
    return private, key_id


def keys(db: TenantSession) -> Sequence[SigningKey]:
    return repo.signing_keys(db)


# ---------------------------------------------------------------------------- making one


@dataclass(frozen=True)
class Option:
    guide_id: uuid.UUID
    title: str
    languages: list[str]


def options(db: TenantSession) -> list[Option]:
    """Published guides that anyone may read. Restricted ones never leave in a package."""
    live = [v for v in guides_repo.effective(db, utcnow()) if not v.audience]
    others: dict[uuid.UUID, list[str]] = defaultdict(list)
    for t in guides_repo.translations(db, [v.id for v in live], "approved"):
        others[t.version_id].append(t.language)
    out = [Option(v.guide_id, v.title, [v.language, *sorted(others[v.id])]) for v in live]
    return sorted(out, key=lambda o: o.title.casefold())


def create(
    db: TenantSession,
    actor: Principal,
    *,
    name: str,
    guide_ids: list[uuid.UUID],
    languages: list[str],
    days: int,
    at: datetime | None = None,
) -> Package:
    """``at`` backdates a package. Only the demo data uses it, to show an expired one."""
    wanted, chosen = list(dict.fromkeys(guide_ids)), list(dict.fromkeys(languages))
    if not wanted or not chosen or len(wanted) > MAX_GUIDES or not 1 <= days <= MAX_DAYS:
        raise Invalid("Choose guides, languages and 1 to 90 days", code="invalid_package")
    for language in chosen:
        people.check_language(language)
    live = {v.guide_id: v for v in guides_repo.effective(db, utcnow()) if v.guide_id in wanted}
    if set(wanted) - live.keys():
        raise Conflict("One of the guides is no longer published", code="not_published")
    if any(v.audience for v in live.values()):
        raise Invalid("A guide for certain roles cannot be exported", code="restricted_content")
    signer, key_id = _signer(db)
    now = (at or utcnow()).replace(microsecond=0)
    row = Package(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        name=name,
        languages=chosen,
        key_id=key_id,
        object_key="",
        sha256="",
        size=0,
        issued_at=now,
        expires_at=now + timedelta(days=days),
        created_by_ref=actor.actor_ref,
    )
    files, items, missing = _contents(db, row.id, [live[g] for g in wanted], chosen)
    manifest = {
        "format": FORMAT,
        "package_id": str(row.id),
        "tenant_id": db.tenant_id,
        "name": name,
        "languages": chosen,
        "key_id": key_id,
        "issued_at": row.issued_at.isoformat(),
        "expires_at": row.expires_at.isoformat(),
        "files": [
            {"path": path, "sha256": sha256_hex(data), "size": len(data)}
            for path, data in files.items()
        ],
        "not_approved": missing,
    }
    signed = json.dumps(manifest, ensure_ascii=False, indent=1).encode()
    data = _zip({"manifest.json": signed, "manifest.sig": signer.sign(signed), **files})
    row.object_key = f"{db.tenant_id}/packages/{row.id}.zip"
    row.sha256, row.size = sha256_hex(data), len(data)
    private_storage().put(row.object_key, data, "application/zip")
    db.add(row)
    db.flush()
    db.add_all(items)
    db.add_all(
        GuideDependent(
            id=uuid.uuid4(),
            tenant_id=db.tenant_id,
            guide_id=v.guide_id,
            version_id=v.id,
            kind="package",
            ref=str(row.id),
            name=name,
            state="active",
            created_at=now,
        )
        for v in live.values()
    )
    db.flush()
    audit.record(
        db,
        "package.created",
        entity_type="package",
        entity_id=str(row.id),
        actor_ref=actor.actor_ref,
        guides=len(live),
        languages=chosen,
        key_id=key_id,
        sha256=row.sha256,
        expires_at=row.expires_at.isoformat(),
    )
    return row


def _contents(
    db: TenantSession, package_id: uuid.UUID, versions: Iterable[GuideVersion], languages: list[str]
) -> tuple[dict[str, bytes], list[PackageItem], list[dict[str, str]]]:
    files, items, missing = {}, [], []
    for v in versions:
        guide = guides_repo.one(db, Guide, v.guide_id)
        assert guide
        any_language = False
        for language in languages:
            reply = delivery.answer(db, v, language, f"package-{package_id}")
            if reply.language_version_id is None:
                missing.append({"guide": guide.key, "language": language})
                continue
            any_language = True
            text = reply.model_copy(update={"media_refs": []}).model_dump(mode="json")
            body = {
                "guide": guide.key,
                "language": language,
                "context": {k: getattr(v, k) for k in CONTEXT},
                "answer": text,
            }
            files[f"guides/{guide.key}.{language}.json"] = json.dumps(
                body, ensure_ascii=False, indent=1
            ).encode()
            items.append(
                PackageItem(
                    tenant_id=db.tenant_id,
                    package_id=package_id,
                    version_id=v.id,
                    text_id=uuid.UUID(reply.language_version_id),
                    language=language,
                )
            )
        if not any_language:
            raise Invalid(
                "One of the guides has none of these languages", code="language_not_approved"
            )
    return files, items, missing


def _zip(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, data in files.items():
            z.writestr(zipfile.ZipInfo(path, (2000, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    return out.getvalue()


# ---------------------------------------------------------------------------- after that


@dataclass(frozen=True)
class Status:
    package: Package
    #: current, stale (a newer text exists) or withdrawn_content (stop using it).
    content: str
    expired: bool
    key_revoked: bool
    guides: int


def statuses(db: TenantSession, rows: Sequence[Package]) -> list[Status]:
    """Worked out from the guides as they are now, so it is never out of date."""
    live = {v.id for v in guides_repo.effective(db, utcnow())}
    revoked = {k.key_id for k in repo.signing_keys(db) if k.revoked_at}
    content: dict[uuid.UUID, str] = {r.id: "current" for r in rows}
    guides: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for package_id, _, _, version, translation in repo.package_items(db, content):
        guides[package_id].add(version.guide_id)
        if version.state in ("withdrawn", "suspended") or translation == "withdrawn":
            content[package_id] = "withdrawn_content"
        elif version.id not in live and content[package_id] == "current":
            content[package_id] = "stale"
    now = utcnow()
    return [
        Status(r, content[r.id], r.expires_at <= now, r.key_id in revoked, len(guides[r.id]))
        for r in rows
    ]


def listing(db: TenantSession) -> list[Status]:
    return statuses(db, repo.packages(db))


def _get(db: TenantSession, package_id: uuid.UUID) -> Status:
    row = repo.package(db, package_id)
    if row is None:
        raise NotFound("Package not found")
    return statuses(db, [row])[0]


def usable(s: Status) -> bool:
    return not (s.expired or s.key_revoked or s.content == "withdrawn_content")


def download(db: TenantSession, actor: Principal, package_id: uuid.UUID) -> str:
    found = _get(db, package_id)
    if not usable(found):
        raise Conflict("This package must not be used any more", code="package_not_usable")
    audit.record(
        db,
        "package.downloaded",
        entity_type="package",
        entity_id=str(package_id),
        actor_ref=actor.actor_ref,
    )
    return private_storage().presign_download(
        found.package.object_key, f"swift-package-{found.package.issued_at:%Y-%m-%d}.zip"
    )


def report(db: TenantSession, host: HostApp, package_id: uuid.UUID, host_version: str) -> Status:
    """An application says which package it runs, and learns whether it still may."""
    found = _get(db, package_id)
    known = {(d.host_app_id, d.package_id): d.host_version for d in repo.deployments(db)}
    repo.report_deployment(db, host.id, package_id, host_version, utcnow())
    if known.get((host.id, package_id)) != host_version:  # hosts ask often; news is recorded once
        audit.record(
            db,
            "host.package_reported",
            entity_type="host_app",
            entity_id=str(host.id),
            actor_ref=None,
            package_id=str(package_id),
            host_version=host_version,
            status=found.content,
        )
    return found
