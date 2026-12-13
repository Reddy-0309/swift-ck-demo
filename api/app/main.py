"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from app import __version__
from app.api.routes import (
    analytics,
    auth,
    delivery,
    hosts,
    knowledge,
    lms,
    lms_groups,
    lms_ops,
    lms_play,
    media,
    orgs,
    packages,
    practice,
    sources,
    sso,
    system,
    users,
)
from app.core.config import get_settings
from app.core.db import Base, engine, session_scope
from app.core.errors import NotFound, install_error_handlers
from app.models import ImmutableRecordError

log = logging.getLogger("swift_ck")


def init_db() -> None:
    """Create tables for development and tests. Production uses Alembic migrations."""
    from app.core import db as db_module

    Base.metadata.create_all(db_module.engine)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    if settings.environment != "production":
        init_db()
    # In production, migrations run once in the container entrypoint. A hosted demonstration
    # sets SCK_DEMO_LOGIN=true and seeds itself on first start; real deployments never do.
    if settings.seed_demo_data and (settings.environment != "production" or settings.demo_login):
        from app.seed_platform import seed_if_empty

        with session_scope() as db:
            seed_if_empty(db)
    yield
    engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Swift Contextual Knowledge Platform API",
        version=__version__,
        description=(
            "Governed knowledge for e-learning programmes: Stage A/A+ core, Model A packages, "
            "Model B host API. Contracts are provisional v0.1-demo."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=settings.cors_origin_regex,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Org"],
    )
    install_error_handlers(app)

    @app.exception_handler(ImmutableRecordError)
    async def _immutable(_r: Request, exc: ImmutableRecordError) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={"error": {"code": "immutable_record", "message": str(exc), "details": {}}},
        )

    @app.exception_handler(ValidationError)
    async def _validation(_r: Request, exc: ValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_failed",
                    "message": "Input failed validation",
                    "details": {"errors": exc.errors(include_url=False, include_context=False)},
                }
            },
        )

    @app.middleware("http")
    async def _content_preflight(request: Request, call_next):
        # Sandboxed learning content calls us from an opaque origin ("null"); answer its
        # preflight here, ahead of the site-wide CORS rules.
        if request.method == "OPTIONS" and request.url.path.startswith(
            ("/api/lms/play/", "/api/lms/xapi/", "/api/lms/cmi5/")
        ):
            return Response(status_code=204, headers=lms_play.CORS_OPEN)
        return await call_next(request)

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    for module in (
        system,
        auth,
        sources,
        knowledge,
        delivery,
        media,
        practice,
        analytics,
        packages,
        orgs,
        users,
        lms,
        lms_groups,
        lms_ops,
        lms_play,
        sso,
    ):
        app.include_router(module.router, prefix="/api")
    app.include_router(hosts.console, prefix="/api")
    app.include_router(hosts.host_api, prefix="/api")

    _mount_frontend(app, settings.frontend_dist)
    return app


def _mount_frontend(app: FastAPI, dist: Path | None) -> None:
    if dist is None or not (dist / "index.html").is_file():
        return
    index = dist / "index.html"
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def _spa(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise NotFound("Unknown API route")
        candidate = (dist / path).resolve()
        if path and dist.resolve() in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index)


app = create_app()
