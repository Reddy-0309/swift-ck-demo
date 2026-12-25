"""Sign-in, sessions and second factors (docs/SECURITY.md §5)."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

from app.core import audit
from app.core.capabilities import MFA_AFTER_NOTICE, MFA_ALWAYS, capabilities
from app.core.config import SUPPORTED_LANGUAGES, SWIFT_TENANT, get_settings
from app.core.db import TenantSession, session_scope
from app.core.errors import Conflict, Forbidden, Invalid, NotFound, Unauthenticated
from app.core.principal import Principal
from app.core.security import (
    AccessClaims,
    code_hash,
    constant_equal,
    hash_password,
    human_code,
    issue_access,
    issue_challenge,
    match_totp,
    needs_rehash,
    new_totp_secret,
    normalise_code,
    password_problem,
    read_challenge,
    seal,
    sha256_hex,
    unseal,
    utcnow,
    verify_password,
)
from app.models import (
    OneTimeCode,
    Organisation,
    RecoveryCode,
    TotpDevice,
    User,
    UserSession,
    UserStatus,
)
from app.repositories import identity as repo
from app.repositories import learn
from app.services import field as phones
from app.services import limits, mail

#: Two tabs may refresh at the same moment; the slower one still holds the old cookie.
REFRESH_GRACE = timedelta(seconds=10)
ROTATION = 16
RECENT = timedelta(minutes=10)
#: How long somebody may go on without an authenticator after the first sign-in that asks (D-19).
MFA_NOTICE = timedelta(days=14)


@dataclass
class Issued:
    access_token: str
    expires_in: int
    refresh_token: str | None = None
    refresh_expires: datetime | None = None
    recovery_codes: list[str] = field(default_factory=list)


@dataclass
class NextStep:
    step: str  # "mfa" or "mfa_enrol"
    challenge: str


def _refused(message: str = "The sign-in details are not correct") -> Unauthenticated:
    return Unauthenticated(message, code="invalid_credentials", persist=True)


def _audit(db: TenantSession, action: str, user: User | None, **details: Any) -> None:
    audit.record(
        db,
        action,
        entity_type="user",
        entity_id=str(user.id) if user else "unknown",
        actor_ref=str(user.actor_ref) if user else None,
        **details,
    )


def mfa_required(user: User, org: Organisation) -> bool:
    return bool(set(user.roles) & (MFA_ALWAYS | set(org.mfa_roles)))


def mfa_expected(user: User, org: Organisation) -> bool:
    """Decision D-19. Demo accounts are shared, so nobody may lock the others out of them."""
    if org.synthetic and not get_settings().is_production:
        return False
    return bool(set(user.roles) & MFA_AFTER_NOTICE[org.kind])


def _notice_over(db: TenantSession, user: User, org: Organisation) -> bool:
    if not mfa_expected(user, org):
        return False
    if user.mfa_due_at is None:
        repo.start_mfa_notice(db, user, utcnow() + MFA_NOTICE)
        return False
    return user.mfa_due_at <= utcnow()


# --------------------------------------------------------------------------- sign-in


def sign_in(
    db: TenantSession, login_id: str, password: str, *, user_agent: str
) -> Issued | NextStep:
    """``db`` is already in the organisation the person named, whether or not it exists."""
    limits.reserve_attempt("password", db.tenant_id, login_id)
    org = repo.organisation(db)
    user = repo.user_by_login(db, login_id) if org else None
    good = verify_password(password, user.password_hash if user else None)
    if org is None:
        raise _refused()
    if not good or user is None or not org.active or user.status != UserStatus.ACTIVE:
        _audit(db, "auth.sign_in_failed", user, reason="credentials" if not good else "inactive")
        raise _refused()
    limits.clear_attempts("password", db.tenant_id, login_id)
    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)

    return _next(db, user, org, user_agent=user_agent)


def enter(
    db: TenantSession, user_id: uuid.UUID, *, proved_at: datetime, user_agent: str
) -> Issued | NextStep:
    """For somebody whom another system has just vouched for. The caller has checked that."""
    user, org = _challenged(db, user_id)
    return _next(db, user, org, user_agent=user_agent, proved_at=proved_at)


def _next(
    db: TenantSession,
    user: User,
    org: Organisation,
    *,
    user_agent: str,
    proved_at: datetime | None = None,
) -> Issued | NextStep:
    device = repo.totp(db, user.id)
    if device and device.confirmed_at:
        return NextStep("mfa", issue_challenge("verify", str(user.id), db.tenant_id))
    if mfa_required(user, org) or _notice_over(db, user, org):
        return NextStep("mfa_enrol", issue_challenge("enrol", str(user.id), db.tenant_id))
    return _start_session(db, user, org, mfa=False, user_agent=user_agent, proved_at=proved_at)


def close_content(db: TenantSession, user: User | None) -> None:
    """Open packages and videos end together with the session they were opened from."""
    if user:
        now = utcnow()
        learn.end_launches(db, now, viewer_ref=str(user.actor_ref))
        learn.end_plays(db, str(user.actor_ref), now)


def _start_session(
    db: TenantSession,
    user: User,
    org: Organisation,
    *,
    mfa: bool,
    user_agent: str,
    proved_at: datetime | None = None,
) -> Issued:
    now = utcnow()
    if org.single_session:
        repo.revoke_sessions(db, user.id, now)
        close_content(db, user)
    secret = secrets.token_urlsafe(32)
    row = UserSession(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        user_id=user.id,
        refresh_hash=sha256_hex(secret),
        rotated_at=now,
        created_at=now,
        last_seen_at=now,
        authenticated_at=min(proved_at, now) if proved_at else now,
        expires_at=now + timedelta(days=get_settings().session_days),
        mfa=mfa,
        user_agent=user_agent[:300],
    )
    db.add(row)
    _audit(db, "auth.signed_in", user, mfa=mfa)
    return _issue(row, secret)


def _issue(row: UserSession, secret: str | None) -> Issued:
    rotation = row.refresh_hash[:ROTATION] if secret else None
    claims = AccessClaims(str(row.user_id), row.tenant_id, str(row.id), rotation)
    token, seconds = issue_access(claims)
    refresh = f"{row.tenant_id}.{row.id}.{secret}" if secret else None
    return Issued(token, seconds, refresh, row.expires_at if secret else None)


def split_refresh(token: str) -> tuple[str, uuid.UUID, str] | None:
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        return parts[0], uuid.UUID(parts[1]), parts[2]
    except ValueError:
        return None


def refresh(db: TenantSession, session_id: uuid.UUID, secret: str) -> Issued:
    now = utcnow()
    row = repo.session(db, session_id, lock=True)
    ended = Unauthenticated("The session has ended", code="session_ended", persist=True)
    if row is None or row.revoked_at or row.expires_at <= now:
        raise ended
    given = sha256_hex(secret)
    if not constant_equal(given, row.refresh_hash):
        previous = row.previous_hash is not None and constant_equal(given, row.previous_hash)
        if previous and now - row.rotated_at <= REFRESH_GRACE:
            return _issue(row, None)
        if not previous or row.delivered:
            # An old token came back: someone copied it. End the session for everyone holding it.
            row.revoked_at = now
            close_content(db, repo.user(db, row.user_id))
            _audit(db, "auth.refresh_reused", repo.user(db, row.user_id))
            raise ended
        # The last answer never arrived, for example because the connection broke. Give another
        # one. If the lost one is ever presented, it is an unknown token and ends the session.
    user, org = repo.user(db, row.user_id), repo.organisation(db)
    if user is None or org is None or user.status != UserStatus.ACTIVE or not org.active:
        row.revoked_at = now
        raise ended
    fresh = secrets.token_urlsafe(32)
    row.previous_hash, row.refresh_hash, row.rotated_at = given, sha256_hex(fresh), now
    row.delivered = False
    return _issue(row, fresh)


def sign_out(db: TenantSession, session_id: uuid.UUID, secret: str) -> None:
    row = repo.session(db, session_id, lock=True)
    if row is None or row.revoked_at:
        return
    if sha256_hex(secret) in (row.refresh_hash, row.previous_hash):
        row.revoked_at = utcnow()
        phones.forget_session(db, row.id)  # the phone deletes its copy first
        close_content(db, repo.user(db, row.user_id))
        _audit(db, "auth.signed_out", repo.user(db, row.user_id))


# --------------------------------------------------------------------------- requests


def authenticate(claims: AccessClaims, requested_org: str | None) -> Principal:
    """Check the session on every request, so sign-out and suspension work at once."""
    now = utcnow()
    ended = Unauthenticated("Sign in again", code="session_ended")
    try:
        session_id = uuid.UUID(claims.session_id)
    except ValueError:
        raise ended from None
    with session_scope(claims.tenant_id) as db:
        row = repo.session(db, session_id)
        if row is None or row.revoked_at or row.expires_at <= now:
            raise ended
        user, org = repo.user(db, row.user_id), repo.organisation(db)
        if user is None or org is None or not org.active or user.status != UserStatus.ACTIVE:
            raise ended
        if str(user.id) != claims.user_id:
            raise ended
        acting = db.tenant_id
        if requested_org and requested_org != db.tenant_id:
            if db.tenant_id != SWIFT_TENANT:
                raise NotFound("Organisation not found")
            if row.active_org != requested_org:
                # Another tab moved to a different client. Never write to the wrong one.
                raise Conflict("Open this organisation again", code="organisation_changed")
            if repo.assignment(db, user.id, requested_org) is None:
                raise NotFound("Organisation not found")
            acting = requested_org
        if claims.rotation and not row.delivered and row.refresh_hash.startswith(claims.rotation):
            repo.note_delivered(db, row)
        if now - row.last_seen_at > timedelta(minutes=1):
            row.last_seen_at = now
        return Principal(
            user_id=user.id,
            actor_ref=str(user.actor_ref),
            display_name=user.display_name,
            home_tenant=db.tenant_id,
            tenant_id=acting,
            session_id=row.id,
            roles=tuple(user.roles),
            caps=capabilities(user.roles),
            authenticated_at=row.authenticated_at,
            synthetic=org.synthetic,
            mfa=row.mfa,
            working_in=row.active_org,
        )


def waits_for_parent(user: User) -> bool:
    return user.is_minor and user.consent_id is None


def require_recent(principal: Principal) -> None:
    if utcnow() - principal.authenticated_at > RECENT:
        raise Forbidden("Confirm your password to continue", code="reauthentication_required")


def reauthenticate(db: TenantSession, principal: Principal, password: str, code: str) -> None:
    limits.reserve_attempt("reauth", str(principal.user_id))
    user = repo.user(db, principal.user_id)
    row = repo.session(db, principal.session_id, lock=True)
    if user is None or row is None or not verify_password(password, user.password_hash):
        raise Forbidden("The password is not correct", code="invalid_credentials")
    device = repo.totp(db, user.id, lock=True)
    if device and device.confirmed_at and not _use_totp(device, code):
        raise Forbidden("The code is not correct", code="invalid_code")
    limits.clear_attempts("reauth", str(principal.user_id))
    row.authenticated_at = utcnow()
    _audit(db, "auth.reauthenticated", user)


# --------------------------------------------------------------------------- second factor


def _use_totp(device: TotpDevice, code: str) -> bool:
    digits = "".join(c for c in code if c.isdigit())
    step = match_totp(unseal(device.sealed_secret), digits, after_step=device.last_step)
    if step is None:
        return False
    device.last_step = step  # the same code cannot be used twice
    return True


def challenge_tenant(kind: str, token: str) -> tuple[str, uuid.UUID, str | None]:
    parsed = read_challenge(kind, token)
    if parsed is None:
        raise Unauthenticated("This step has expired. Sign in again.", code="challenge_expired")
    user_id, tenant_id, session_id = parsed
    return tenant_id, uuid.UUID(user_id), session_id


def _challenged(db: TenantSession, user_id: uuid.UUID) -> tuple[User, Organisation]:
    user, org = repo.user(db, user_id), repo.organisation(db)
    if user is None or org is None or not org.active or user.status != UserStatus.ACTIVE:
        raise _refused()
    return user, org


def verify_mfa(db: TenantSession, user_id: uuid.UUID, code: str, *, user_agent: str) -> Issued:
    limits.reserve_attempt("mfa", str(user_id))
    user, org = _challenged(db, user_id)
    device = repo.totp(db, user_id, lock=True)
    ok = bool(device and device.confirmed_at and _use_totp(device, code))
    if not ok and len(normalise_code(code)) == 12:
        ok = _use_recovery_code(db, user, code)
    if not ok:
        _audit(db, "auth.sign_in_failed", user, reason="second_factor")
        raise Unauthenticated("The code is not correct", code="invalid_code", persist=True)
    limits.clear_attempts("mfa", str(user_id))
    return _start_session(db, user, org, mfa=True, user_agent=user_agent)


def _use_recovery_code(db: TenantSession, user: User, code: str) -> bool:
    available = repo.recovery_codes(db, user.id)
    given = code_hash(code)
    for row in available:
        if constant_equal(row.code_hash, given):
            row.used_at = utcnow()
            _audit(db, "auth.recovery_code_used", user, remaining=len(available) - 1)
            return True
    return False


def begin_enrolment(db: TenantSession, user_id: uuid.UUID) -> tuple[str, str]:
    """A new secret and its otpauth link. Nothing changes until a code confirms it."""
    user, org = _challenged(db, user_id)
    device = repo.totp(db, user_id, lock=True)
    if device and device.confirmed_at:
        raise Conflict("An authenticator is already set up", code="mfa_already_enrolled")
    secret = new_totp_secret()
    if device:
        device.sealed_secret = seal(secret)
    else:
        db.add(TotpDevice(tenant_id=db.tenant_id, user_id=user_id, sealed_secret=seal(secret)))
    label = quote(f"Swift Platform:{org.id}/{user.login_id}")
    return secret, f"otpauth://totp/{label}?secret={secret}&issuer=Swift%20Platform"


def confirm_enrolment(
    db: TenantSession, user_id: uuid.UUID, code: str, session_id: str | None, *, user_agent: str
) -> Issued:
    limits.reserve_attempt("mfa", str(user_id))
    user, org = _challenged(db, user_id)
    device = repo.totp(db, user_id, lock=True)
    if device is None or device.confirmed_at:
        raise Conflict("Start the set-up again", code="mfa_not_started")
    if not _use_totp(device, code):
        raise Unauthenticated("The code is not correct", code="invalid_code")
    limits.clear_attempts("mfa", str(user_id))
    device.confirmed_at = utcnow()
    codes = [human_code() for _ in range(10)]
    db.add_all(
        RecoveryCode(tenant_id=db.tenant_id, user_id=user_id, code_hash=code_hash(c)) for c in codes
    )
    _audit(db, "auth.mfa_enrolled", user)
    if session_id:  # enrolling from the account page: keep the session that is open
        row = repo.session(db, uuid.UUID(session_id), lock=True)
        if row is None or row.revoked_at or row.user_id != user_id:
            raise Unauthenticated("Sign in again", code="session_ended")
        row.mfa = True
        issued = _issue(row, None)
    else:
        issued = _start_session(db, user, org, mfa=True, user_agent=user_agent)
    issued.recovery_codes = codes
    return issued


def start_own_enrolment(principal: Principal) -> str:
    require_recent(principal)
    return issue_challenge(
        "enrol", str(principal.user_id), principal.home_tenant, str(principal.session_id)
    )


def remove_own_mfa(db: TenantSession, principal: Principal) -> None:
    require_recent(principal)
    user, org = _challenged(db, principal.user_id)
    if mfa_required(user, org) or mfa_expected(user, org):
        raise Forbidden("Your role needs an authenticator", code="mfa_required")
    repo.clear_mfa(db, user.id)
    _audit(db, "auth.mfa_removed", user, by_self=True)


# --------------------------------------------------------------------------- one-time codes


def issue_code(
    db: TenantSession, user: User, org: Organisation, purpose: str, *, actor_ref: str | None
) -> str | None:
    """Send the code by mail, or return it once when the person has no address."""
    now, hours = utcnow(), 72 if purpose == "invite" else 24
    for old in repo.open_codes(db, user.id, now):
        old.used_at = now
    code = human_code()
    db.add(
        OneTimeCode(
            tenant_id=db.tenant_id,
            user_id=user.id,
            purpose=purpose,
            code_hash=code_hash(code),
            created_at=now,
            expires_at=now + timedelta(hours=hours),
        )
    )
    audit.record(
        db,
        "auth.code_issued",
        entity_type="user",
        entity_id=str(user.id),
        actor_ref=actor_ref,
        purpose=purpose,
        delivery="mail" if user.email else "shown",
    )
    if not user.email:
        return code
    mail.queue(
        db,
        to=user.email,
        template=purpose,
        org=org,
        name=user.display_name,
        login=user.login_id,
        code=code,
        hours=hours,
    )
    return None


def forgot_password(db: TenantSession, login_id: str) -> None:
    """Says nothing about whether the account exists. People without mail ask their admin."""
    org = repo.organisation(db)
    user = repo.user_by_login(db, login_id) if org else None
    # Somebody who signs in elsewhere has no password here to forget.
    known = user is not None and user.password_hash is not None
    if org and org.active and user and known and user.email and user.status == UserStatus.ACTIVE:
        issue_code(db, user, org, "reset", actor_ref=str(user.actor_ref))


def _set_password(user: User, password: str) -> None:
    if problem := password_problem(password, user.login_id, user.display_name):
        raise Invalid("Choose a different password", code=problem)
    user.password_hash = hash_password(password)


def activate(db: TenantSession, login_id: str, code: str, password: str) -> None:
    limits.reserve_attempt("code", db.tenant_id, login_id)
    now = utcnow()
    org = repo.organisation(db)
    user = repo.user_by_login(db, login_id) if org else None
    refused = Unauthenticated("The code is not valid or has expired", code="invalid_code")
    if user is None or org is None or not org.active:
        raise refused
    given = code_hash(code)
    match = next(
        (c for c in repo.open_codes(db, user.id, now) if constant_equal(c.code_hash, given)), None
    )
    if match is None or user.status not in (UserStatus.INVITED, UserStatus.ACTIVE):
        raise refused
    if waits_for_parent(user):
        raise Forbidden("A parent or guardian must give consent first", code="consent_required")
    _set_password(user, password)
    limits.clear_attempts("code", db.tenant_id, login_id)
    limits.clear_attempts("password", db.tenant_id, login_id)
    match.used_at, user.status = now, UserStatus.ACTIVE.value
    repo.revoke_sessions(db, user.id, now)
    close_content(db, user)
    _audit(db, "auth.password_set", user, purpose=match.purpose)


def change_password(db: TenantSession, principal: Principal, current: str, new: str) -> None:
    limits.reserve_attempt("reauth", str(principal.user_id))
    user = repo.user(db, principal.user_id)
    if user is None or not verify_password(current, user.password_hash):
        raise Forbidden("The current password is not correct", code="invalid_credentials")
    limits.clear_attempts("reauth", str(principal.user_id))
    _set_password(user, new)
    repo.revoke_sessions(db, user.id, utcnow(), keep=principal.session_id)
    close_content(db, user)
    _audit(db, "auth.password_set", user, purpose="change")


def end_session(db: TenantSession, principal: Principal, session_id: uuid.UUID) -> None:
    row = repo.session(db, session_id, lock=True)
    if row is None or row.user_id != principal.user_id or row.revoked_at:
        raise NotFound("Session not found")
    row.revoked_at = utcnow()
    close_content(db, repo.user(db, row.user_id))
    audit.record(
        db,
        "auth.session_revoked",
        entity_type="user",
        entity_id=str(row.user_id),
        actor_ref=principal.actor_ref,
        by_self=True,
    )


@dataclass
class Profile:
    user: User
    home: Organisation
    mfa_enrolled: bool
    mfa_required: bool
    mfa_due_at: datetime | None


def profile(db: TenantSession, principal: Principal) -> Profile:
    user, org = _challenged(db, principal.user_id)
    device = repo.totp(db, user.id)
    enrolled = bool(device and device.confirmed_at)
    needed, expected = mfa_required(user, org), mfa_expected(user, org)
    due = user.mfa_due_at if expected and not needed and not enrolled else None
    return Profile(user, org, enrolled, needed or expected, due)


def sessions(db: TenantSession, principal: Principal) -> list[UserSession]:
    return list(repo.live_sessions(db, principal.user_id, utcnow()))


def set_language(db: TenantSession, principal: Principal, language: str) -> None:
    if language not in SUPPORTED_LANGUAGES:
        raise Invalid("Unsupported language", code="unsupported_language")
    user, _ = _challenged(db, principal.user_id)
    user.language = language
