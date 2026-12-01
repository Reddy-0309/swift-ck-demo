"""Organisations (Swift and its clients), programmes and the Swift-wide portfolio."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, CurrentPrincipal, requires
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.security import Capability
from app.models import (
    AnalyticsEvent,
    ContextCode,
    ContextKind,
    Organisation,
    OrgKind,
    ProgrammeModule,
    utcnow,
)
from app.services import programmes
from app.services.common import audit

router = APIRouter(tags=["organisations"])


def _brief(o: Organisation) -> dict[str, Any]:
    return {
        "key": o.key,
        "name": o.name,
        "short_name": o.short_name,
        "kind": o.kind.value,
        "industry": o.industry,
        "colour": o.colour,
        "languages": o.languages,
        "delivery_model": o.delivery_model,
        "maturity": o.maturity,
        "workforce": o.workforce,
    }


@router.get("/orgs")
def list_orgs(db: DB, principal: CurrentPrincipal) -> list[dict]:
    """Swift staff see every client; everyone else sees only their own organisation."""
    stmt = select(Organisation).where(Organisation.active).order_by(Organisation.name)
    if principal.is_swift_staff:
        stmt = stmt.where(Organisation.kind == OrgKind.CLIENT)
    else:
        stmt = stmt.where(Organisation.key == principal.home_org)
    return [_brief(o) for o in db.scalars(stmt)]


@router.get("/orgs/current", dependencies=[requires(Capability.KNOWLEDGE_READ)])
def current_org(db: DB, principal: CurrentPrincipal) -> dict:
    org = db.get(Organisation, principal.tenant_id)
    if org is None:
        raise NotFound("Organisation not found")
    return programmes.org_overview(db, org)


class OrgIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9-]{2,40}$")
    name: str = Field(min_length=2, max_length=200)
    short_name: str = Field(min_length=2, max_length=100)
    industry: str = ""
    location: str = ""
    sponsor: str = ""
    delivery_model: str = Field(default="A", pattern="^[AB]$")
    maturity: str = Field(default="knowledge", pattern="^(knowledge|competency|dynamic)$")
    languages: list[str] = ["en"]
    colour: str = Field(default="#2457a6", pattern=r"^#[0-9a-fA-F]{6}$")


@router.post("/orgs", status_code=201, dependencies=[requires(Capability.ORG_MANAGE)])
def create_org(body: OrgIn, db: DB, principal: CurrentPrincipal) -> dict:
    if not principal.is_swift_staff:
        raise Forbidden("Only Swift staff create client organisations")
    if db.get(Organisation, body.key):
        raise Conflict(f"Organisation '{body.key}' already exists")
    org = Organisation(kind=OrgKind.CLIENT, **body.model_dump())
    db.add(org)
    audit(
        db,
        actor=principal,
        tenant_id=org.key,
        action="org.created",
        entity_type="organisation",
        entity_id=org.key,
    )
    return _brief(org)


@router.get("/portfolio", dependencies=[requires(Capability.PORTFOLIO_VIEW)])
def portfolio(db: DB, principal: CurrentPrincipal) -> dict:
    """Swift-wide view: one row per client, from the same governed state the client sees."""
    if not principal.is_swift_staff:
        raise Forbidden("The portfolio is for Swift staff")
    since = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    from datetime import timedelta

    since -= timedelta(days=30)
    rows = []
    for org in db.scalars(
        select(Organisation)
        .where(Organisation.kind == OrgKind.CLIENT, Organisation.active)
        .order_by(Organisation.name)
    ):
        overview = programmes.org_overview(db, org)
        views = db.scalar(
            select(func.count())
            .select_from(AnalyticsEvent)
            .where(
                AnalyticsEvent.tenant_id == org.key,
                AnalyticsEvent.event_name == "knowledge.viewed",
                AnalyticsEvent.occurred_at >= since,
            )
        )
        modules = [m for p in overview["programmes"] for m in p["modules"]]
        rows.append(
            {
                **_brief(org),
                "counts": overview["counts"],
                "modules": len(modules),
                "ready_modules": sum(1 for m in modules if m["status"] == "ready"),
                "views_30d": views or 0,
                "latest_package": overview["latest_package"],
            }
        )
    return {"organisations": rows}


# ---------------------------------------------------------------- programmes


class ModuleIn(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    titles: dict[str, str]
    minutes: int = Field(default=15, ge=1, le=600)
    format: str = "Interactive lesson"
    object_keys: list[str] = []
    task_ids: list[str] = []
    scenario_keys: list[str] = []


class ProgrammeIn(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=2, max_length=300)
    summary: str = ""
    lms_note: str = ""
    modules: list[ModuleIn] = []


class LinkIn(BaseModel):
    object_keys: list[str]


@router.get("/programmes", dependencies=[requires(Capability.KNOWLEDGE_READ)])
def list_programmes(db: DB, principal: CurrentPrincipal) -> list[dict]:
    return programmes.list_programmes(db, principal.tenant_id)


@router.post("/programmes", status_code=201, dependencies=[requires(Capability.PROGRAMME_MANAGE)])
def create_programme(body: ProgrammeIn, db: DB, principal: CurrentPrincipal) -> dict:
    p = programmes.create_programme(
        db, principal, **{**body.model_dump(), "modules": [m.model_dump() for m in body.modules]}
    )
    db.flush()
    return next(x for x in programmes.list_programmes(db, principal.tenant_id) if x["id"] == p.id)


@router.post(
    "/programmes/{programme_id}/modules",
    status_code=201,
    dependencies=[requires(Capability.PROGRAMME_MANAGE)],
)
def add_module(programme_id: str, body: ModuleIn, db: DB, principal: CurrentPrincipal) -> dict:
    p = programmes.get_programme(db, principal.tenant_id, programme_id)
    programmes.add_module(db, principal, p, **body.model_dump())
    db.flush()
    return next(x for x in programmes.list_programmes(db, principal.tenant_id) if x["id"] == p.id)


@router.put(
    "/programmes/{programme_id}/modules/{module_id}/knowledge",
    dependencies=[requires(Capability.PROGRAMME_MANAGE)],
)
def link_module(
    programme_id: str, module_id: str, body: LinkIn, db: DB, principal: CurrentPrincipal
) -> dict:
    p = programmes.get_programme(db, principal.tenant_id, programme_id)
    module = db.get(ProgrammeModule, module_id)
    if module is None or module.programme_id != p.id:
        raise NotFound("Module not found")
    programmes.link_objects(db, principal, module, body.object_keys)
    db.flush()
    return next(x for x in programmes.list_programmes(db, principal.tenant_id) if x["id"] == p.id)


# ------------------------------------------------------------------ context catalogue


class CodeIn(BaseModel):
    kind: ContextKind
    code: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{1,63}$")
    label: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=1000)


def _code_view(c: ContextCode) -> dict[str, Any]:
    return {
        "id": c.id,
        "kind": c.kind.value,
        "code": c.code,
        "label": c.label,
        "description": c.description,
    }


@router.get("/context-codes", dependencies=[requires(Capability.KNOWLEDGE_READ)])
def list_context_codes(db: DB, principal: CurrentPrincipal) -> list[dict[str, Any]]:
    """The tasks, jobs, equipment and situations this organisation's guides can apply to."""
    rows = db.scalars(
        select(ContextCode)
        .where(ContextCode.tenant_id == principal.tenant_id)
        .order_by(ContextCode.kind, ContextCode.label)
    ).all()
    return [_code_view(c) for c in rows]


@router.post("/context-codes", status_code=201, dependencies=[requires(Capability.ORG_MANAGE)])
def create_context_code(body: CodeIn, db: DB, principal: CurrentPrincipal) -> dict[str, Any]:
    exists = db.scalar(
        select(ContextCode.id).where(
            ContextCode.tenant_id == principal.tenant_id,
            ContextCode.kind == body.kind,
            ContextCode.code == body.code,
        )
    )
    if exists:
        raise Conflict(f"'{body.code}' already exists for {body.kind.value}")
    row = ContextCode(tenant_id=principal.tenant_id, **body.model_dump())
    db.add(row)
    db.flush()
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="context_code.created",
        entity_type="context_code",
        entity_id=row.id,
        kind=body.kind.value,
        code=body.code,
    )
    return _code_view(row)
