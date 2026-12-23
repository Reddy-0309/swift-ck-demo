"""Queries for answers, the search index, hosts and packages. Each filters by tenant."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import NamedTuple

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.db import TenantSession
from app.models import (
    GuideDependent,
    GuideVersion,
    HostApp,
    HostClaim,
    HostDeployment,
    HostKey,
    KnowledgeEvent,
    KnowledgeNeed,
    Package,
    PackageItem,
    SearchTerm,
    SearchText,
    SigningKey,
    Translation,
)

# ---------------------------------------------------------------------------- search


class TextRow(NamedTuple):
    text_id: uuid.UUID
    version_id: uuid.UUID
    language: str
    length: float


def search_texts(
    db: TenantSession, version_ids: Iterable[uuid.UUID], index_version: int
) -> list[TextRow]:
    """Plain rows, because every question reads all of them."""
    rows = db.execute(
        select(
            SearchText.text_id, SearchText.version_id, SearchText.language, SearchText.length
        ).where(
            SearchText.tenant_id == db.tenant_id,
            SearchText.version_id.in_(list(version_ids)),
            SearchText.index_version == index_version,
        )
    )
    return [TextRow(*r) for r in rows]


def search_terms(
    db: TenantSession, text_ids: list[uuid.UUID], starts: set[str], exact: list[str]
) -> list[tuple[uuid.UUID, str, float]]:
    rows = db.execute(
        select(SearchTerm.text_id, SearchTerm.term, SearchTerm.weight).where(
            SearchTerm.tenant_id == db.tenant_id,
            func.left(SearchTerm.sound, 1).in_(starts | {"#"}),
            SearchTerm.text_id == func.any(text_ids),
            or_(func.left(SearchTerm.sound, 1) != "#", SearchTerm.term.in_(exact)),
        )
    )
    return [(r[0], r[1], r[2]) for r in rows]


def embeddings(
    db: TenantSession, text_ids: Iterable[uuid.UUID], model: str
) -> dict[uuid.UUID, list[float]]:
    rows = db.execute(
        select(SearchText.text_id, SearchText.embedding).where(
            SearchText.tenant_id == db.tenant_id,
            SearchText.text_id.in_(list(text_ids)),
            SearchText.embedding_model == model,
        )
    )
    return {r[0]: r[1] for r in rows if r[1]}


def clear_search_text(db: TenantSession, text_id: uuid.UUID) -> None:
    db.execute(
        delete(SearchText).where(
            SearchText.tenant_id == db.tenant_id, SearchText.text_id == text_id
        )
    )


def not_indexed(
    db: TenantSession, index_version: int
) -> tuple[Sequence[GuideVersion], Sequence[tuple[GuideVersion, Translation]]]:
    """Approved texts without an up-to-date index entry."""

    def fresh(text_id: object) -> object:
        return (
            select(SearchText.text_id)
            .where(
                SearchText.tenant_id == db.tenant_id,
                SearchText.text_id == text_id,
                SearchText.index_version == index_version,
            )
            .exists()
        )

    live = ("published", "suspended")
    versions = db.scalars(
        select(GuideVersion).where(
            GuideVersion.tenant_id == db.tenant_id,
            GuideVersion.state.in_(live),
            ~fresh(GuideVersion.id),  # type: ignore[operator]
        )
    ).all()
    rows = db.execute(
        select(GuideVersion, Translation)
        .join(
            Translation,
            and_(
                Translation.tenant_id == GuideVersion.tenant_id,
                Translation.version_id == GuideVersion.id,
            ),
        )
        .where(
            GuideVersion.tenant_id == db.tenant_id,
            GuideVersion.state.in_(live),
            Translation.state == "approved",
            ~fresh(Translation.id),  # type: ignore[operator]
        )
    ).all()
    return versions, [(v, t) for v, t in rows]


# ---------------------------------------------------------------------------- events


def needs(db: TenantSession, since: datetime, limit: int = 500) -> Sequence[KnowledgeNeed]:
    return db.scalars(
        select(KnowledgeNeed)
        .where(KnowledgeNeed.tenant_id == db.tenant_id, KnowledgeNeed.at >= since)
        .order_by(KnowledgeNeed.at.desc())
        .limit(limit)
    ).all()


def forget_before(db: TenantSession, events: datetime, claims: datetime) -> None:
    for model in (KnowledgeEvent, KnowledgeNeed):
        db.execute(delete(model).where(model.tenant_id == db.tenant_id, model.at < events))
    db.execute(
        delete(HostClaim).where(HostClaim.tenant_id == db.tenant_id, HostClaim.expires_at < claims)
    )


def note_dependent(
    db: TenantSession, guide_id: uuid.UUID, kind: str, ref: str, name: str, now: datetime
) -> None:
    """Something outside follows this guide. Written once."""
    db.execute(
        insert(GuideDependent)
        .values(
            id=uuid.uuid4(),
            tenant_id=db.tenant_id,
            guide_id=guide_id,
            version_id=None,
            kind=kind,
            ref=ref,
            name=name,
            state="active",
            created_at=now,
        )
        .on_conflict_do_nothing()
    )


# ---------------------------------------------------------------------------- hosts


def hosts(db: TenantSession) -> Sequence[HostApp]:
    return db.scalars(
        select(HostApp).where(HostApp.tenant_id == db.tenant_id).order_by(HostApp.name).limit(200)
    ).all()


def host(db: TenantSession, host_id: uuid.UUID, *, lock: bool = False) -> HostApp | None:
    q = select(HostApp).where(HostApp.tenant_id == db.tenant_id, HostApp.id == host_id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def host_key(db: TenantSession, key_id: uuid.UUID) -> HostKey | None:
    return db.scalars(
        select(HostKey).where(HostKey.tenant_id == db.tenant_id, HostKey.id == key_id)
    ).one_or_none()


def live_key(db: TenantSession, host_id: uuid.UUID) -> HostKey | None:
    return db.scalars(
        select(HostKey).where(
            HostKey.tenant_id == db.tenant_id,
            HostKey.host_app_id == host_id,
            HostKey.revoked_at.is_(None),
        )
    ).one_or_none()


def sealed_host_keys(db: TenantSession) -> Sequence[HostKey]:
    return db.scalars(select(HostKey).where(HostKey.tenant_id == db.tenant_id)).all()


def host_used(db: TenantSession, host_id: uuid.UUID, now: datetime) -> None:
    """Outside the row version, so that traffic never spoils an administrator's edit."""
    table = HostApp.__table__
    db.execute(
        update(table)  # type: ignore[arg-type]
        .where(table.c.tenant_id == db.tenant_id, table.c.id == host_id)
        .values(last_used_at=now)
    )


def use_claim(db: TenantSession, host_id: uuid.UUID, jti: str, expires_at: datetime) -> bool:
    """False when this claim was used before. Two requests at once cannot both win."""
    done = db.execute(
        insert(HostClaim)
        .values(tenant_id=db.tenant_id, host_app_id=host_id, jti=jti, expires_at=expires_at)
        .on_conflict_do_nothing()
        .returning(HostClaim.jti)
    )
    return done.first() is not None


# ---------------------------------------------------------------------------- packages


def packages(db: TenantSession, limit: int = 200) -> Sequence[Package]:
    return db.scalars(
        select(Package)
        .where(Package.tenant_id == db.tenant_id)
        .order_by(Package.issued_at.desc(), Package.id)
        .limit(limit)
    ).all()


def package(db: TenantSession, package_id: uuid.UUID) -> Package | None:
    return db.scalars(
        select(Package).where(Package.tenant_id == db.tenant_id, Package.id == package_id)
    ).one_or_none()


def package_items(
    db: TenantSession, package_ids: Iterable[uuid.UUID]
) -> list[tuple[uuid.UUID, uuid.UUID, str, GuideVersion, str | None]]:
    """Each packaged text with its version now, and the state of its translation if it is one."""
    rows = db.execute(
        select(
            PackageItem.package_id,
            PackageItem.text_id,
            PackageItem.language,
            GuideVersion,
            Translation.state,
        )
        .join(
            GuideVersion,
            and_(
                GuideVersion.tenant_id == PackageItem.tenant_id,
                GuideVersion.id == PackageItem.version_id,
            ),
        )
        .outerjoin(
            Translation,
            and_(
                Translation.tenant_id == PackageItem.tenant_id,
                Translation.id == PackageItem.text_id,
            ),
        )
        .where(PackageItem.tenant_id == db.tenant_id, PackageItem.package_id.in_(list(package_ids)))
    )
    return [(r[0], r[1], r[2], r[3], r[4]) for r in rows]


def deployments(db: TenantSession) -> Sequence[HostDeployment]:
    return db.scalars(
        select(HostDeployment)
        .where(HostDeployment.tenant_id == db.tenant_id)
        .order_by(HostDeployment.reported_at.desc())
        .limit(1000)
    ).all()


def report_deployment(
    db: TenantSession, host_id: uuid.UUID, package_id: uuid.UUID, host_version: str, now: datetime
) -> None:
    values = {"host_version": host_version, "reported_at": now}
    db.execute(
        insert(HostDeployment)
        .values(tenant_id=db.tenant_id, host_app_id=host_id, package_id=package_id, **values)
        .on_conflict_do_update(index_elements=["host_app_id", "package_id"], set_=values)
    )


def signing_keys(db: TenantSession) -> Sequence[SigningKey]:
    """Public keys belong to the installation, not to a tenant."""
    return db.scalars(select(SigningKey).order_by(SigningKey.first_used_at.desc())).all()


def signing_key(db: TenantSession, key_id: str) -> SigningKey | None:
    return db.scalars(select(SigningKey).where(SigningKey.key_id == key_id)).one_or_none()


def remember_signing_key(db: TenantSession, key_id: str, public_key: str, now: datetime) -> None:
    db.execute(
        insert(SigningKey)
        .values(key_id=key_id, public_key=public_key, first_used_at=now)
        .on_conflict_do_nothing()
    )
