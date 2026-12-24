"""Turning classroom material into drafts."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import workbench as w
from app.schemas.learn import Made
from app.services.studio import workbench

router = APIRouter(prefix="/api", tags=["workbench"])
EDIT = needs(Cap.STORYBOARD_EDIT)


@router.get("/conversions", dependencies=EDIT)
def listing(db: DB) -> list[w.ConversionListed]:
    return workbench.listing(db)


@router.post("/conversions", status_code=201, dependencies=EDIT)
def start(body: w.ConversionNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=workbench.start(db, who, body))


@router.get("/conversions/{conversion_id}", dependencies=EDIT)
def shown(conversion_id: uuid.UUID, db: DB) -> w.ConversionOut:
    return workbench.shown(db, conversion_id)


@router.post("/conversions/{conversion_id}/items", status_code=201, dependencies=EDIT)
def add(conversion_id: uuid.UUID, body: w.ItemNew, who: CurrentUser, db: DB) -> Made:
    return Made(id=workbench.add(db, who, conversion_id, body))


@router.put("/conversion-items/{item_id}", status_code=204, dependencies=EDIT)
def edit(item_id: uuid.UUID, body: w.ItemChange, who: CurrentUser, db: DB) -> None:
    workbench.edit(db, who, item_id, body)


@router.put("/conversion-items/{item_id}/state", status_code=204, dependencies=EDIT)
def decide(item_id: uuid.UUID, body: w.ItemState, who: CurrentUser, db: DB) -> None:
    workbench.decide(db, who, item_id, body)


@router.post("/conversions/{conversion_id}/accept", status_code=204, dependencies=EDIT)
def accept(conversion_id: uuid.UUID, body: w.AcceptAll, who: CurrentUser, db: DB) -> None:
    workbench.accept_module(db, who, conversion_id, body.module_id)


@router.post("/conversions/{conversion_id}/export", status_code=201, dependencies=EDIT)
def export(conversion_id: uuid.UUID, body: w.Export, who: CurrentUser, db: DB) -> list[w.Exported]:
    return workbench.export(db, who, conversion_id, body)
