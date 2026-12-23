"""Everything that happens when somebody finishes a course, in the same transaction."""

from __future__ import annotations

from app.core.db import TenantSession
from app.models import CourseVersion, Enrolment
from app.services.learn import certificates


def course_completed(db: TenantSession, enrolment: Enrolment, version: CourseVersion) -> None:
    certificates.issue(db, enrolment, version)
