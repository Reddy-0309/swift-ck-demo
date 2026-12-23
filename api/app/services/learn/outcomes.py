"""Everything that happens when somebody finishes a course, in the same transaction."""

from __future__ import annotations

import uuid

from app.core.db import TenantSession
from app.models import CourseVersion, Enrolment
from app.services.learn import certificates, engagement


def course_completed(db: TenantSession, enrolment: Enrolment, version: CourseVersion) -> None:
    certificates.issue(db, enrolment, version)
    engagement.course_done(db, enrolment)


def step_completed(db: TenantSession, enrolment: Enrolment, step_key: uuid.UUID) -> None:
    engagement.step_done(db, enrolment, step_key)
