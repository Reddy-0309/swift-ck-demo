"""Grading what learners hand in. Instructors see only the people in groups they teach."""

from __future__ import annotations

import uuid

from app.adapters.storage import private_storage
from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import CourseStep, CourseVersion, Enrolment, StepAttempt, Submission
from app.repositories import learn as repo
from app.repositories import ops
from app.schemas import learn as s
from app.services.learn import learner, progress


def _shown(db: TenantSession, row: Submission) -> s.SubmissionOut:
    attempt = repo.one(db, StepAttempt, row.attempt_id)
    step = repo.one(db, CourseStep, attempt.step_id) if attempt else None
    version = repo.one(db, CourseVersion, step.version_id) if step else None
    if step is None or version is None:
        raise NotFound("Submission not found")
    upload = ops.upload(db, row.upload_id) if row.upload_id else None
    file = None
    if upload and upload.object_key:
        file = private_storage().presign_download(upload.object_key, upload.filename)
    return s.SubmissionOut(
        id=row.id,
        learner=repo.people(db, [row.user_id])[row.user_id].display_name,
        course=version.title,
        step=step.title,
        state=row.state,
        submitted_at=row.submitted_at,
        text=row.text,
        file=file,
        filename=upload.filename if upload else None,
        rubric=learner.rubric(step, row.marks),
        pass_percent=step.body["pass_percent"],
        feedback=row.feedback,
        row_version=row.row_version,
    )


def waiting(db: TenantSession, who: Principal, *, graded: bool) -> list[s.SubmissionOut]:
    people = repo.learners_of(db, who.user_id)
    rows = repo.submissions_by(db, people) if people else []
    return [_shown(db, r) for r in rows if (r.state != "submitted") == graded]


def grade(db: TenantSession, who: Principal, submission_id: uuid.UUID, body: s.Grade) -> None:
    row = repo.one(db, Submission, submission_id, lock=True)
    if row is None or row.user_id not in repo.learners_of(db, who.user_id):
        raise NotFound("Submission not found")
    if row.user_ref == who.actor_ref:
        raise Forbidden("You cannot grade your own work", code="own_work")
    if row.row_version != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if row.state != "submitted":
        raise Conflict("This work is already graded", code="already_graded")
    attempt = repo.one(db, StepAttempt, row.attempt_id)
    assert attempt is not None
    enrolment = repo.one(db, Enrolment, attempt.enrolment_id, lock=True)
    step = repo.one(db, CourseStep, attempt.step_id)
    assert enrolment is not None and step is not None
    criteria = step.body["rubric"]
    if len(body.marks) != len(criteria) or any(
        m > c["points"] for m, c in zip(body.marks, criteria, strict=True)
    ):
        raise Invalid("Give each criterion a mark within its points", code="bad_marks")
    score = sum(body.marks) / sum(c["points"] for c in criteria)
    passed = round(score * 100) >= step.body["pass_percent"]
    row.state = "passed" if passed else "returned"
    row.marks = {str(i): m for i, m in enumerate(body.marks)}
    row.feedback, row.graded_by_ref, row.graded_at = body.feedback, who.actor_ref, utcnow()
    progress.finish(db, enrolment, attempt, passed=passed, score=score)
    audit.record(
        db, "submission.graded", entity_type="submission", entity_id=str(row.id),
        actor_ref=who.actor_ref, result=row.state,
    )  # fmt: skip
