from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, HomeDB, needs, signed_in
from app.core.capabilities import Cap
from app.core.errors import Forbidden
from app.core.principal import Principal
from app.schemas import identity as s
from app.services import orgs

router = APIRouter(prefix="/api", tags=["organisations"])


def _swift(who: Principal) -> None:
    if not who.is_swift:
        raise Forbidden("Only Swift staff can do this", code="swift_only")


@router.get("/org", dependencies=signed_in)
def current_org(db: DB) -> s.OrgOut:
    return s.OrgOut.model_validate(orgs.current(db))


@router.patch("/org", dependencies=needs(Cap.ORG_MANAGE, Cap.BRANDING_MANAGE))
def change_org(body: s.OrgChange, who: CurrentUser, db: DB) -> s.OrgOut:
    org = orgs.update(db, who, body.row_version, body.changes())
    db.flush()
    return s.OrgOut.model_validate(org)


@router.get("/orgs", dependencies=signed_in)
def list_orgs(who: CurrentUser, db: HomeDB) -> list[s.OrgListItem]:
    _swift(who)
    rows, mine = orgs.visible(db, who)
    return [
        s.OrgListItem(id=o.id, name=o.name, region=o.region, active=o.active, assigned=o.id in mine)
        for o in rows
    ]


@router.post("/orgs", status_code=201, dependencies=needs(Cap.ORG_MANAGE))
def create_org(body: s.OrgNew, who: CurrentUser, db: HomeDB) -> s.OrgOut:
    org = orgs.create(db, who, org_id=body.id, name=body.name, region=body.region)
    return s.OrgOut.model_validate(org)


@router.post("/orgs/leave", status_code=204, dependencies=signed_in)
def leave(who: CurrentUser, db: HomeDB) -> None:
    _swift(who)
    orgs.leave(db, who)


@router.post("/orgs/{org_id}/enter", dependencies=signed_in)
def enter(org_id: str, who: CurrentUser, db: HomeDB) -> s.Entered:
    _swift(who)
    org = orgs.enter(db, who, org_id)
    return s.Entered(id=org.id, name=org.name)


@router.put("/orgs/{org_id}/staff/{user_id}", status_code=204, dependencies=needs(Cap.ORG_MANAGE))
def assign(org_id: str, user_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> None:
    orgs.assign(db, who, user_id, org_id)


@router.delete(
    "/orgs/{org_id}/staff/{user_id}", status_code=204, dependencies=needs(Cap.ORG_MANAGE)
)
def unassign(org_id: str, user_id: uuid.UUID, who: CurrentUser, db: HomeDB) -> None:
    orgs.unassign(db, who, user_id, org_id)
