from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import func, select

from app.core.db import TenantSession
from app.models import (
    Build,
    Defect,
    DefectEntry,
    DefectPicture,
    TestCase,
    TestResult,
    TestRun,
    Upload,
)
from app.models.quality import SERIOUS


def serious(db: TenantSession, deliverable_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, int]:
    """How many critical and major defects are not closed, by deliverable."""
    found = db.execute(
        select(Defect.deliverable_id, func.count())
        .where(
            Defect.tenant_id == db.tenant_id,
            Defect.deliverable_id.in_(list(deliverable_ids)),
            Defect.state != "closed",
            Defect.severity.in_(SERIOUS),
        )
        .group_by(Defect.deliverable_id)
    )
    return {item: count for item, count in found}


def defects(db: TenantSession, deliverable_id: uuid.UUID) -> Sequence[Defect]:
    """Newest first."""
    return db.scalars(
        select(Defect)
        .where(Defect.tenant_id == db.tenant_id, Defect.deliverable_id == deliverable_id)
        .order_by(Defect.number.desc())
    ).all()


def entries(db: TenantSession, defect_id: uuid.UUID) -> Sequence[DefectEntry]:
    return db.scalars(
        select(DefectEntry)
        .where(DefectEntry.tenant_id == db.tenant_id, DefectEntry.defect_id == defect_id)
        .order_by(DefectEntry.at, DefectEntry.id)
    ).all()


def pictures(db: TenantSession, defect_id: uuid.UUID) -> Sequence[Upload]:
    return db.scalars(
        select(Upload)
        .join(
            DefectPicture,
            (DefectPicture.tenant_id == Upload.tenant_id) & (DefectPicture.upload_id == Upload.id),
        )
        .where(Upload.tenant_id == db.tenant_id, DefectPicture.defect_id == defect_id)
        .order_by(Upload.created_at, Upload.id)
    ).all()


def cases(db: TenantSession, deliverable_id: uuid.UUID) -> Sequence[TestCase]:
    """Those in use, in order."""
    return db.scalars(
        select(TestCase)
        .where(
            TestCase.tenant_id == db.tenant_id,
            TestCase.deliverable_id == deliverable_id,
            TestCase.retired_at.is_(None),
        )
        .order_by(TestCase.number)
    ).all()


def last_case(db: TenantSession, deliverable_id: uuid.UUID) -> int:
    """The highest number, also of a case that is no longer used. The caller holds the lock."""
    return (
        db.scalar(
            select(func.max(TestCase.number)).where(
                TestCase.tenant_id == db.tenant_id, TestCase.deliverable_id == deliverable_id
            )
        )
        or 0
    )


def runs(db: TenantSession, deliverable_id: uuid.UUID) -> Sequence[tuple[TestRun, Build]]:
    """Newest first."""
    found = db.execute(
        select(TestRun, Build)
        .join(Build, (Build.tenant_id == TestRun.tenant_id) & (Build.id == TestRun.build_id))
        .where(TestRun.tenant_id == db.tenant_id, Build.deliverable_id == deliverable_id)
        .order_by(TestRun.started_at.desc(), TestRun.id)
        .limit(200)
    )
    return [(run, build) for run, build in found]


def open_run(db: TenantSession, build_id: uuid.UUID, by_ref: str) -> TestRun | None:
    return db.scalars(
        select(TestRun).where(
            TestRun.tenant_id == db.tenant_id,
            TestRun.build_id == build_id,
            TestRun.by_ref == by_ref,
            TestRun.finished_at.is_(None),
        )
    ).one_or_none()


def results(db: TenantSession, run_ids: Iterable[uuid.UUID]) -> Sequence[TestResult]:
    return db.scalars(
        select(TestResult).where(
            TestResult.tenant_id == db.tenant_id, TestResult.run_id.in_(list(run_ids))
        )
    ).all()


def finished_results(db: TenantSession, build_id: uuid.UUID) -> Sequence[TestResult]:
    """On this build, those of the run that finished last first."""
    return db.scalars(
        select(TestResult)
        .join(
            TestRun, (TestRun.tenant_id == TestResult.tenant_id) & (TestRun.id == TestResult.run_id)
        )
        .where(
            TestResult.tenant_id == db.tenant_id,
            TestRun.build_id == build_id,
            TestRun.finished_at.is_not(None),
        )
        .order_by(TestRun.finished_at.desc(), TestRun.id)
    ).all()
