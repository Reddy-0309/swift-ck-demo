"""Who learns what: people on a course, groups, paths, rules and imports."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import learn as s
from app.services.learn import enrolment, grading

router = APIRouter(prefix="/api", tags=["enrolment"])
MANAGE = needs(Cap.ENROLMENT_MANAGE)
GRADE = needs(Cap.ASSIGNMENT_GRADE)


@router.get("/courses/{course_id}/people", dependencies=MANAGE)
def people(course_id: uuid.UUID, db: DB) -> list[s.LearnerRow]:
    return enrolment.roster(db, course_id)


@router.post("/courses/{course_id}/people", dependencies=MANAGE)
def add_people(course_id: uuid.UUID, body: s.EnrolIn, who: CurrentUser, db: DB) -> s.EnrolledOut:
    return enrolment.enrol_many(db, who, course_id, body)


@router.put("/enrolments/{enrolment_id}", status_code=204, dependencies=MANAGE)
def change_due(enrolment_id: uuid.UUID, body: s.DueIn, who: CurrentUser, db: DB) -> None:
    enrolment.set_due(db, who, enrolment_id, body.due_on)


@router.delete("/enrolments/{enrolment_id}", status_code=204, dependencies=MANAGE)
def remove_person(enrolment_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    enrolment.remove(db, who, enrolment_id)


@router.post("/attempt-flags/{flag_id}/review", status_code=204, dependencies=MANAGE)
def review_flag(flag_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    enrolment.review_flag(db, who, flag_id)


@router.post("/enrolments/import", dependencies=MANAGE)
def import_people(body: s.ImportIn, who: CurrentUser, db: DB) -> s.ImportOut:
    """With ``dry_run`` nothing changes. A file with one wrong row changes nothing either."""
    return enrolment.import_csv(db, who, body.csv, dry_run=body.dry_run)


@router.get("/directory", dependencies=MANAGE)
def directory(db: DB) -> list[s.PersonOut]:
    return enrolment.directory(db)


# ---------------------------------------------------------------------------- groups


@router.get("/groups", dependencies=needs(Cap.ENROLMENT_MANAGE, Cap.COURSE_MANAGE))
def groups(db: DB) -> list[s.GroupOut]:
    return enrolment.groups(db)


@router.post("/groups", status_code=201, dependencies=MANAGE)
def new_group(body: s.GroupIn, who: CurrentUser, db: DB) -> s.Made:
    return s.Made(id=enrolment.save_group(db, who, None, body))


@router.put("/groups/{group_id}", dependencies=MANAGE)
def change_group(group_id: uuid.UUID, body: s.GroupIn, who: CurrentUser, db: DB) -> s.Made:
    return s.Made(id=enrolment.save_group(db, who, group_id, body))


@router.delete("/groups/{group_id}", status_code=204, dependencies=MANAGE)
def delete_group(group_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    enrolment.delete_group(db, who, group_id)


# ---------------------------------------------------------------------------- paths


@router.get("/paths", dependencies=MANAGE)
def paths(db: DB) -> list[s.PathOut]:
    return enrolment.paths(db)


@router.post("/paths", status_code=201, dependencies=MANAGE)
def new_path(body: s.PathIn, who: CurrentUser, db: DB) -> s.Made:
    return s.Made(id=enrolment.save_path(db, who, None, body))


@router.put("/paths/{path_id}", dependencies=MANAGE)
def change_path(path_id: uuid.UUID, body: s.PathIn, who: CurrentUser, db: DB) -> s.Made:
    return s.Made(id=enrolment.save_path(db, who, path_id, body))


@router.post("/paths/{path_id}/people", dependencies=MANAGE)
def add_to_path(path_id: uuid.UUID, body: s.EnrolIn, who: CurrentUser, db: DB) -> s.EnrolledOut:
    return enrolment.enrol_on_path(db, who, path_id, body)


# ---------------------------------------------------------------------------- standing rules


@router.get("/enrolment-rules", dependencies=MANAGE)
def rules(db: DB) -> list[s.RuleOut]:
    return [s.RuleOut.model_validate(r) for r in enrolment.rules(db)]


@router.post("/enrolment-rules/match", dependencies=MANAGE)
def try_rule(body: s.RuleIn, db: DB) -> s.RuleMatch:
    """Who the rule would add, before anyone saves it."""
    return enrolment.rule_matches(db, body)


@router.post("/enrolment-rules", status_code=201, dependencies=MANAGE)
def new_rule(body: s.RuleIn, who: CurrentUser, db: DB) -> s.Made:
    return s.Made(id=enrolment.save_rule(db, who, None, body).id)


@router.put("/enrolment-rules/{rule_id}", dependencies=MANAGE)
def change_rule(rule_id: uuid.UUID, body: s.RuleIn, who: CurrentUser, db: DB) -> s.Made:
    return s.Made(id=enrolment.save_rule(db, who, rule_id, body).id)


@router.delete("/enrolment-rules/{rule_id}", status_code=204, dependencies=MANAGE)
def delete_rule(rule_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    enrolment.delete_rule(db, who, rule_id)


# ---------------------------------------------------------------------------- grading


@router.get("/submissions", dependencies=GRADE)
def submissions(who: CurrentUser, db: DB, graded: bool = False) -> list[s.SubmissionOut]:
    """Only from people in the groups that the caller teaches."""
    return grading.waiting(db, who, graded=graded)


@router.post("/submissions/{submission_id}/grade", status_code=204, dependencies=GRADE)
def grade(submission_id: uuid.UUID, body: s.Grade, who: CurrentUser, db: DB) -> None:
    grading.grade(db, who, submission_id, body)
