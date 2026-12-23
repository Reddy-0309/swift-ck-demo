"""SCIM 2.0 for the client's directory. Called with the directory token, never by a person."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from app.api.deps import ScimCall, by_scim
from app.core.errors import DomainError
from app.schemas import external as e
from app.services import scim

Json = dict[str, Any]


class ScimJson(JSONResponse):
    media_type = "application/scim+json"


class ScimRoute(APIRoute):
    """Mistakes are told in the form that directories understand.

    The application's own error handler calls ``tell``. Catching errors here instead would hide
    them from the database session, which would then save half a change.
    """

    @staticmethod
    def tell(exc: DomainError) -> Response:
        return ScimJson(scim.problem(exc), exc.status, headers=exc.headers)


router = APIRouter(
    prefix="/api/scim/v2",
    tags=["scim"],
    dependencies=by_scim,
    route_class=ScimRoute,
    default_response_class=ScimJson,
)
Filter = Annotated[str, Query(max_length=500)]
Count = Annotated[int | None, Query()]
Start = Annotated[int, Query(alias="startIndex")]


@router.get("/ServiceProviderConfig")
def about(db: ScimCall) -> Json:
    return scim.about()


@router.get("/ResourceTypes")
def resource_types(db: ScimCall) -> Json:
    return scim.resource_types()


@router.get("/Schemas")
def schemas(db: ScimCall) -> Json:
    return scim.schemas()


@router.get("/Users")
def users(db: ScimCall, filter: Filter = "", start: Start = 1, count: Count = None) -> Json:
    return scim.list_users(db, filter, start, count)


@router.post("/Users", status_code=201)
def create_user(body: Json, db: ScimCall) -> Json:
    return scim.create_user(db, scim.user_in(body))


@router.get("/Users/{resource}")
def user(resource: str, db: ScimCall) -> Json:
    return scim.get_user(db, resource)


@router.put("/Users/{resource}")
def put_user(resource: str, body: Json, db: ScimCall) -> Json:
    return scim.put_user(db, resource, scim.user_in(body))


@router.patch("/Users/{resource}")
def patch_user(resource: str, body: e.ScimPatch, db: ScimCall) -> Json:
    return scim.patch_user(db, resource, body)


@router.delete("/Users/{resource}", status_code=204)
def delete_user(resource: str, db: ScimCall) -> None:
    scim.delete_user(db, resource)


@router.get("/Groups")
def groups(db: ScimCall, filter: Filter = "", start: Start = 1, count: Count = None) -> Json:
    return scim.list_groups(db, filter, start, count)


@router.post("/Groups", status_code=201)
def create_group(body: e.ScimGroupIn, db: ScimCall) -> Json:
    return scim.create_group(db, body)


@router.get("/Groups/{resource}")
def group(resource: str, db: ScimCall) -> Json:
    return scim.get_group(db, resource)


@router.put("/Groups/{resource}")
def put_group(resource: str, body: e.ScimGroupIn, db: ScimCall) -> Json:
    return scim.put_group(db, resource, body)


@router.patch("/Groups/{resource}")
def patch_group(resource: str, body: e.ScimPatch, db: ScimCall) -> Json:
    return scim.patch_group(db, resource, body)


@router.delete("/Groups/{resource}", status_code=204)
def delete_group(resource: str, db: ScimCall) -> None:
    scim.delete_group(db, resource)
