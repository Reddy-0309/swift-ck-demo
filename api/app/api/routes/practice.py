"""Practice scenarios and readiness. No model is reachable from here (invariant 10)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DB, CurrentUser, HomeDB, needs
from app.core.capabilities import Cap
from app.schemas import practice as p
from app.schemas.learn import Made
from app.services.practice import attempts, readiness, scenarios

router = APIRouter(prefix="/api", tags=["practice"])
WRITE = needs(Cap.SCENARIO_MANAGE)
REVIEW = needs(Cap.VERSION_REVIEW)
EITHER = needs(Cap.SCENARIO_MANAGE, Cap.VERSION_REVIEW)
#: People practise in their own organisation, never in one that they are visiting.
PRACTISE = needs(Cap.PRACTICE_ATTEMPT, home_only=True)
OVERVIEW = needs(Cap.COURSE_MANAGE, Cap.PROJECT_MANAGE, Cap.VERSION_REVIEW, Cap.ANALYTICS_VIEW)
Language = Annotated[str, Query(min_length=2, max_length=8)]


@router.get("/scenarios", dependencies=EITHER)
def listing(db: DB) -> list[p.ScenarioListed]:
    return scenarios.listing(db)


@router.post("/scenarios", status_code=201, dependencies=WRITE)
def create(body: p.ScenarioNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=scenarios.create(db, who, body))


@router.get("/scenario-guides", dependencies=EITHER)
def citable(db: DB, language: Language) -> list[p.GuideBlocks]:
    """The approved words that a rule can cite."""
    return scenarios.citable(db, language)


@router.get("/scenarios/{scenario_id}", dependencies=EITHER)
def shown(scenario_id: uuid.UUID, who: CurrentUser, db: DB) -> p.ScenarioOut:
    return scenarios.shown(db, who, scenario_id)


@router.post("/scenarios/{scenario_id}/versions", status_code=201, dependencies=WRITE)
def new_draft(scenario_id: uuid.UUID, who: CurrentUser, db: DB) -> Made:
    return Made(id=scenarios.new_draft(db, who, scenario_id))


@router.put("/scenario-versions/{version_id}", status_code=204, dependencies=WRITE)
def save(version_id: uuid.UUID, body: p.VersionSave, who: CurrentUser, db: DB) -> None:
    scenarios.save(db, who, version_id, body)


@router.post("/scenario-versions/{version_id}/submit", status_code=204, dependencies=WRITE)
def submit(version_id: uuid.UUID, body: p.ScenarioMoved, who: CurrentUser, db: DB) -> None:
    scenarios.submit(db, who, version_id, body.row_version)


@router.post("/scenario-versions/{version_id}/recall", status_code=204, dependencies=WRITE)
def recall(version_id: uuid.UUID, body: p.ScenarioMoved, who: CurrentUser, db: DB) -> None:
    scenarios.recall(db, who, version_id, body.row_version)


@router.post("/scenario-versions/{version_id}/decision", status_code=204, dependencies=REVIEW)
def decide(version_id: uuid.UUID, body: p.ScenarioDecision, who: CurrentUser, db: DB) -> None:
    scenarios.decide(db, who, version_id, body)


@router.post("/scenario-versions/{version_id}/withdraw", status_code=204, dependencies=EITHER)
def withdraw(version_id: uuid.UUID, body: p.ScenarioMoved, who: CurrentUser, db: DB) -> None:
    scenarios.withdraw(db, who, version_id, body.row_version)


@router.post("/scenario-versions/{version_id}/try", dependencies=EITHER)
def try_out(version_id: uuid.UUID, body: p.TryOut, who: CurrentUser, db: DB) -> p.AttemptOut:
    """Walk through a version without keeping an attempt."""
    return attempts.tried(db, who, version_id, body)


# ---------------------------------------------------------------------------- practising


@router.get("/practice", dependencies=PRACTISE)
def home(who: CurrentUser, db: HomeDB) -> list[p.PracticeCard]:
    return attempts.home(db, who)


@router.post("/practice/{scenario_id}/attempts", status_code=201, dependencies=PRACTISE)
def start(scenario_id: uuid.UUID, body: p.AttemptNew, who: CurrentUser, db: HomeDB) -> p.AttemptOut:
    return attempts.start(db, who, scenario_id, body.mode)


@router.get("/practice/attempts/{attempt_id}", dependencies=PRACTISE)
def attempt(attempt_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> p.AttemptOut:
    return attempts.shown(db, who, attempt_id)


@router.post("/practice/attempts/{attempt_id}/hint", dependencies=PRACTISE)
def hint(attempt_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> p.AttemptOut:
    return attempts.hint(db, who, attempt_id)


@router.post("/practice/attempts/{attempt_id}/choice", dependencies=PRACTISE)
def choose(attempt_id: uuid.UUID, body: p.Choose, who: CurrentUser, db: HomeDB) -> p.AttemptOut:
    return attempts.choose(db, who, attempt_id, body.choice, body.after)


# ---------------------------------------------------------------------------- readiness


@router.get("/readiness", dependencies=OVERVIEW)
def ready(db: DB) -> p.Readiness:
    return readiness.overview(db)
