"""E-learning programmes and the knowledge behind each module.

Swift builds courses for client organisations. A module lists the knowledge objects (by
stable key) and practice scenarios that teach and support its tasks, so the readiness of a
course is computed from the governed state of its knowledge rather than typed in by hand.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.security import Principal
from app.models import (
    KnowledgeObject,
    KnowledgePackage,
    ObjectVersion,
    Organisation,
    Programme,
    ProgrammeModule,
    Scenario,
    VariantState,
    VersionState,
)
from app.services.common import audit

LIVE = {VersionState.PUBLISHED}
RETIRED = {VersionState.SUPERSEDED, VersionState.WITHDRAWN}


def current_versions(db: Session, tenant_id: str) -> dict[str, ObjectVersion]:
    """The version of each object that matters now: the live one, else the newest."""
    rows = db.scalars(
        select(ObjectVersion)
        .join(KnowledgeObject)
        .options(selectinload(ObjectVersion.variants), selectinload(ObjectVersion.knowledge_object))
        .where(KnowledgeObject.tenant_id == tenant_id)
        .order_by(ObjectVersion.version)
    ).all()
    best: dict[str, ObjectVersion] = {}
    for v in rows:
        key = v.knowledge_object.object_key
        cur = best.get(key)
        if (
            cur is None
            or v.state == VersionState.PUBLISHED
            or (cur.state != VersionState.PUBLISHED and v.version > cur.version)
        ):
            best[key] = v
    return best


def module_view(
    m: ProgrammeModule, current: dict[str, ObjectVersion], scenarios: set[str]
) -> dict[str, Any]:
    guides = []
    for key in m.object_keys:
        v = current.get(key)
        if v is None:
            continue
        variant = v.source_variant
        guides.append(
            {
                "object_key": key,
                "object_id": v.object_id,
                "version": v.version,
                "state": v.state.value,
                "title": variant.title if variant else key,
                "risk_class": v.effective_risk.value,
                "distribution_class": v.distribution_class.value if v.distribution_class else None,
                "languages": {
                    x.language: x.state.value for x in v.variants if x.state != VariantState.DRAFT
                },
            }
        )
    live_keys = {g["object_key"] for g in guides if g["state"] == VersionState.PUBLISHED.value}
    missing = [k for k in m.object_keys if k not in live_keys]
    if not m.object_keys or len(missing) == len(m.object_keys):
        status = "gap"
    elif missing:
        status = "partial"
    else:
        status = "ready"
    return {
        "id": m.id,
        "code": m.code,
        "ordinal": m.ordinal,
        "titles": m.titles,
        "minutes": m.minutes,
        "format": m.format,
        "object_keys": m.object_keys,
        "task_ids": m.task_ids,
        "scenario_keys": m.scenario_keys,
        "guides": guides,
        "missing": missing,
        "scenarios": sum(1 for k in m.scenario_keys if k in scenarios),
        "status": status,
    }


def _active_scenarios(db: Session, tenant_id: str) -> set[str]:
    return set(
        db.scalars(
            select(Scenario.scenario_key).where(Scenario.tenant_id == tenant_id, Scenario.active)
        )
    )


def list_programmes(db: Session, tenant_id: str) -> list[dict[str, Any]]:
    current = current_versions(db, tenant_id)
    scenarios = _active_scenarios(db, tenant_id)
    rows = db.scalars(
        select(Programme)
        .options(selectinload(Programme.modules))
        .where(Programme.tenant_id == tenant_id)
        .order_by(Programme.code)
    ).all()
    out = []
    for p in rows:
        modules = [module_view(m, current, scenarios) for m in p.modules]
        out.append(
            {
                "id": p.id,
                "code": p.code,
                "title": p.title,
                "summary": p.summary,
                "lms_note": p.lms_note,
                "status": p.status,
                "modules": modules,
                "ready_modules": sum(1 for m in modules if m["status"] == "ready"),
            }
        )
    return out


def get_programme(db: Session, tenant_id: str, programme_id: str) -> Programme:
    p = db.get(Programme, programme_id)
    if p is None or p.tenant_id != tenant_id:
        raise NotFound("Programme not found")
    return p


def create_programme(
    db: Session,
    principal: Principal,
    *,
    code: str,
    title: str,
    summary: str = "",
    lms_note: str = "",
    modules: list[dict[str, Any]] | None = None,
) -> Programme:
    if db.scalar(
        select(Programme.id).where(
            Programme.tenant_id == principal.tenant_id, Programme.code == code
        )
    ):
        raise Conflict(f"Programme '{code}' already exists")
    p = Programme(
        tenant_id=principal.tenant_id,
        code=code,
        title=title,
        summary=summary,
        lms_note=lms_note,
        created_by=principal.user_id,
    )
    db.add(p)
    db.flush()
    for i, m in enumerate(modules or []):
        add_module(db, principal, p, ordinal=i, **m)
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="programme.created",
        entity_type="programme",
        entity_id=p.id,
        code=code,
    )
    return p


def add_module(
    db: Session,
    principal: Principal,
    programme: Programme,
    *,
    code: str,
    titles: dict[str, str],
    ordinal: int | None = None,
    minutes: int = 15,
    format: str = "Interactive lesson",
    object_keys: list[str] | None = None,
    task_ids: list[str] | None = None,
    scenario_keys: list[str] | None = None,
) -> ProgrammeModule:
    if "en" not in titles or not titles["en"].strip():
        raise ValidationFailed("A module needs an English title")
    if any(m.code == code for m in programme.modules):
        raise Conflict(f"Module '{code}' already exists in {programme.code}")
    known = set(
        db.scalars(
            select(KnowledgeObject.object_key).where(
                KnowledgeObject.tenant_id == principal.tenant_id
            )
        )
    )
    unknown = [k for k in (object_keys or []) if k not in known]
    if unknown:
        raise ValidationFailed(f"Unknown knowledge objects: {', '.join(unknown)}")
    m = ProgrammeModule(
        programme_id=programme.id,
        tenant_id=principal.tenant_id,
        code=code,
        ordinal=len(programme.modules) if ordinal is None else ordinal,
        titles=titles,
        minutes=minutes,
        format=format,
        object_keys=object_keys or [],
        task_ids=task_ids or [],
        scenario_keys=scenario_keys or [],
    )
    db.add(m)
    programme.modules.append(m)
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="programme.module_added",
        entity_type="programme",
        entity_id=programme.id,
        module=code,
    )
    return m


def link_objects(
    db: Session, principal: Principal, module: ProgrammeModule, object_keys: list[str]
) -> ProgrammeModule:
    known = set(
        db.scalars(
            select(KnowledgeObject.object_key).where(
                KnowledgeObject.tenant_id == principal.tenant_id
            )
        )
    )
    unknown = [k for k in object_keys if k not in known]
    if unknown:
        raise ValidationFailed(f"Unknown knowledge objects: {', '.join(unknown)}")
    module.object_keys = list(dict.fromkeys(object_keys))
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="programme.module_linked",
        entity_type="programme",
        entity_id=module.programme_id,
        module=module.code,
        object_keys=module.object_keys,
    )
    return module


def org_overview(db: Session, org: Organisation) -> dict[str, Any]:
    """One organisation at a glance: knowledge by state, language coverage, course readiness."""
    current = current_versions(db, org.key)
    live = [v for v in current.values() if v.state == VersionState.PUBLISHED]
    progress = [
        v for v in current.values() if v.state not in LIVE | RETIRED | {VersionState.SUSPENDED}
    ]
    suspended = [v for v in current.values() if v.state == VersionState.SUSPENDED]
    withdrawn = [v for v in current.values() if v.state == VersionState.WITHDRAWN]
    programmes = list_programmes(db, org.key)
    latest = db.scalar(
        select(KnowledgePackage)
        .where(KnowledgePackage.tenant_id == org.key)
        .order_by(KnowledgePackage.package_version.desc())
        .limit(1)
    )
    scenario_count = db.scalar(
        select(func.count())
        .select_from(Scenario)
        .where(Scenario.tenant_id == org.key, Scenario.active)
    )
    return {
        "key": org.key,
        "name": org.name,
        "short_name": org.short_name,
        "kind": org.kind.value,
        "industry": org.industry,
        "location": org.location,
        "sponsor": org.sponsor,
        "workforce": org.workforce,
        "delivery_model": org.delivery_model,
        "maturity": org.maturity,
        "delivery_note": org.delivery_note,
        "colour": org.colour,
        "languages": org.languages,
        "synthetic": org.synthetic,
        "counts": {
            "objects": len(current),
            "live": len(live),
            "in_progress": len(progress),
            "suspended": len(suspended),
            "withdrawn": len(withdrawn),
            "scenarios": scenario_count or 0,
        },
        "coverage": [
            {
                "language": lang,
                "live": sum(
                    1
                    for v in live
                    if (var := v.variant(lang)) is not None and var.state == VariantState.APPROVED
                ),
            }
            for lang in org.languages
        ],
        "programmes": programmes,
        "latest_package": (
            {
                "id": latest.id,
                "package_version": latest.package_version,
                "generated_at": latest.generated_at,
                "object_count": latest.object_count,
                "sha256": latest.sha256,
            }
            if latest
            else None
        ),
    }


def learner_course(db: Session, principal: Principal) -> dict[str, Any]:
    """The course as one worker sees it: modules, and which of their tasks the worker's role
    can open right now. Knowledge the role may not see is neither listed nor counted."""
    from app.services import delivery

    role = principal.work_role
    tasks_by_role: dict[str, set[str]] = {}
    for v in delivery.eligible_versions(db, principal.tenant_id):
        for r in v.applicability.get("roles", []):
            tasks_by_role.setdefault(r, set()).update(v.applicability.get("task_ids", []))
    mine = tasks_by_role.get(role or "", set())
    scenarios = {
        s.scenario_key: s
        for s in db.scalars(
            select(Scenario).where(Scenario.tenant_id == principal.tenant_id, Scenario.active)
        )
    }
    out = []
    for p in db.scalars(
        select(Programme)
        .options(selectinload(Programme.modules))
        .where(Programme.tenant_id == principal.tenant_id, Programme.status == "active")
        .order_by(Programme.code)
    ):
        modules = []
        for m in p.modules:
            open_tasks = [t for t in m.task_ids if t in mine]
            modules.append(
                {
                    "code": m.code,
                    "titles": m.titles,
                    "minutes": m.minutes,
                    "format": m.format,
                    "tasks": m.task_ids,
                    "open_tasks": open_tasks,
                    "relevant": bool(open_tasks),
                    "scenarios": [
                        {"id": scenarios[k].id, "key": k, "title": scenarios[k].title}
                        for k in m.scenario_keys
                        if k in scenarios
                    ],
                }
            )
        out.append({"code": p.code, "title": p.title, "summary": p.summary, "modules": modules})
    return {"role": role, "programmes": out}
