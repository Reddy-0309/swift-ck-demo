from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DB, CurrentPrincipal, requires
from app.core.security import Capability
from app.schemas.contracts import C5AnalyticsEvent
from app.services import analytics

router = APIRouter(tags=["analytics"])


@router.post("/events", status_code=202)
def ingest(body: C5AnalyticsEvent, db: DB, principal: CurrentPrincipal) -> dict:
    return {"event_id": body.event_id, "status": analytics.ingest_event(db, principal, body)}


@router.get("/analytics/dashboard", dependencies=[requires(Capability.ANALYTICS_VIEW)])
def dashboard(db: DB, principal: CurrentPrincipal) -> dict:
    return analytics.dashboard(db, principal.tenant_id)


@router.get(
    "/analytics/indicators/{indicator_id}", dependencies=[requires(Capability.ANALYTICS_VIEW)]
)
def indicator(indicator_id: str, db: DB, principal: CurrentPrincipal) -> dict:
    return analytics.compute(db, principal.tenant_id, indicator_id)


@router.get("/analytics/reconcile", dependencies=[requires(Capability.ANALYTICS_VIEW)])
def reconcile(db: DB, principal: CurrentPrincipal) -> dict:
    return analytics.reconcile(db, principal.tenant_id)


@router.get("/analytics/review-effort", dependencies=[requires(Capability.ANALYTICS_VIEW)])
def review_effort(db: DB, principal: CurrentPrincipal) -> dict:
    """AP-07 sign-off evidence: review minutes per object and language, correction counts."""
    return analytics.review_effort(db, principal.tenant_id)


@router.post("/analytics/retention", dependencies=[requires(Capability.AUDIT_VIEW)])
def retention(db: DB, principal: CurrentPrincipal) -> dict:
    return {"purged": analytics.purge_expired(db, principal.tenant_id)}
