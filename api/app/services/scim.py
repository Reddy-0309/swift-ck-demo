"""SCIM 2.0 (RFC 7643 and 7644): the client's directory creates, changes and ends accounts here.

The directory never gives anybody a role. Accounts that it makes start as ``worker``, and it cannot
change the sign-in name or address of somebody who holds more than that, because a password reset
would then go to a new address.
"""

from __future__ import annotations

import json
import re
import secrets
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core import audit
from app.core.config import get_settings
from app.core.db import TenantSession, session_scope
from app.core.errors import Conflict, DomainError, Forbidden, Invalid, NotFound, Unauthenticated
from app.core.principal import Principal
from app.core.security import constant_equal, sha256_hex, utcnow
from app.models import Group, GroupMember, ScimGroup, ScimToken, ScimUser, User, UserStatus
from app.repositories import external as repo
from app.repositories import identity, learn
from app.schemas import external as s
from app.schemas.identity import _email
from app.services import auth, limits, sso, users

USER = "urn:ietf:params:scim:schemas:core:2.0:User"
GROUP = "urn:ietf:params:scim:schemas:core:2.0:Group"
ENTERPRISE = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"
LIST = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
ERROR = "urn:ietf:params:scim:api:messages:2.0:Error"
MAX_PAGE = 200
_TOKEN = re.compile(r"sck_scim_([a-z0-9][a-z0-9-]{1,62})\.([0-9a-f]{32})\.([A-Za-z0-9_-]{43})")
_FILTER = re.compile(
    r'\s*([A-Za-z.]+(?:\[type eq "work"\]\.value)?)\s+eq\s+("(?:[^"\\]|\\.)*")\s*', re.IGNORECASE
)
_MEMBER = re.compile(r'members\[value eq "([0-9a-f-]{36})"\]', re.I)

type Json = dict[str, Any]


class ScimProblem(Invalid):
    """``code`` is the word that SCIM uses for the kind of mistake."""

    status = 400


# ---------------------------------------------------------------------------- the token


def new_token(db: TenantSession, actor: Principal) -> str:
    """The old token stops with this transaction."""
    auth.require_recent(actor)
    _stop(db)
    row_id = uuid.uuid4()
    token = f"sck_scim_{db.tenant_id}.{row_id.hex}.{secrets.token_urlsafe(32)}"
    db.add(
        ScimToken(
            id=row_id, tenant_id=db.tenant_id, token_hash=sha256_hex(token),
            created_by_ref=actor.actor_ref, created_at=utcnow(),
        )
    )  # fmt: skip
    _event(db, "scim.token_made", actor.actor_ref)
    db.flush()
    return token


def end_token(db: TenantSession, actor: Principal) -> None:
    if _stop(db):
        _event(db, "scim.token_ended", actor.actor_ref)


def _stop(db: TenantSession) -> bool:
    old = repo.token(db)
    if old:
        old.revoked_at = utcnow()
        db.flush()
    return old is not None


def _event(db: TenantSession, action: str, ref: str | None) -> None:
    audit.record(
        db, action, entity_type="organisation", entity_id=db.tenant_id, actor_ref=ref
    )  # fmt: skip


@contextmanager
def session(token: str, ip: str) -> Iterator[TenantSession]:
    """A transaction in the tenant that the token belongs to, if the token is right."""
    match = _TOKEN.fullmatch(token)
    if match is None:
        raise _bad_token(ip)
    with session_scope(match.group(1)) as db:
        row = repo.token(db, token_id=uuid.UUID(match.group(2)))
        org = identity.organisation(db)
        right = constant_equal(sha256_hex(token), row.token_hash if row else "0" * 64)
        if row is None or not right or org is None or not org.active:
            raise _bad_token(ip)
        limits.hit(limits.SCIM, db.tenant_id)
        now = utcnow()
        if row.last_used_at is None or now - row.last_used_at > timedelta(minutes=1):
            repo.token_used(db, row.id, now)
        yield db


def _bad_token(ip: str) -> Unauthenticated:
    limits.hit(limits.HOST_IP, ip)
    return Unauthenticated("The directory token is not valid", code="invalid_scim_token")


# ---------------------------------------------------------------------------- what we answer


def problem(exc: DomainError) -> Json:
    out: Json = {"schemas": [ERROR], "status": str(exc.status), "detail": exc.message}
    if isinstance(exc, ScimProblem):
        out["scimType"] = exc.code
    elif exc.status == 400:
        out["scimType"] = "invalidSyntax"
    elif exc.code in ("login_taken", "account_exists", "name_taken"):
        out["scimType"] = "uniqueness"
    return out


def _meta(kind: str, row: User | Group) -> Json:
    return {
        "resourceType": kind,
        "created": row.created_at.isoformat(),
        "lastModified": row.updated_at.isoformat(),
        "location": f"{get_settings().app_origin}/api/scim/v2/{kind}s/{row.id}",
        "version": f'W/"{row.row_version}"',
    }


def _user_out(user: User, link: ScimUser | None) -> Json:
    out: Json = {
        "schemas": [USER, ENTERPRISE],
        "id": str(user.id),
        "userName": user.login_id,
        "name": {
            "formatted": user.display_name,
            "givenName": link.given_name if link else "",
            "familyName": link.family_name if link else "",
        },
        "displayName": user.display_name,
        "active": user.status in (UserStatus.ACTIVE, UserStatus.INVITED),
        "emails": [{"value": user.email, "type": "work", "primary": True}] if user.email else [],
        "meta": _meta("User", user),
    }
    if link and link.external_id:
        out["externalId"] = link.external_id
    if user.work_role:
        out["title"] = user.work_role
    if user.department:
        out[ENTERPRISE] = {"department": user.department}
    return out


def _group_out(db: TenantSession, group: Group, link: ScimGroup) -> Json:
    out: Json = {
        "schemas": [GROUP],
        "id": str(group.id),
        "displayName": group.name,
        "members": [
            {"value": str(m.user_id), "type": "User"}
            for m in learn.members(db, [group.id])
            if not m.teaches
        ],
        "meta": _meta("Group", group),
    }
    if link.external_id:
        out["externalId"] = link.external_id
    return out


def _list(found: list[Json], total: int, start: int) -> Json:
    return {
        "schemas": [LIST], "totalResults": total, "startIndex": start,
        "itemsPerPage": len(found), "Resources": found,
    }  # fmt: skip


def _filter(text: str, names: dict[str, str]) -> dict[str, str]:
    if not text:
        return {}
    match = _FILTER.fullmatch(text)
    name = names.get(match.group(1).lower()) if match else None
    if match is None or name is None:
        raise ScimProblem("Use a filter such as name eq value", code="invalidFilter")
    try:
        return {name: str(json.loads(match.group(2)))}
    except ValueError as exc:
        raise ScimProblem("The filter is not valid", code="invalidFilter") from exc


def _page(start: int, count: int | None) -> tuple[int, int]:
    return max(start, 1), min(max(MAX_PAGE if count is None else count, 0), MAX_PAGE)


# ---------------------------------------------------------------------------- users

USER_FILTERS = {
    "username": "login",
    "externalid": "external_id",
    "emails": "email",
    "emails.value": "email",
    'emails[type eq "work"].value': "email",
}


def list_users(db: TenantSession, text: str, start: int, count: int | None) -> Json:
    start, limit = _page(start, count)
    where: Json = _filter(text, USER_FILTERS)
    found, total = repo.directory_users(db, offset=start - 1, limit=limit, **where)
    return _list([_user_out(u, link) for u, link in found], total, start)


def _user(db: TenantSession, user_id: str) -> tuple[User, ScimUser | None]:
    try:
        found, _ = repo.directory_users(db, user_id=uuid.UUID(user_id))
    except ValueError:
        found = []
    if not found:
        raise NotFound("User not found")
    user = identity.user(db, found[0][0].id, lock=True)
    assert user is not None
    return user, found[0][1]


def get_user(db: TenantSession, user_id: str) -> Json:
    return _user_out(*_user(db, user_id))


def _name(body: s.ScimUserIn) -> str:
    both = f"{body.name.given} {body.name.family}".strip()
    return body.display_name or body.name.formatted or both or body.user_name


def _address(body: s.ScimUserIn) -> str | None:
    chosen = next((e for e in body.emails if e.primary), body.emails[0] if body.emails else None)
    if chosen is None or not chosen.value:
        return None
    try:
        return _email(chosen.value.strip())
    except ValueError as exc:
        raise ScimProblem("The email address is not valid", code="invalidValue") from exc


def create_user(db: TenantSession, body: s.ScimUserIn) -> Json:
    if body.external_id and repo.scim_user_by_external(db, [body.external_id]):
        raise Conflict("Another person has this external id", code="login_taken")
    user = sso.new_person(
        db, login=body.user_name.strip(), name=_name(body), origin="scim", email=_address(body),
        work_role=body.title or None, department=body.department or None,
    )  # fmt: skip
    link = ScimUser(tenant_id=db.tenant_id, user_id=user.id)
    db.add(link)
    _keep(link, body)
    db.flush()
    if not body.active:
        _end(db, user, UserStatus.DEACTIVATED)
    db.flush()
    return _user_out(user, link)


def _keep(link: ScimUser, body: s.ScimUserIn) -> None:
    link.external_id = body.external_id
    link.given_name, link.family_name = body.name.given, body.name.family


def _end(db: TenantSession, user: User, after: UserStatus) -> None:
    """Sessions end in the same transaction."""
    org = identity.organisation(db, lock=True)
    assert org is not None
    users.set_status(db, org, user, after, actor_ref=None)


def put_user(db: TenantSession, user_id: str, body: s.ScimUserIn) -> Json:
    user, link = _user(db, user_id)
    if link is None:
        link = ScimUser(tenant_id=db.tenant_id, user_id=user.id)
        db.add(link)
    login, email, name = body.user_name.strip(), _address(body), _name(body).strip()[:120]
    moved = (login.lower(), email) != (user.login_id.lower(), user.email)
    if moved and set(user.roles) - {"worker"}:
        raise Forbidden(
            "This person holds a role here, so their sign-in is changed here",
            code="governed_account",
        )
    new = {
        "login_id": login, "email": email, "display_name": name or login,
        "work_role": body.title or None, "department": body.department or None,
    }  # fmt: skip
    changed = [k for k, v in new.items() if getattr(user, k) != v]
    for key in changed:
        setattr(user, key, new[key])
    _keep(link, body)
    try:
        db.flush()
    except IntegrityError as exc:
        raise Conflict("That sign-in name is already in use", code="login_taken") from exc
    if changed:
        audit.record(
            db, "user.updated", entity_type="user", entity_id=str(user.id), actor_ref=None,
            fields=sorted(changed),
        )  # fmt: skip
    is_open = user.status in (UserStatus.ACTIVE, UserStatus.INVITED)
    if is_open and not body.active:
        _end(db, user, UserStatus.DEACTIVATED)
    elif body.active and not is_open:
        if user.status == UserStatus.SUSPENDED:
            # Somebody here stopped this account on purpose. The directory does not undo that.
            raise Conflict("This account was suspended by an administrator", code="suspended")
        _end(db, user, UserStatus.ACTIVE)
    db.flush()
    return _user_out(user, link)


USER_PATHS = {
    "active": ("active",),
    "username": ("userName",),
    "externalid": ("externalId",),
    "displayname": ("displayName",),
    "title": ("title",),
    "name": ("name",),
    "name.givenname": ("name", "givenName"),
    "name.familyname": ("name", "familyName"),
    "name.formatted": ("name", "formatted"),
    "emails": ("emails",),
    "emails.value": ("emails", "value"),
    'emails[type eq "work"].value': ("emails", "value"),
    "emails[primary eq true].value": ("emails", "value"),
    "department": ("department",),
    f"{ENTERPRISE.lower()}:department": ("department",),
}


def _flag(value: Any) -> Any:
    """Some directories send the words True and False."""
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    return value


def _apply(now: Json, path: str, value: Any, *, remove: bool) -> None:
    keys = USER_PATHS.get(path.lower())
    if keys is None:
        return  # an attribute that we do not keep
    if remove:
        value = {"active": None, "emails": [], "name": {}}.get(keys[0], "")
        if keys[0] == "active" or keys[0] == "userName":
            raise ScimProblem("This attribute cannot be removed", code="mutability")
        keys = keys[:1] if keys[0] == "emails" else keys
        value = "" if len(keys) > 1 else value
    if keys == ("emails", "value"):
        now["emails"] = [{"value": value, "primary": True}]
    elif len(keys) == 2:
        now[keys[0]] = {**now.get(keys[0], {}), keys[1]: value}
        if keys[1] != "formatted":
            # The full name follows its parts unless the directory sends that too.
            now["name"]["formatted"] = now["displayName"] = ""
    elif keys == ("active",):
        now["active"] = _flag(value)
    else:
        now[keys[0]] = value


def patch_user(db: TenantSession, user_id: str, body: s.ScimPatch) -> Json:
    now = _user_out(*_user(db, user_id))
    now["department"] = now.pop(ENTERPRISE, {}).get("department")
    for op in body.operations:
        pairs = [(op.path, op.value)] if op.path else list(_object(op.value).items())
        for path, value in pairs:
            if path.lower() == ENTERPRISE.lower() and isinstance(value, dict):
                for name, inner in value.items():
                    _apply(now, name, inner, remove=op.op == "remove")
            else:
                _apply(now, path, value, remove=op.op == "remove")
    return put_user(db, user_id, _valid(s.ScimUserIn, now))


def _object(value: Any) -> Json:
    if not isinstance(value, dict):
        raise ScimProblem("Send a path or an object", code="invalidSyntax")
    return value


def _valid[T: s.Scim](model: type[T], value: Json) -> T:
    try:
        return model.model_validate(value)
    except ValidationError as exc:
        raise ScimProblem("A value is not valid", code="invalidValue") from exc


def user_in(raw: Json) -> s.ScimUserIn:
    extension = raw.get(ENTERPRISE)
    if isinstance(extension, dict):
        raw = {**raw, "department": extension.get("department")}
    return _valid(s.ScimUserIn, {**raw, "active": _flag(raw.get("active", True))})


def delete_user(db: TenantSession, user_id: str) -> None:
    """Ends the account. What the person learned stays, for audits, under the old account.

    The sign-in name becomes free: somebody else may get the same address one day, and must not
    find this person's record behind it.
    """
    user, link = _user(db, user_id)
    if user.status != UserStatus.DEACTIVATED:
        _end(db, user, UserStatus.DEACTIVATED)
    if link is None:
        link = ScimUser(tenant_id=db.tenant_id, user_id=user.id)
        db.add(link)
    link.deleted_at = utcnow()
    user.login_id = f"{user.login_id[:100]} (removed {user.id.hex[:8]})"
    for row in repo.identities(db, user.id):
        db.delete(row)
    db.flush()


# ---------------------------------------------------------------------------- groups


def list_groups(db: TenantSession, text: str, start: int, count: int | None) -> Json:
    start, limit = _page(start, count)
    where: Json = _filter(text, {"displayname": "name", "externalid": "external_id"})
    found, total = repo.directory_groups(db, offset=start - 1, limit=limit, **where)
    return _list([_group_out(db, g, link) for g, link in found], total, start)


def _group(db: TenantSession, group_id: str) -> tuple[Group, ScimGroup]:
    try:
        found, _ = repo.directory_groups(db, group_id=uuid.UUID(group_id))
    except ValueError:
        found = []
    if not found:
        raise NotFound("Group not found")
    return found[0]


def get_group(db: TenantSession, group_id: str) -> Json:
    return _group_out(db, *_group(db, group_id))


def _save(db: TenantSession, group: Group, link: ScimGroup, body: s.ScimGroupIn) -> Json:
    taken = learn.group_by_name(db, body.display_name)
    if taken and taken.id != group.id:
        raise Conflict("Another group already has this name", code="name_taken")
    wanted = {m.value for m in body.members}
    if len(learn.people(db, wanted)) != len(wanted):
        raise ScimProblem("A member does not exist", code="invalidValue")
    group.name, link.external_id = body.display_name, body.external_id
    db.flush()
    teachers = {m.user_id for m in learn.members(db, [group.id]) if m.teaches}
    learn.replace_members(
        db,
        group.id,
        [
            GroupMember(tenant_id=db.tenant_id, group_id=group.id, user_id=u, teaches=u in teachers)
            for u in wanted | teachers
        ],
    )
    audit.record(
        db, "group.changed", entity_type="group", entity_id=str(group.id), actor_ref=None,
        members=len(wanted - teachers), teachers=len(teachers),
    )  # fmt: skip
    return _group_out(db, group, link)


def create_group(db: TenantSession, body: s.ScimGroupIn) -> Json:
    if learn.group_by_name(db, body.display_name):
        raise Conflict("Another group already has this name", code="name_taken")
    group = Group(id=uuid.uuid4(), tenant_id=db.tenant_id, name=body.display_name)
    db.add(group)
    db.flush()
    link = ScimGroup(tenant_id=db.tenant_id, group_id=group.id)
    db.add(link)
    return _save(db, group, link, body)


def put_group(db: TenantSession, group_id: str, body: s.ScimGroupIn) -> Json:
    return _save(db, *_group(db, group_id), body)


def patch_group(db: TenantSession, group_id: str, body: s.ScimPatch) -> Json:
    group, link = _group(db, group_id)
    now: Json = {"displayName": group.name, "externalId": link.external_id}
    members = {str(m.user_id) for m in learn.members(db, [group.id]) if not m.teaches}
    for op in body.operations:
        pairs = [(op.path, op.value)] if op.path else list(_object(op.value).items())
        for path, value in pairs:
            one = _MEMBER.fullmatch(path)
            if one and op.op == "remove":
                members.discard(one.group(1).lower())
            elif path.lower() == "members":
                given = {str(_object(v).get("value", "")).lower() for v in value or []}
                if op.op == "add":
                    members |= given
                elif op.op == "replace":
                    members = given
                else:  # without a list, everybody
                    members = members - given if value else set()
            elif path.lower() in ("displayname", "externalid") and op.op != "remove":
                now["displayName" if path.lower() == "displayname" else "externalId"] = value
    now["members"] = [{"value": m} for m in members]
    return _save(db, group, link, _valid(s.ScimGroupIn, now))


def delete_group(db: TenantSession, group_id: str) -> None:
    group, _ = _group(db, group_id)
    audit.record(
        db, "group.deleted", entity_type="group", entity_id=str(group.id), actor_ref=None
    )  # fmt: skip
    db.delete(group)
    db.flush()


# ---------------------------------------------------------------------------- about this service


def about() -> Json:
    no = {"supported": False}
    return {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
        "patch": {"supported": True},
        "bulk": {**no, "maxOperations": 0, "maxPayloadSize": 0},
        "filter": {"supported": True, "maxResults": MAX_PAGE},
        "changePassword": no,
        "sort": no,
        "etag": no,
        "authenticationSchemes": [
            {
                "type": "oauthbearertoken",
                "name": "Bearer token",
                "description": "The directory token from the organisation's settings",
            }
        ],
    }


def resource_types() -> Json:
    base = {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"]}
    more = [{"schema": ENTERPRISE, "required": False}]
    found: list[Json] = [
        {**base, "id": "User", "name": "User", "endpoint": "/Users", "schema": USER,
         "schemaExtensions": more},
        {**base, "id": "Group", "name": "Group", "endpoint": "/Groups", "schema": GROUP},
    ]  # fmt: skip
    return _list(found, len(found), 1)


def schemas() -> Json:
    def attribute(name: str, kind: str = "string", **more: Any) -> Json:
        return {
            "name": name, "type": kind, "multiValued": False, "required": False,
            "mutability": "readWrite", "returned": "default", "uniqueness": "none", **more,
        }  # fmt: skip

    names = [attribute(n) for n in ("formatted", "givenName", "familyName")]
    refs = [attribute("value"), attribute("primary", "boolean")]
    found: list[Json] = [
        {"id": USER, "name": "User", "attributes": [
            attribute("userName", required=True, uniqueness="server"),
            attribute("externalId"), attribute("displayName"), attribute("title"),
            attribute("active", "boolean"), attribute("name", "complex", subAttributes=names),
            attribute("emails", "complex", multiValued=True, subAttributes=refs),
        ]},
        {"id": ENTERPRISE, "name": "EnterpriseUser", "attributes": [attribute("department")]},
        {"id": GROUP, "name": "Group", "attributes": [
            attribute("displayName", required=True), attribute("externalId"),
            attribute("members", "complex", multiValued=True, subAttributes=refs[:1]),
        ]},
    ]  # fmt: skip
    return _list(found, len(found), 1)
