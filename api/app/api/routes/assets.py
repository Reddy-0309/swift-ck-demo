"""The asset library, and where its licences reach."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import assets as z
from app.schemas.learn import Made
from app.services.studio import library, rights

router = APIRouter(prefix="/api", tags=["assets"])
VIEW = needs(
    Cap.ASSET_MANAGE, Cap.RIGHTS_MANAGE, Cap.PROJECT_MANAGE, Cap.STORYBOARD_EDIT, Cap.QA_SIGNOFF
)
MANAGE = needs(Cap.ASSET_MANAGE)


@router.get("/assets", dependencies=VIEW)
def assets(db: DB) -> list[z.AssetOut]:
    return library.listing(db)


@router.post("/assets", status_code=201, dependencies=MANAGE)
def add(body: z.AssetNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=library.add(db, who, body))


@router.put("/assets/{asset_id}", status_code=204, dependencies=MANAGE)
def change(asset_id: uuid.UUID, body: z.AssetChange, who: CurrentUser, db: DB) -> None:
    library.change(db, who, asset_id, body)


@router.post("/assets/{asset_id}/uses", status_code=201, dependencies=MANAGE)
def declare(asset_id: uuid.UUID, body: z.Declared, who: CurrentUser, db: DB) -> Made:
    return Made(id=library.declare(db, who, asset_id, body))


@router.delete("/asset-uses/{use_id}", status_code=204, dependencies=MANAGE)
def undeclare(use_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    library.undeclare(db, who, use_id)


@router.get("/rights-uses", dependencies=VIEW)
def rights_uses(db: DB) -> list[z.RightsUse]:
    """Every licence with the courses and guides that it reaches."""
    return rights.everything(db)
