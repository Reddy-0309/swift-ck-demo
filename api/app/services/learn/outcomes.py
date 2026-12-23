"""Everything that happens when somebody finishes a course, in the same transaction."""

from __future__ import annotations

import uuid

from app.core.db import TenantSession
from app.jobs.queue import enqueue
from app.models import CourseVersion, Enrolment
from app.repositories import identity, integrations
from app.services import webhooks
from app.services.learn import certificates, engagement


def course_completed(db: TenantSession, enrolment: Enrolment, version: CourseVersion) -> None:
    certificates.issue(db, enrolment, version)
    engagement.course_done(db, enrolment)
    webhooks.emit(
        db, "course.completed", person=_ref(db, enrolment.user_id),
        course_id=str(enrolment.course_id), enrolment_id=str(enrolment.id),
        version_id=str(version.id),
    )  # fmt: skip
    queue_grades(db, enrolment.id)


def queue_grades(db: TenantSession, enrolment_id: uuid.UUID) -> None:
    """Tell each learning system that opened this course that it is finished."""
    for grade in integrations.grades(db, enrolment_id):
        if grade.sent_at is None:
            enqueue(db, "lti.grade", grade_id=str(grade.id))


def _ref(db: TenantSession, user_id: uuid.UUID) -> str:
    person = identity.user(db, user_id)
    assert person is not None
    return str(person.actor_ref)


def step_completed(db: TenantSession, enrolment: Enrolment, step_key: uuid.UUID) -> None:
    engagement.step_done(db, enrolment, step_key)
