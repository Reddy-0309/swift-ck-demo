from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from app import __version__
from app.api.deps import DB
from app.core.config import CONTRACT_VERSION, get_settings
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
