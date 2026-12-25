"""Test cases, test runs and defects, for the people who make and check the work in Swift."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import quality as s
from app.schemas.knowledge import RowVersion
from app.schemas.learn import Made
from app.services.studio import defects, testing

router = APIRouter(prefix="/api", tags=["quality"])
TEAM = needs(Cap.PROJECT_MANAGE, Cap.STORYBOARD_EDIT, Cap.QA_SIGNOFF, Cap.MEDIA_PRODUCE)
QA = needs(Cap.QA_SIGNOFF)
MANAGE = needs(Cap.PROJECT_MANAGE)


@router.get("/deliverables/{deliverable_id}/quality", dependencies=TEAM)
def overview(deliverable_id: uuid.UUID, who: CurrentUser, db: DB) -> s.QualityOut:
    return testing.overview(db, who, deliverable_id)


@router.post("/deliverables/{deliverable_id}/test-cases", status_code=201, dependencies=QA)
def add_case(deliverable_id: uuid.UUID, body: s.CaseIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=testing.add_case(db, who, deliverable_id, body))


@router.put("/test-cases/{case_id}", status_code=204, dependencies=QA)
def change_case(case_id: uuid.UUID, body: s.CaseChange, db: DB) -> None:
    testing.change_case(db, case_id, body)


@router.delete("/test-cases/{case_id}", status_code=204, dependencies=QA)
def retire_case(case_id: uuid.UUID, row_version: RowVersion, who: CurrentUser, db: DB) -> None:
    testing.retire_case(db, who, case_id, row_version)


@router.post("/builds/{build_id}/test-runs", status_code=201, dependencies=QA)
def start_run(build_id: uuid.UUID, body: s.RunIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=testing.start(db, who, build_id, body))


@router.get("/test-runs/{run_id}", dependencies=TEAM)
def run(run_id: uuid.UUID, who: CurrentUser, db: DB) -> s.TestRunOut:
    return testing.run_shown(db, who, run_id)


@router.put("/test-runs/{run_id}/results/{case_id}", status_code=204, dependencies=QA)
def record(
    run_id: uuid.UUID, case_id: uuid.UUID, body: s.ResultIn, who: CurrentUser, db: DB
) -> None:
    testing.record(db, who, run_id, case_id, body)


@router.post("/test-runs/{run_id}/finish", status_code=204, dependencies=QA)
def finish_run(run_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    testing.finish(db, who, run_id)


@router.post("/builds/{build_id}/defects", status_code=201, dependencies=TEAM)
def report(build_id: uuid.UUID, body: s.DefectNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=defects.report(db, who, build_id, body).id)


@router.get("/defects/{defect_id}", dependencies=TEAM)
def defect(defect_id: uuid.UUID, who: CurrentUser, db: DB) -> s.DefectOut:
    return defects.shown(db, who, defect_id)


@router.post("/defects/{defect_id}/steps", status_code=204, dependencies=TEAM)
def step(defect_id: uuid.UUID, body: s.DefectStep, who: CurrentUser, db: DB) -> None:
    defects.step(db, who, defect_id, body)


@router.put("/defects/{defect_id}/severity", status_code=204, dependencies=TEAM)
def set_severity(defect_id: uuid.UUID, body: s.SeverityIn, who: CurrentUser, db: DB) -> None:
    defects.set_severity(db, who, defect_id, body)


@router.post("/defects/{defect_id}/notes", status_code=204, dependencies=TEAM)
def note(defect_id: uuid.UUID, body: s.DefectNote, who: CurrentUser, db: DB) -> None:
    defects.note(db, who, defect_id, body)


@router.post("/defects/{defect_id}/task", status_code=204, dependencies=MANAGE)
def plan(defect_id: uuid.UUID, body: s.DefectTask, who: CurrentUser, db: DB) -> None:
    defects.plan(db, who, defect_id, body)
