"""What training changed. No model is reachable from here (invariant 10)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DB, CurrentUser, HomeDB, needs
from app.core.capabilities import Cap
from app.schemas import impact as s
from app.schemas.learn import Made
from app.schemas.localisation import FileOut
from app.services.impact import kpis, publishing, reports, surveys, team

router = APIRouter(prefix="/api", tags=["impact"])
WRITE = needs(Cap.COURSE_MANAGE)
VIEW = needs(Cap.ANALYTICS_VIEW)
FIGURES = needs(Cap.REPORT_EXPORT)
#: People learn in their own organisation, and lead a team only there.
LEARN = needs(Cap.COURSE_LEARN, home_only=True)
TEAM = needs(Cap.TEAM_VIEW, home_only=True)
OBSERVE = needs(Cap.OBSERVATION_RECORD, home_only=True)
NUDGE = needs(Cap.LEARNER_NUDGE, home_only=True)
Quarter = Annotated[s.Quarter | None, Query()]


@router.get("/impact", dependencies=VIEW)
def overview(db: DB, quarter: Quarter = None) -> s.ImpactOverview:
    return reports.overview(db, quarter)


@router.get("/impact/courses/{course_id}", dependencies=VIEW)
def course(course_id: uuid.UUID, db: DB, quarter: Quarter = None) -> s.CourseReport:
    return reports.course(db, course_id, quarter)


# ---------------------------------------------------------------------------- surveys


@router.get("/courses/{course_id}/survey", dependencies=WRITE)
def survey(course_id: uuid.UUID, db: DB) -> s.SurveyOut | None:
    return surveys.shown(db, course_id)


@router.put("/courses/{course_id}/survey", dependencies=WRITE)
def save_survey(course_id: uuid.UUID, body: s.SurveyIn, who: CurrentUser, db: DB) -> s.SurveyOut:
    return surveys.save(db, who, course_id, body)


@router.get("/learn/courses/{course_id}/survey", dependencies=LEARN)
def my_survey(course_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> s.SurveyForMe:
    return surveys.mine(db, who, course_id)


@router.post("/learn/courses/{course_id}/survey", status_code=204, dependencies=LEARN)
def answer_survey(course_id: uuid.UUID, body: s.SurveyReply, who: CurrentUser, db: HomeDB) -> None:
    surveys.answer(db, who, course_id, body)


# ---------------------------------------------------------------------------- the team


@router.get("/team", dependencies=TEAM)
def my_team(who: CurrentUser, db: HomeDB) -> list[s.Teammate]:
    return team.team(db, who)


@router.post("/team/nudges/{enrolment_id}", status_code=204, dependencies=NUDGE)
def nudge(enrolment_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> None:
    team.nudge(db, who, enrolment_id)


@router.get("/team/{user_id}/observations", dependencies=OBSERVE)
def observations(user_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> list[s.ObservationOut]:
    return team.observations(db, who, user_id)


@router.post("/team/observations", status_code=201, dependencies=OBSERVE)
def observe(body: s.ObservationIn, who: CurrentUser, db: HomeDB) -> Made:
    return Made(id=team.observe(db, who, body))


@router.get("/checklists", dependencies=needs(Cap.COURSE_MANAGE, Cap.OBSERVATION_RECORD))
def checklists(db: DB) -> list[s.ChecklistOut]:
    return team.checklists(db)


@router.post("/checklists", status_code=201, dependencies=WRITE)
def new_checklist(body: s.ChecklistIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=team.save_checklist(db, who, body))


@router.put("/checklists/{checklist_id}", status_code=204, dependencies=WRITE)
def change_checklist(
    checklist_id: uuid.UUID, body: s.ChecklistChange, who: CurrentUser, db: DB
) -> None:
    team.save_checklist(db, who, body, checklist_id)


@router.delete("/checklists/{checklist_id}", status_code=204, dependencies=WRITE)
def archive_checklist(checklist_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    team.archive_checklist(db, who, checklist_id)


# ---------------------------------------------------------------------------- reports as files


@router.get("/impact/reports", dependencies=VIEW)
def report_list(db: DB) -> list[s.ReportOut]:
    return publishing.listing(db)


@router.post("/impact/reports", status_code=201, dependencies=FIGURES)
def new_report(body: s.ReportNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=publishing.request(db, who, body.quarter))


@router.post("/impact/reports/{report_id}/link", dependencies=FIGURES)
def report_link(report_id: uuid.UUID, who: CurrentUser, db: DB) -> s.ReportLink:
    return s.ReportLink(url=publishing.link(db, who, report_id))


@router.post("/impact/table", dependencies=FIGURES)
def report_table(body: s.ReportNew, who: CurrentUser, db: DB) -> FileOut:
    return publishing.table(db, who, body.quarter)


@router.get("/impact/readers", dependencies=FIGURES)
def report_readers(db: DB) -> list[s.ReportReaderOut]:
    return publishing.reader_list(db)


@router.put("/impact/readers", status_code=204, dependencies=FIGURES)
def choose_readers(body: s.ReportReadersIn, who: CurrentUser, db: DB) -> None:
    publishing.choose_readers(db, who, body.user_ids)


# ---------------------------------------------------------------------------- business figures


@router.get("/kpis", dependencies=VIEW)
def kpi_list(db: DB) -> list[s.KpiOut]:
    return kpis.listing(db)


@router.post("/kpis", status_code=201, dependencies=FIGURES)
def new_kpi(body: s.KpiIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=kpis.save(db, who, body, None))


@router.put("/kpis/{kpi_id}", status_code=204, dependencies=FIGURES)
def change_kpi(kpi_id: uuid.UUID, body: s.KpiChange, who: CurrentUser, db: DB) -> None:
    kpis.save(db, who, body, kpi_id)


@router.post("/kpis/import", dependencies=FIGURES)
def import_kpis(body: s.KpiFile, who: CurrentUser, db: DB) -> s.KpiImported:
    return kpis.import_csv(db, who, body.text, dry_run=body.dry_run)
