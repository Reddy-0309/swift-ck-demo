from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.schemas import identity as s
from app.services import users

router = APIRouter(prefix="/api/users", tags=["users"], dependencies=needs(Cap.USER_MANAGE))
Status = Literal["invited", "active", "suspended", "deactivated"]


def _out(row: users.Listed) -> s.UserOut:
    out = s.UserOut.model_validate(row.user)
    out.review_languages = row.review_languages
    return out


@router.get("")
def list_users(
    db: DB,
    search: Annotated[str, Query(max_length=120)] = "",
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> s.UserPage:
    rows, total = users.page(db, search=search.strip(), status=status, limit=limit, offset=offset)
    return s.UserPage(items=[_out(r) for r in rows], total=total)


@router.post("", status_code=201)
def create_user(body: s.UserNew, who: CurrentUser, db: DB) -> s.UserCreated:
    user, code = users.create(db, who, users.NewUser(**body.model_dump()))
    return s.UserCreated(user=_out(users.listed(db, user)), one_time_code=code)


@router.get("/{user_id}")
def get_user(user_id: uuid.UUID, db: DB) -> s.UserOut:
    return _out(users.listed(db, users.get(db, user_id)))


@router.patch("/{user_id}")
def change_user(user_id: uuid.UUID, body: s.UserChange, who: CurrentUser, db: DB) -> s.UserOut:
    user = users.update(db, who, user_id, body.row_version, body.changes())
    db.flush()
    return _out(users.listed(db, user))


@router.post("/{user_id}/reset")
def reset_user(user_id: uuid.UUID, body: s.Reset, who: CurrentUser, db: DB) -> s.CodeOut:
    return s.CodeOut(one_time_code=users.reset_access(db, who, user_id, mfa=body.clear_mfa))
