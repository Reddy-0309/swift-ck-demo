from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.core import audit
from app.core.capabilities import ADMIN_ROLE, ALLOWED_ROLES, GOVERNANCE_ROLES, Cap
from app.core.config import SUPPORTED_LANGUAGES
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Organisation, User, UserStatus
from app.repositories import engagement
from app.repositories import identity as repo
from app.services import auth


@dataclass
class NewUser:
    login_id: str
    display_name: str
    roles: list[str]
    email: str | None = None
    language: str = "en"
    is_minor: bool = False
    work_role: str | None = None
    department: str | None = None
    location: str | None = None
    hired_on: date | None = None
    review_languages: list[str] | None = None


@dataclass
class Listed:
    user: User
    review_languages: list[str]


PROFILE = {
    "display_name",
    "email",
    "language",
    "work_role",
    "department",
    "location",
    "hired_on",
}


def _org(db: TenantSession, *, lock: bool = False) -> Organisation:
    org = repo.organisation(db, lock=lock)
    if org is None:
        raise NotFound("Organisation not found")
    return org


def get(db: TenantSession, user_id: uuid.UUID, *, lock: bool = False) -> User:
    user = repo.user(db, user_id, lock=lock)
    if user is None:
        raise NotFound("User not found")
    return user


def _check_languages(values: list[str]) -> None:
    if bad := sorted(set(values) - set(SUPPORTED_LANGUAGES)):
        raise Invalid(f"Unsupported language: {', '.join(bad)}", code="unsupported_language")


def _check_roles(
    actor: Principal | None, org: Organisation, before: set[str], after: set[str]
) -> None:
    if not after:
        raise Invalid("Choose at least one role", code="role_required")
    if after - ALLOWED_ROLES[org.kind]:
        raise Invalid(
            "A role does not belong to this kind of organisation", code="role_not_allowed"
        )
    if actor is None:  # command line, run by an operator
        return
    # D-02: a client admin cannot make themselves, or anyone, an approver of safety content.
    if (before ^ after) & GOVERNANCE_ROLES and Cap.ORG_MANAGE not in actor.caps:
        raise Forbidden(
            "Only a Swift administrator can change approval roles", code="governance_role"
        )


def _keep_an_admin(db: TenantSession, org: Organisation, user: User) -> None:
    """Call with the organisation row locked, so two admins cannot remove each other."""
    role = ADMIN_ROLE[org.kind]
    if (
        role in user.roles
        and user.status == UserStatus.ACTIVE
        and not repo.other_active_admins(db, role, user.id)
    ):
        raise Conflict(
            "The organisation needs at least one active administrator", code="last_admin"
        )


def keep_an_admin(db: TenantSession, user: User) -> None:
    _keep_an_admin(db, _org(db, lock=True), user)


def open_minor(db: TenantSession, actor: Principal, user: User) -> str | None:
    """A parent agreed. A code for somebody who has no password yet."""
    if user.password_hash is None and user.origin == "console":
        user.status = UserStatus.INVITED.value
        db.flush()
        return auth.issue_code(db, user, _org(db), "invite", actor_ref=actor.actor_ref)
    set_status(db, _org(db), user, UserStatus.ACTIVE, actor_ref=actor.actor_ref)
    return None


def close_minor(db: TenantSession, actor: Principal, user: User) -> None:
    if user.status == UserStatus.ACTIVE:
        set_status(db, _org(db), user, UserStatus.SUSPENDED, actor_ref=actor.actor_ref)


def page(
    db: TenantSession, *, search: str, status: str | None, limit: int, offset: int
) -> tuple[list[Listed], int]:
    rows, total = repo.users(db, search=search, status=status, limit=limit, offset=offset)
    languages = repo.languages(db, [u.id for u in rows])
    return [Listed(u, languages.get(u.id, [])) for u in rows], total


def listed(db: TenantSession, user: User) -> Listed:
    return Listed(user, repo.languages(db, [user.id]).get(user.id, []))


def create(
    db: TenantSession, actor: Principal | None, new: NewUser, *, source: str = "console"
) -> tuple[User, str | None]:
    org = _org(db)
    roles = set(new.roles)
    _check_roles(actor, org, set(), roles)
    _check_languages([new.language, *(new.review_languages or [])])
    if new.is_minor and roles != {"worker"}:
        raise Invalid("People under 18 can only be learners", code="minor_role")
    user = User(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        login_id=new.login_id.strip(),
        email=new.email,
        display_name=new.display_name.strip(),
        roles=sorted(roles),
        status=UserStatus.INVITED.value,
        is_minor=new.is_minor,
        language=new.language,
        work_role=new.work_role,
        department=new.department,
        location=new.location,
        hired_on=new.hired_on,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        raise Conflict("That sign-in name is already in use", code="login_taken") from exc
    if new.review_languages:
        repo.replace_languages(db, user.id, new.review_languages)
    ref = actor.actor_ref if actor else None
    audit.record(
        db,
        "user.created",
        entity_type="user",
        entity_id=str(user.id),
        actor_ref=ref,
        roles=user.roles,
        is_minor=user.is_minor,
        source=source,
    )
    code = None if user.is_minor else auth.issue_code(db, user, org, "invite", actor_ref=ref)
    return user, code


def update(
    db: TenantSession,
    actor: Principal,
    user_id: uuid.UUID,
    row_version: int,
    changes: dict[str, Any],
) -> User:
    org = _org(db, lock=True)
    user = get(db, user_id, lock=True)
    if user.row_version != row_version:
        raise Conflict("Someone else changed this person. Reload and try again.", code="stale")

    changed = [k for k in PROFILE & changes.keys() if getattr(user, k) != changes[k]]
    if "language" in changed:
        _check_languages([changes["language"]])
    if (
        "email" in changed
        and set(user.roles) & GOVERNANCE_ROLES
        and Cap.ORG_MANAGE not in actor.caps
    ):
        # Reset codes go to this address, so changing it is the same as taking the account.
        raise Forbidden("Only a Swift administrator can do this", code="governance_role")
    for key in changed:
        setattr(user, key, changes[key])

    if (languages := changes.get("review_languages")) is not None:
        _check_languages(languages)
        if sorted(set(languages)) != repo.languages(db, [user.id]).get(user.id, []):
            repo.replace_languages(db, user.id, languages)
            changed.append("review_languages")
    if changed:
        user.updated_at = utcnow()
        audit.record(
            db,
            "user.updated",
            entity_type="user",
            entity_id=str(user.id),
            actor_ref=actor.actor_ref,
            fields=sorted(changed),
        )

    if (minor := changes.get("is_minor")) is not None and minor != user.is_minor:
        _change_age(db, actor, org, user, minor)
    if (roles := changes.get("roles")) is not None and set(roles) != set(user.roles):
        _change_roles(db, actor, org, user, set(roles))
    if (status := changes.get("status")) is not None and status != user.status:
        _change_status(db, actor, org, user, UserStatus(status))
    return user


def _change_age(
    db: TenantSession, actor: Principal, org: Organisation, user: User, minor: bool
) -> None:
    from app.services.privacy import consent

    _not_self(actor, user)
    if minor and set(user.roles) != {"worker"}:
        raise Invalid("People under 18 can only be learners", code="minor_role")
    if minor and user.status == UserStatus.ACTIVE:
        # The account waits for a parent from now on.
        set_status(db, org, user, UserStatus.SUSPENDED, actor_ref=actor.actor_ref)
    user.is_minor = minor
    db.flush()
    if minor:
        engagement.leave(db, user.id)
    consent.end(db, actor, user, "leaderboard" if minor else "parental")
    audit.record(
        db, "user.age_changed", entity_type="user", entity_id=str(user.id),
        actor_ref=actor.actor_ref, is_minor=minor,
    )  # fmt: skip


def _not_self(actor: Principal, user: User) -> None:
    if actor.user_id == user.id:
        raise Forbidden("You cannot change your own roles or status", code="self_change")


def _change_roles(
    db: TenantSession, actor: Principal, org: Organisation, user: User, after: set[str]
) -> None:
    _not_self(actor, user)
    before = set(user.roles)
    _check_roles(actor, org, before, after)
    if user.is_minor and after != {"worker"}:
        raise Invalid("People under 18 can only be learners", code="minor_role")
    if ADMIN_ROLE[org.kind] in before - after:
        _keep_an_admin(db, org, user)
    user.roles = sorted(after)
    audit.record(
        db,
        "user.roles_changed",
        entity_type="user",
        entity_id=str(user.id),
        actor_ref=actor.actor_ref,
        before=sorted(before),
        after=user.roles,
    )


def _change_status(
    db: TenantSession, actor: Principal, org: Organisation, user: User, after: UserStatus
) -> None:
    _not_self(actor, user)
    if after == UserStatus.INVITED:
        raise Invalid("Send a new code instead", code="invalid_status")
    set_status(db, org, user, after, actor_ref=actor.actor_ref)


def set_status(
    db: TenantSession, org: Organisation, user: User, after: UserStatus, *, actor_ref: str | None
) -> None:
    """Call with the organisation and the person locked. ``actor_ref`` is None for a directory."""
    before = user.status
    if after == UserStatus.ACTIVE:
        if user.is_minor and not user.consent_id:
            raise Forbidden("A parent or guardian must give consent first", code="consent_required")
        if user.password_hash is None and user.origin == "console":
            raise Conflict("This person has not chosen a password yet", code="not_activated")
    else:
        _keep_an_admin(db, org, user)
        repo.revoke_sessions(db, user.id, utcnow())
        auth.close_content(db, user)
    user.status = after.value
    user.closed_at = utcnow() if after == UserStatus.DEACTIVATED else None
    audit.record(
        db,
        "user.status_changed",
        entity_type="user",
        entity_id=str(user.id),
        actor_ref=actor_ref,
        before=before,
        after=after.value,
    )


def reset_access(
    db: TenantSession, actor: Principal, user_id: uuid.UUID, *, mfa: bool
) -> str | None:
    """A new code, and optionally a cleared authenticator, for someone who is locked out."""
    org, user = _org(db), get(db, user_id, lock=True)
    _not_self(actor, user)
    if user.status not in (UserStatus.INVITED, UserStatus.ACTIVE) or auth.waits_for_parent(user):
        raise Conflict("This account is not open", code="not_open")
    if set(user.roles) & GOVERNANCE_ROLES and Cap.ORG_MANAGE not in actor.caps:
        # Otherwise a client admin could take over an approver's account and approve with it.
        raise Forbidden("Only a Swift administrator can reset an approver", code="governance_role")
    if mfa:
        repo.clear_mfa(db, user.id)
        audit.record(
            db,
            "auth.mfa_removed",
            entity_type="user",
            entity_id=str(user.id),
            actor_ref=actor.actor_ref,
            by_self=False,
        )
    purpose = "invite" if user.status == UserStatus.INVITED else "reset"
    return auth.issue_code(db, user, org, purpose, actor_ref=actor.actor_ref)
