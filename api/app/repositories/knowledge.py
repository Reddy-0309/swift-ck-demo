"""Queries for guides and everything around them. Each filters by tenant as well as RLS."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime

from sqlalchemy import and_, delete, func, or_, select, update

from app.core.db import TenantSession
from app.models import (
    Approval,
    ExtractionRun,
    Guide,
    GuideBlock,
    GuideComment,
    GuideDependent,
    GuideVersion,
    MediaAsset,
    RightsRecord,
    SlideTemplate,
    Source,
    SourcePage,
    Translation,
    TranslationBlock,
)


def one[
    Row: (
        Source,
        ExtractionRun,
        Guide,
        GuideVersion,
        Translation,
        GuideComment,
        MediaAsset,
        RightsRecord,
        SlideTemplate,
    )
](db: TenantSession, model: type[Row], row_id: uuid.UUID, *, lock: bool = False) -> Row | None:
    q = select(model).where(model.tenant_id == db.tenant_id, model.id == row_id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


# ---------------------------------------------------------------------------- sources


def sources(db: TenantSession, limit: int = 500) -> Sequence[Source]:
    return db.scalars(
        select(Source)
        .where(Source.tenant_id == db.tenant_id)
        .order_by(Source.created_at.desc(), Source.id)
        .limit(limit)
    ).all()


def source_by_hash(db: TenantSession, sha256: str) -> Source | None:
    return db.scalars(
        select(Source).where(Source.tenant_id == db.tenant_id, Source.sha256 == sha256)
    ).one_or_none()


def older_revisions(db: TenantSession, source: Source) -> Sequence[Source]:
    return db.scalars(
        select(Source)
        .where(
            Source.tenant_id == db.tenant_id,
            Source.document_key == source.document_key,
            Source.revision < source.revision,
        )
        .with_for_update()
    ).all()


def newer_ready_revision(db: TenantSession, source: Source) -> Source | None:
    return db.scalars(
        select(Source)
        .where(
            Source.tenant_id == db.tenant_id,
            Source.document_key == source.document_key,
            Source.revision > source.revision,
            Source.status == "ready",
        )
        .order_by(Source.revision.desc())
        .limit(1)
    ).one_or_none()


def pages(db: TenantSession, source_id: uuid.UUID) -> Sequence[SourcePage]:
    return db.scalars(
        select(SourcePage)
        .where(SourcePage.tenant_id == db.tenant_id, SourcePage.source_id == source_id)
        .order_by(SourcePage.number)
    ).all()


def page_summaries(
    db: TenantSession, source_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, tuple[int, int, int | None]]:
    """Pages, scanned pages and the lowest confidence of each source."""
    rows = db.execute(
        select(
            SourcePage.source_id,
            func.count(),
            func.count().filter(SourcePage.ocr),
            func.min(SourcePage.confidence),
        )
        .where(SourcePage.tenant_id == db.tenant_id, SourcePage.source_id.in_(list(source_ids)))
        .group_by(SourcePage.source_id)
    )
    return {r[0]: (r[1], r[2], r[3]) for r in rows}


def runs(db: TenantSession, source_id: uuid.UUID) -> Sequence[ExtractionRun]:
    return db.scalars(
        select(ExtractionRun)
        .where(ExtractionRun.tenant_id == db.tenant_id, ExtractionRun.source_id == source_id)
        .order_by(ExtractionRun.created_at.desc())
        .limit(20)
    ).all()


def flag_guides_using(db: TenantSession, source_ids: list[uuid.UUID]) -> int:
    """Mark guides whose live or open version cites one of these documents."""
    using = (
        select(GuideVersion.guide_id)
        .where(
            GuideVersion.tenant_id == db.tenant_id,
            GuideVersion.source_id.in_(source_ids),
            GuideVersion.state.in_(["draft", "in_review", "published", "suspended"]),
        )
        .distinct()
    )
    done = db.execute(
        update(Guide)
        .where(Guide.tenant_id == db.tenant_id, Guide.id.in_(using))
        .values(source_changed=True)
        .returning(Guide.id)
    )
    return len(done.all())


# ---------------------------------------------------------------------------- guides


def guide_by_key(db: TenantSession, key: str, *, lock: bool = False) -> Guide | None:
    q = select(Guide).where(Guide.tenant_id == db.tenant_id, Guide.key == key)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    return db.scalars(q).one_or_none()


def guides(db: TenantSession, ids: Iterable[uuid.UUID] | None = None) -> Sequence[Guide]:
    q = select(Guide).where(Guide.tenant_id == db.tenant_id)
    if ids is not None:
        q = q.where(Guide.id.in_(list(ids)))
    return db.scalars(q.order_by(Guide.key).limit(2000)).all()


def versions(db: TenantSession, guide_ids: Iterable[uuid.UUID]) -> Sequence[GuideVersion]:
    return db.scalars(
        select(GuideVersion)
        .where(GuideVersion.tenant_id == db.tenant_id, GuideVersion.guide_id.in_(list(guide_ids)))
        .order_by(GuideVersion.guide_id, GuideVersion.number.desc())
    ).all()


def in_state(db: TenantSession, *states: str) -> Sequence[GuideVersion]:
    return db.scalars(
        select(GuideVersion)
        .where(GuideVersion.tenant_id == db.tenant_id, GuideVersion.state.in_(states))
        .order_by(GuideVersion.updated_at)
        .limit(500)
    ).all()


def effective(
    db: TenantSession, now: datetime, guide_id: uuid.UUID | None = None
) -> Sequence[GuideVersion]:
    q = select(GuideVersion).where(
        GuideVersion.tenant_id == db.tenant_id,
        GuideVersion.state == "published",
        GuideVersion.effective_from <= now,
        or_(GuideVersion.effective_to.is_(None), GuideVersion.effective_to > now),
    )
    if guide_id:
        q = q.where(GuideVersion.guide_id == guide_id)
    return db.scalars(q.order_by(GuideVersion.number.desc()).limit(2000)).all()


def blocks(db: TenantSession, version_id: uuid.UUID) -> Sequence[GuideBlock]:
    return db.scalars(
        select(GuideBlock)
        .where(GuideBlock.tenant_id == db.tenant_id, GuideBlock.version_id == version_id)
        .order_by(GuideBlock.position)
    ).all()


def delete_blocks(db: TenantSession, version_id: uuid.UUID, keep: set[uuid.UUID]) -> None:
    db.execute(
        delete(GuideBlock).where(
            GuideBlock.tenant_id == db.tenant_id,
            GuideBlock.version_id == version_id,
            GuideBlock.key.not_in(keep),
        )
    )


def approvals(db: TenantSession, version_id: uuid.UUID) -> Sequence[Approval]:
    return db.scalars(
        select(Approval)
        .where(Approval.tenant_id == db.tenant_id, Approval.version_id == version_id)
        .order_by(Approval.at)
    ).all()


def last_checked_hazards(db: TenantSession, guide_id: uuid.UUID, language: str) -> str | None:
    """The hazard text a hazard reviewer last approved for this guide in this language."""
    return db.scalars(
        select(Approval.hazard_hash)
        .join(
            GuideVersion,
            and_(
                GuideVersion.tenant_id == Approval.tenant_id,
                GuideVersion.id == Approval.version_id,
            ),
        )
        .where(
            Approval.tenant_id == db.tenant_id,
            GuideVersion.guide_id == guide_id,
            Approval.language == language,
            Approval.kind == "hazard",
            Approval.decision == "approved",
        )
        .order_by(Approval.at.desc())
        .limit(1)
    ).one_or_none()


def comments(db: TenantSession, version_id: uuid.UUID) -> Sequence[GuideComment]:
    return db.scalars(
        select(GuideComment)
        .where(GuideComment.tenant_id == db.tenant_id, GuideComment.version_id == version_id)
        .order_by(GuideComment.created_at)
    ).all()


def dependents(db: TenantSession, guide_id: uuid.UUID) -> Sequence[GuideDependent]:
    return db.scalars(
        select(GuideDependent)
        .where(GuideDependent.tenant_id == db.tenant_id, GuideDependent.guide_id == guide_id)
        .order_by(GuideDependent.kind, GuideDependent.name)
    ).all()


# ---------------------------------------------------------------------------- translations


def translations(
    db: TenantSession, version_ids: Iterable[uuid.UUID], *states: str
) -> Sequence[Translation]:
    q = select(Translation).where(
        Translation.tenant_id == db.tenant_id, Translation.version_id.in_(list(version_ids))
    )
    if states:
        q = q.where(Translation.state.in_(states))
    return db.scalars(q.order_by(Translation.language, Translation.revision.desc())).all()


def translations_in(db: TenantSession, *states: str) -> Sequence[Translation]:
    return db.scalars(
        select(Translation)
        .where(Translation.tenant_id == db.tenant_id, Translation.state.in_(states))
        .order_by(Translation.updated_at)
        .limit(500)
    ).all()


def translated(db: TenantSession, translation_id: uuid.UUID) -> dict[uuid.UUID, TranslationBlock]:
    rows = db.scalars(
        select(TranslationBlock).where(
            TranslationBlock.tenant_id == db.tenant_id,
            TranslationBlock.translation_id == translation_id,
        )
    )
    return {r.block_key: r for r in rows}


# ---------------------------------------------------------------------------- media


def media(
    db: TenantSession, guide_id: uuid.UUID, *states: str, language: str | None = None
) -> Sequence[MediaAsset]:
    q = select(MediaAsset).where(
        MediaAsset.tenant_id == db.tenant_id, MediaAsset.guide_id == guide_id
    )
    if states:
        q = q.where(MediaAsset.state.in_(states))
    if language:
        q = q.where(MediaAsset.language == language)
    return db.scalars(q.order_by(MediaAsset.created_at.desc())).all()


def rights(db: TenantSession) -> Sequence[RightsRecord]:
    return db.scalars(
        select(RightsRecord)
        .where(RightsRecord.tenant_id == db.tenant_id)
        .order_by(RightsRecord.title)
        .limit(1000)
    ).all()


def templates(db: TenantSession) -> Sequence[SlideTemplate]:
    return db.scalars(
        select(SlideTemplate)
        .where(SlideTemplate.tenant_id == db.tenant_id)
        .order_by(SlideTemplate.name)
        .limit(200)
    ).all()
