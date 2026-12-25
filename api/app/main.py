"""The API. ``uvicorn --factory app.main:create_app``."""

from __future__ import annotations

import gc
from typing import Any

from fastapi import APIRouter, FastAPI

from app.api.routes import (
    account,
    assets,
    auth,
    awards,
    billing,
    branding,
    courses,
    engagement,
    enrolment,
    field,
    grievance,
    guides,
    hosts,
    impact,
    integrations,
    knowledge,
    learn,
    lifecycle,
    localisation,
    media,
    orgs,
    portfolio,
    practice,
    privacy,
    quality,
    scim,
    sources,
    sso,
    studio,
    support,
    system,
    together,
    training,
    trust,
    users,
    workbench,
)
from app.core import telemetry
from app.core.config import get_settings
from app.core.db import AT_ONCE, SLOW_AT_ONCE
from app.core.http import COMMON, Gate, install
from app.core.logs import configure_logging
from app.schemas.identity import Problem

ROUTERS: tuple[APIRouter, ...] = (
    auth.router,
    account.router,
    orgs.router,
    users.router,
    trust.router,
    sources.router,
    guides.router,
    media.router,
    knowledge.router,
    hosts.router,
    courses.router,
    enrolment.router,
    learn.router,
    training.router,
    awards.router,
    engagement.router,
    sso.router,
    scim.router,
    integrations.router,
    branding.router,
    studio.router,
    quality.router,
    together.router,
    lifecycle.router,
    billing.router,
    support.router,
    workbench.router,
    practice.router,
    impact.router,
    privacy.router,
    grievance.router,
    portfolio.router,
    field.router,
    localisation.router,
    assets.router,
    system.router,
)
HEADERS = {
    **COMMON,
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


#: Routes that wait for a client's sign-in service or learning system, or for storage.
SLOW = ("/api/sso/", "/api/me/sso", "/api/connections/sso", "/api/lti", "/api/uploads")


def _build(*, show: bool) -> FastAPI:
    app = FastAPI(
        title="Swift Platform",
        version="2.0.0",
        openapi_url="/api/openapi.json" if show else None,
        docs_url=None,
        redoc_url=None,
        responses={"default": {"model": Problem}},
    )
    for router in ROUTERS:
        app.include_router(router)
    # Added before what install() adds, so it is inside of that and its refusals are logged.
    app.add_middleware(Gate, at_once=AT_ONCE, slow_at_once=SLOW_AT_ONCE, slow=SLOW)
    install(app, HEADERS)
    return app


def describe() -> dict[str, Any]:
    """Needs no environment, so the web build and CI can call it."""
    return _build(show=True).openapi()


def create_app() -> FastAPI:
    settings = get_settings()  # refuses to start when something is missing or weak
    configure_logging()
    telemetry.configure("api")
    app = _build(show=settings.environment in ("development", "test"))
    # What exists now lives as long as the process. Without this, the collector walks all of it
    # again and again, which makes some answers take three times as long.
    gc.collect()
    gc.freeze()
    return app
