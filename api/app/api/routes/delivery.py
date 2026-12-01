from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import DB, CurrentPrincipal, requires
from app.core.config import get_settings
from app.core.security import Capability
from app.models import ContextCode, Organisation, VariantState
from app.schemas.contracts import C1ContextRequest, C2KnowledgeResponse
from app.services import delivery, programmes
from app.services.indic import LANGUAGE_NAMES

router = APIRouter(tags=["delivery"])


@router.post(
    "/knowledge/resolve",
    response_model=C2KnowledgeResponse,
    dependencies=[requires(Capability.KNOWLEDGE_QUERY)],
)
def resolve(body: C1ContextRequest, db: DB, principal: CurrentPrincipal) -> C2KnowledgeResponse:
    """C1 context request → C2 knowledge response (v0.1-demo)."""
    return delivery.resolve(db, principal, body)


@router.get("/knowledge/context-options")
def context_options(db: DB, principal: CurrentPrincipal) -> dict:
    """Context values a task-and-answer screen can offer to the signed-in role.

    Lists only tasks with published knowledge applicable to the caller's role, plus the
    full catalogue of optional identifiers (assets, situations) so wrong or missing
    context can be demonstrated.
    """
    role = principal.work_role
    tasks: set[str] = set()
    languages: set[str] = set()
    situations: dict[str, set[str]] = {}
    equipment: set[str] = set()
    for version in delivery.eligible_versions(db, principal.tenant_id):
        if role and role in version.applicability.get("roles", []):
            tasks.update(version.applicability.get("task_ids", []))
            for task_id in version.applicability.get("task_ids", []):
                situations.setdefault(task_id, set()).update(
                    version.applicability.get("situation_codes", [])
                )
                if version.applicability.get("asset_ids") or version.applicability.get(
                    "equipment_models"
                ):
                    equipment.add(task_id)
            languages.update(
                v.language for v in version.variants if v.state == VariantState.APPROVED
            )
    codes = db.scalars(
        select(ContextCode)
        .where(ContextCode.tenant_id == principal.tenant_id)
        .order_by(ContextCode.kind, ContextCode.code)
    ).all()
    catalogue: dict[str, list[dict]] = {}
    for c in codes:
        catalogue.setdefault(c.kind.value, []).append({"code": c.code, "label": c.label})
    settings = get_settings()
    org = db.get(Organisation, principal.tenant_id)
    configured = (org.languages if org and org.languages else None) or [
        settings.source_language,
        settings.indic_language,
    ]
    return {
        "role": role,
        "tasks": [
            {
                **t,
                "situations": sorted(situations.get(t["code"], set())),
                "needs_equipment": t["code"] in equipment,
            }
            for t in catalogue.get("task", [])
            if t["code"] in tasks
        ],
        "catalogue": catalogue,
        "languages": [
            {
                "code": code,
                "name": LANGUAGE_NAMES.get(code, code),
                "has_approved_content": code in languages,
            }
            for code in configured
        ],
    }


@router.get("/me/course")
def my_course(db: DB, principal: CurrentPrincipal) -> dict:
    """The e-learning programme(s) of the caller's organisation, filtered to their role."""
    return programmes.learner_course(db, principal)
