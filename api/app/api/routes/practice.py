from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentPrincipal, requires
from app.core.security import Capability
from app.models import Scenario
from app.services import practice

router = APIRouter(prefix="/scenarios", tags=["practice"])

VariantName = Literal["guided", "independent"]


class ScenarioIn(BaseModel):
    scenario_key: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=300)
    task_id: str | None = None
    linked_object_key: str | None = None
    definition: dict[str, Any]


class AttemptIn(BaseModel):
    variant: VariantName
    choice_id: str
    hints_used: int = Field(default=0, ge=0)
    language: str = Field(default="en", max_length=8)


@router.get("")
def list_scenarios(db: DB, principal: CurrentPrincipal) -> list[dict]:
    rows = db.scalars(
        select(Scenario)
        .where(Scenario.tenant_id == principal.tenant_id, Scenario.active)
        .order_by(Scenario.title)
    ).all()
    return [
        {
            "id": s.id,
            "scenario_key": s.scenario_key,
            "version": s.version,
            "title": s.title,
            "task_id": s.task_id,
            "linked_object_key": s.linked_object_key,
            "languages": practice.languages_of(s),
            "synthetic": s.synthetic,
        }
        for s in rows
    ]


@router.post("", status_code=201)
def create_scenario(body: ScenarioIn, db: DB, principal: CurrentPrincipal) -> dict:
    scenario = practice.create_scenario(db, principal, **body.model_dump())
    return {"id": scenario.id, "version": scenario.version}


@router.get("/{scenario_id}/definition", dependencies=[requires(Capability.SCENARIO_MANAGE)])
def get_definition(scenario_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    """The full authored scenario, including which choices meet which rules, for editing."""
    s = practice.get_scenario(db, principal.tenant_id, scenario_id)
    return {
        "id": s.id,
        "scenario_key": s.scenario_key,
        "version": s.version,
        "title": s.title,
        "task_id": s.task_id,
        "linked_object_key": s.linked_object_key,
        "definition": s.definition,
    }


@router.get("/{scenario_id}/{variant}")
def get_variant(
    scenario_id: str,
    variant: VariantName,
    db: DB,
    principal: CurrentPrincipal,
    language: str = "en",
) -> dict:
    return practice.public_view(
        practice.get_scenario(db, principal.tenant_id, scenario_id), variant, language
    )


@router.post("/{scenario_id}/attempts", status_code=201)
def attempt(scenario_id: str, body: AttemptIn, db: DB, principal: CurrentPrincipal) -> dict:
    scenario = practice.get_scenario(db, principal.tenant_id, scenario_id)
    return practice.attempt(
        db, principal, scenario, body.variant, body.choice_id, body.hints_used, body.language
    )
