"""Where licensed files are used. Each query filters by tenant too."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, update

from app.core.db import TenantSession
from app.models import (
    Asset,
    AssetUse,
    Course,
    CourseStep,
    CourseVersion,
    Courseware,
    CoursewareFile,
    Enrolment,
    MediaAsset,
    RightsRecord,
    StepGuide,
    StringEntry,
    StringTable,
    StringTranslation,
    Upload,
    Video,
    VoiceItem,
)

type Pairs = Sequence[tuple[uuid.UUID, Any]]


def assets(db: TenantSession) -> Sequence[Asset]:
    return db.scalars(
        select(Asset)
        .where(Asset.tenant_id == db.tenant_id)
        .order_by(func.lower(Asset.title), Asset.id)
    ).all()


def by_hash(db: TenantSession, sha256: str) -> Asset | None:
    return db.scalar(select(Asset).where(Asset.tenant_id == db.tenant_id, Asset.sha256 == sha256))


def declared(db: TenantSession) -> Sequence[AssetUse]:
    return db.scalars(select(AssetUse).where(AssetUse.tenant_id == db.tenant_id)).all()


def _pairs(db: TenantSession, first: Any, second: Any, *where: ColumnElement[bool]) -> Pairs:
    return [(a, b) for a, b in db.execute(select(first, second).where(*where).distinct())]


def uploads(db: TenantSession, hashes: Collection[str]) -> Pairs:
    return _pairs(
        db, Upload.id, Upload.sha256, Upload.tenant_id == db.tenant_id, Upload.sha256.in_(hashes)
    )


def videos(db: TenantSession, upload_ids: Collection[uuid.UUID]) -> Pairs:
    return _pairs(
        db, Video.id, Video.upload_id, Video.tenant_id == db.tenant_id,
        Video.upload_id.in_(upload_ids),
    )  # fmt: skip


def packages(db: TenantSession, upload_ids: Collection[uuid.UUID]) -> Pairs:
    return _pairs(
        db, Courseware.id, Courseware.upload_id, Courseware.tenant_id == db.tenant_id,
        Courseware.upload_id.in_(upload_ids),
    )  # fmt: skip


def packed(db: TenantSession, hashes: Collection[str]) -> Pairs:
    """Packages that carry a file with one of these hashes."""
    return _pairs(
        db, CoursewareFile.courseware_id, CoursewareFile.sha256,
        CoursewareFile.tenant_id == db.tenant_id, CoursewareFile.sha256.in_(hashes),
    )  # fmt: skip


def package_hashes(db: TenantSession, courseware_ids: Collection[uuid.UUID]) -> Pairs:
    return _pairs(
        db, CoursewareFile.courseware_id, CoursewareFile.sha256,
        CoursewareFile.tenant_id == db.tenant_id, CoursewareFile.courseware_id.in_(courseware_ids),
    )  # fmt: skip


def versions(db: TenantSession) -> Sequence[CourseVersion]:
    """Drafts, what is live, and older versions that somebody is still taking."""
    taken = exists().where(
        Enrolment.tenant_id == CourseVersion.tenant_id,
        Enrolment.version_id == CourseVersion.id,
        Enrolment.completed_at.is_(None),
        Enrolment.removed_at.is_(None),
        Enrolment.replaced_at.is_(None),
    )
    return db.scalars(
        select(CourseVersion)
        .join(
            Course,
            and_(Course.tenant_id == CourseVersion.tenant_id, Course.id == CourseVersion.course_id),
        )
        .where(
            CourseVersion.tenant_id == db.tenant_id,
            Course.archived_at.is_(None),
            or_(CourseVersion.state != "superseded", taken),
        )
        .order_by(CourseVersion.number.desc())
    ).all()


def steps(db: TenantSession, version_ids: Collection[uuid.UUID]) -> Sequence[CourseStep]:
    """Only the kinds of step that can hold a file."""
    return db.scalars(
        select(CourseStep).where(
            CourseStep.tenant_id == db.tenant_id,
            CourseStep.version_id.in_(version_ids),
            CourseStep.kind.in_(("lesson", "video", "package")),
        )
    ).all()


def guide_courses(db: TenantSession, guide_ids: Collection[uuid.UUID]) -> Pairs:
    """Version and guide."""
    found = db.execute(
        select(CourseStep.version_id, StepGuide.guide_id)
        .join(
            StepGuide,
            and_(StepGuide.tenant_id == CourseStep.tenant_id, StepGuide.step_id == CourseStep.id),
        )
        .where(CourseStep.tenant_id == db.tenant_id, StepGuide.guide_id.in_(guide_ids))
        .distinct()
    )
    return [(a, b) for a, b in found]


def media(
    db: TenantSession, rights_ids: Collection[uuid.UUID], hashes: Collection[str]
) -> Sequence[MediaAsset]:
    return db.scalars(
        select(MediaAsset).where(
            MediaAsset.tenant_id == db.tenant_id,
            MediaAsset.state.not_in(("withdrawn", "failed")),
            or_(MediaAsset.rights_id.in_(rights_ids), MediaAsset.sha256.in_(hashes)),
        )
    ).all()


def spoken(
    db: TenantSession, rights_ids: Collection[uuid.UUID]
) -> Sequence[tuple[uuid.UUID, uuid.UUID, str]]:
    """Rights, string table and its title."""
    t, e, x = StringTranslation, StringEntry, StringTable
    found = db.execute(
        select(VoiceItem.rights_id, x.id, x.title)
        .join(t, and_(t.tenant_id == VoiceItem.tenant_id, t.id == VoiceItem.translation_id))
        .join(e, and_(e.tenant_id == t.tenant_id, e.id == t.entry_id))
        .join(x, and_(x.tenant_id == e.tenant_id, x.id == e.table_id))
        .where(VoiceItem.tenant_id == db.tenant_id, VoiceItem.rights_id.in_(rights_ids))
        .distinct()
    )
    return [(a, b, c) for a, b, c in found if a]


def ending(db: TenantSession, before: datetime) -> Sequence[RightsRecord]:
    return db.scalars(
        select(RightsRecord)
        .where(RightsRecord.tenant_id == db.tenant_id, RightsRecord.expires_at <= before)
        .order_by(RightsRecord.expires_at)
        .with_for_update()
    ).all()


def alerted(db: TenantSession, rights_id: uuid.UUID, days: int) -> None:
    """Not a change of the record, so its version stays."""
    db.execute(
        update(RightsRecord)
        .where(RightsRecord.tenant_id == db.tenant_id, RightsRecord.id == rights_id)
        .values(alerted_days=days, row_version=RightsRecord.row_version)
        .execution_options(synchronize_session=False)
    )
