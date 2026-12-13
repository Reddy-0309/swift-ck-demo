from __future__ import annotations

import hmac

from fastapi import APIRouter, Header
from sqlalchemy import text

from app import __version__
from app.api.deps import DB
from app.core import db as db_module
from app.core.config import CONTRACT_VERSION, get_settings
from app.core.db import Base, session_scope
from app.core.errors import Forbidden
from app.schemas.contracts import ALL_CONTRACTS, CONTRACT_CHANGES

router = APIRouter(tags=["system"])


@router.get("/health")
def health(db: DB) -> dict:
    db.execute(text("SELECT 1"))
    settings = get_settings()
    return {
        "status": "ok",
        "version": __version__,
        "contract_version": CONTRACT_VERSION,
        "environment": settings.environment,
        "extractor": settings.extractor,
        "embedder": settings.embedder,
        "synthetic_mode": settings.synthetic_mode,
    }


@router.get("/contracts")
def contracts() -> dict:
    return {
        "contract_version": CONTRACT_VERSION,
        "status": "provisional v0.1-demo — not a stable production API",
        "changes": CONTRACT_CHANGES,
        "schemas": {name: model.model_json_schema() for name, model in ALL_CONTRACTS.items()},
    }


@router.post("/admin/bootstrap")
def bootstrap(x_bootstrap_token: str = Header(default="")) -> dict:
    """Create the schema and seed the synthetic demonstration data, once.

    For hosts with no release step (serverless). Needs SCK_BOOTSTRAP_TOKEN, except in a
    demonstration deployment (SCK_DEMO_LOGIN on), where every account is fictional and the call is
    open. Either way it refuses to touch a database that already has people in it.
    """
    from app.core import schema_sync
    from app.seed_platform import seed_if_empty

    settings = get_settings()
    expected = settings.bootstrap_token
    if expected:
        if not hmac.compare_digest(x_bootstrap_token, expected):
            raise Forbidden("The bootstrap token is wrong")
    elif not settings.demo_login:
        raise Forbidden("Bootstrap is not enabled")
    Base.metadata.create_all(db_module.engine)
    changed = schema_sync.sync(db_module.engine)
    with session_scope() as db:
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(7305771)"))
        seeded = seed_if_empty(db)
    return {"schema": "ok", "seeded": seeded, "added": changed}
