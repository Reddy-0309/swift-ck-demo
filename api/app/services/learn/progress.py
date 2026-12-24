"""Turns attempts into progress. The only code that completes a step or a course.

Completion is never undone and the best score never falls, whatever a later attempt reports.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from datetime import datetime

from app.core import audit
from app.core.db import TenantSession
from app.core.security import utcnow
from app.models import CourseStep, CourseVersion, Enrolment, StepAttempt, StepProgress
from app.repositories import learn as repo
from app.services.learn import outcomes

type Progress = Mapping[uuid.UUID, StepProgress]


def done_keys(progress: Progress) -> set[uuid.UUID]:
    return {k for k, p in progress.items() if p.completed_at}


def succeeded(attempt: StepAttempt) -> bool:
    return attempt.completed and attempt.passed is not False


def new_attempt(
    db: TenantSession, enrolment: Enrolment, step: CourseStep, now: datetime
) -> StepAttempt:
    """Call with the enrolment locked: that is what keeps the numbers unique."""
    earlier = repo.attempts(db, enrolment.id, step.key)
    row = StepAttempt(
        id=uuid.uuid4(), tenant_id=db.tenant_id, enrolment_id=enrolment.id, step_key=step.key,
        step_id=step.id, number=len(earlier) + 1, state={}, started_at=now, changed_at=now,
        counted_at=now,
    )  # fmt: skip
    db.add(row)
    db.flush()
    return row


def finish(
    db: TenantSession,
    enrolment: Enrolment,
    attempt: StepAttempt,
    *,
    passed: bool | None,
    score: float | None = None,
) -> None:
    now = utcnow()
    attempt.completed, attempt.passed, attempt.score = True, passed, score
    attempt.finished_at = attempt.changed_at = now
    attempt.counted_at = None
    count(db, enrolment)


def count(db: TenantSession, enrolment: Enrolment) -> None:
    """Add every changed attempt. Call with the enrolment locked. Safe to run twice."""
    db.flush()
    now = utcnow()
    all_ = repo.attempts(db, enrolment.id, lock=True)
    changed = {a.step_key for a in all_ if a.counted_at is None}
    if changed:
        have = dict(repo.progress(db, [enrolment.id]).get(enrolment.id, {}))
        for key in changed:
            own = [a for a in all_ if a.step_key == key]
            row = have.get(key)
            if row is None:
                row = StepProgress(tenant_id=db.tenant_id, enrolment_id=enrolment.id, step_key=key)
                db.add(row)
            scores = [a.score for a in own if a.score is not None]
            if row.best_score is not None:
                scores.append(row.best_score)
            row.best_score = max(scores, default=None)
            row.seconds = sum(a.seconds for a in own)
            if row.completed_at is None and any(succeeded(a) for a in own):
                row.completed_at = now
                outcomes.step_completed(db, enrolment, key)
            for a in own:
                a.counted_at = now
        db.flush()
    complete(db, enrolment)


def complete(db: TenantSession, enrolment: Enrolment) -> None:
    """Finish the course when every required step of the person's own version is done."""
    if enrolment.completed_at or enrolment.version_id is None:
        return
    done = done_keys(repo.progress(db, [enrolment.id]).get(enrolment.id, {}))
    required = {s.key for s in repo.steps(db, [enrolment.version_id]) if s.required}
    if not required or required - done:
        return
    enrolment.completed_at = utcnow()
    version = repo.one(db, CourseVersion, enrolment.version_id)
    audit.record(
        db, "enrolment.completed", entity_type="enrolment", entity_id=str(enrolment.id),
        actor_ref=None, course_id=str(enrolment.course_id), number=version.number if version else 0,
    )  # fmt: skip
    db.flush()
    if version:
        outcomes.course_completed(db, enrolment, version)


def count_waiting(db: TenantSession) -> None:
    """Worker: packages report through the gateway, which cannot count progress itself."""
    for enrolment_id in repo.uncounted(db):
        enrolment = repo.one(db, Enrolment, enrolment_id, lock=True)
        if enrolment:
            count(db, enrolment)


def locked_steps(
    version: CourseVersion, steps: Iterable[CourseStep], done: set[uuid.UUID]
) -> set[uuid.UUID]:
    """In an ordered course a step waits for the required steps before it."""
    if not version.ordered:
        return set()
    out, waiting = set(), False
    for x in steps:
        if waiting and x.key not in done:
            out.add(x.key)
        waiting = waiting or (x.required and x.key not in done)
    return out
