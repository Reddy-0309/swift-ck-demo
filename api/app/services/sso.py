"""Single sign-on with the client's identity provider (docs/SECURITY.md §5).

``start`` sends the browser away, ``returned`` checks what comes back, and ``finish`` opens the
session. No token ever stands in an address: the browser holds a cookie that only it can use.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode

from sqlalchemy.exc import IntegrityError

from app.adapters import outbound
from app.adapters.outbound import OutboundError
from app.core import audit
from app.core.config import get_settings
from app.core.db import TENANT_ID, TenantSession, session_scope
from app.core.errors import Conflict, Forbidden, Invalid, NotFound, Unauthenticated
from app.core.principal import Principal
from app.core.security import constant_equal, seal, sha256_hex, unseal, utcnow
from app.models import (
    ExternalIdentity,
    SignInAttempt,
    SsoConnection,
    User,
    UserStatus,
)
from app.repositories import external as repo
from app.repositories import identity, rows
from app.schemas import external as s
from app.services import auth, oidc

LIFE = timedelta(minutes=10)
PATH = "/api/sso/callback"
#: How long ago a person may have signed in at the provider when we ask them to do it now.
NOW = timedelta(minutes=5)
BASIC, POST = "client_secret_basic", "client_secret_post"


# ---------------------------------------------------------------------------- settings


def offered(db: TenantSession) -> bool:
    row = repo.connection(db)
    return row is not None and row.enabled


def shown(db: TenantSession) -> s.DirectoryOut:
    row, token = repo.connection(db), repo.token(db)
    origin = get_settings().app_origin
    return s.DirectoryOut(
        sso=s.SsoOut(
            issuer=row.issuer, client_id=row.client_id, has_secret=row.sealed_secret is not None,
            domains=row.domains, create_accounts=row.create_accounts, enabled=row.enabled,
            row_version=row.row_version,
        )
        if row else None,
        redirect_uris=[
            f"{o}{PATH}"
            for o in dict.fromkeys([origin, get_settings().portal_origin(db.tenant_id)])
        ],
        scim_url=f"{origin}/api/scim/v2",
        scim_since=token.created_at if token else None,
        scim_last_used=token.last_used_at if token else None,
    )  # fmt: skip


def check_provider(issuer: str) -> None:
    """Ask the provider before anything is saved, outside a transaction."""
    try:
        oidc.describe(issuer)
    except OutboundError as exc:
        raise Invalid(
            "This address did not answer as an identity provider", code=f"provider_{exc.reason}"
        ) from exc


def save(db: TenantSession, actor: Principal, body: s.SsoIn) -> None:
    auth.require_recent(actor)
    row = repo.connection(db, lock=True)
    if (row.row_version if row else 0) != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if body.create_accounts and not body.domains:
        raise Invalid("Add the domains that may create accounts", code="domain_missing")
    if row is None:
        row = SsoConnection(tenant_id=db.tenant_id, issuer="", client_id="")
        db.add(row)
    if (row.issuer, row.client_id) != (body.issuer, body.client_id):
        # Otherwise a new address would be sent the secret that belongs to the old one.
        row.sealed_secret = None
    if body.client_secret is not None:
        given = body.client_secret.get_secret_value()
        row.sealed_secret = seal(given) if given else None
    row.issuer, row.client_id = body.issuer, body.client_id
    row.domains = sorted(set(body.domains))
    row.create_accounts, row.enabled = body.create_accounts, body.enabled
    audit.record(
        db, "sso.changed", entity_type="organisation", entity_id=db.tenant_id,
        actor_ref=actor.actor_ref, enabled=row.enabled, issuer=oidc.host_of(row.issuer),
        create_accounts=row.create_accounts,
    )  # fmt: skip
    db.flush()


# ---------------------------------------------------------------------------- one trip


@dataclass(frozen=True)
class Trip:
    """A value that names its tenant and attempt, then a secret: used as state and as cookie."""

    tenant_id: str
    attempt_id: uuid.UUID
    secret: str

    def __str__(self) -> str:
        return f"{self.tenant_id}.{self.attempt_id.hex}.{self.secret}"

    @staticmethod
    def read(value: str) -> Trip | None:
        parts = value.split(".")
        if len(parts) != 3:
            return None
        try:
            return Trip(parts[0], uuid.UUID(hex=parts[1]), parts[2])
        except ValueError:
            return None


def lost() -> Unauthenticated:
    return Unauthenticated("This sign-in has expired. Start again.", code="sso_expired")


def begin(
    db: TenantSession,
    kind: str,
    origin: str,
    *,
    purpose: str = "sign_in",
    who: Principal | None = None,
    **extra: Any,
) -> tuple[SignInAttempt, Trip, Trip]:
    """The attempt, its state and its cookie."""
    now = utcnow()
    row_id = uuid.uuid4()
    state = Trip(db.tenant_id, row_id, secrets.token_urlsafe(32))
    cookie = Trip(db.tenant_id, row_id, secrets.token_urlsafe(32))
    row = SignInAttempt(
        id=row_id, tenant_id=db.tenant_id, kind=kind, purpose=purpose, origin=origin,
        state_hash=sha256_hex(state.secret), browser_hash=sha256_hex(cookie.secret),
        nonce=secrets.token_urlsafe(32), user_id=who.user_id if who else None,
        session_id=who.session_id if who else None, created_at=now, expires_at=now + LIFE, **extra,
    )  # fmt: skip
    db.add(row)
    db.flush()
    return row, state, cookie


def take_back(kind: str, state: str, cookie: str) -> SignInAttempt:
    """The attempt, which this call uses up. Both halves must come from the same browser."""
    sent, held = Trip.read(state), Trip.read(cookie)
    if (
        sent is None
        or held is None
        or (sent.tenant_id, sent.attempt_id) != (held.tenant_id, held.attempt_id)
    ):
        raise lost()
    with session_scope(sent.tenant_id) as db:
        row = rows.one(db, SignInAttempt, sent.attempt_id, lock=True)
        if (
            row is None
            or row.kind != kind
            or row.returned_at
            or row.expires_at <= utcnow()
            or not constant_equal(row.state_hash, sha256_hex(sent.secret))
            or not constant_equal(row.browser_hash, sha256_hex(held.secret))
        ):
            raise lost()
        row.returned_at = utcnow()
    return row


def origin_of(state: str) -> str:
    """Where a trip began, to say there that it failed."""
    sent = Trip.read(state)
    if sent and TENANT_ID.match(sent.tenant_id):
        with session_scope(sent.tenant_id) as db:
            if row := rows.one(db, SignInAttempt, sent.attempt_id):
                return row.origin
    return get_settings().app_origin


def _open(db: TenantSession) -> SsoConnection:
    row, org = repo.connection(db), identity.organisation(db)
    if row is None or not row.enabled or org is None or not org.active:
        raise NotFound("Single sign-on is not set up here", code="sso_not_set_up")
    return row


def _describe(issuer: str) -> dict[str, Any]:
    try:
        return oidc.describe(issuer)
    except OutboundError as exc:
        raise Unauthenticated(
            "Your organisation's sign-in did not answer", code="provider_unavailable"
        ) from exc


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def at_home(origin: str, org_id: str) -> None:
    """A client's own address signs in that client's people only."""
    if get_settings().portal_org(origin) not in (None, org_id):
        raise Forbidden("Use your own organisation's address", code="other_portal")


def start(
    tenant_id: str, origin: str, *, purpose: str = "sign_in", who: Principal | None = None
) -> tuple[str, str]:
    """Where to send the browser, and the cookie it must bring back."""
    with session_scope(tenant_id) as db:
        config = _open(db)
    if purpose == "link" and who:
        auth.require_recent(who)
    said = _describe(config.issuer)
    verifier = secrets.token_urlsafe(48)
    with session_scope(tenant_id) as db:
        row, state, cookie = begin(
            db, "sso", origin, purpose=purpose, who=who, sealed_verifier=seal(verifier)
        )
        query = {
            "response_type": "code",
            "client_id": config.client_id,
            "redirect_uri": origin + PATH,
            "scope": "openid email profile",
            "state": str(state),
            "nonce": row.nonce,
            "code_challenge": _challenge(verifier),
            "code_challenge_method": "S256",
        }
    if purpose == "confirm":
        query |= {"prompt": "login", "max_age": "0"}
    page = said["authorization_endpoint"]
    return f"{page}{'&' if '?' in page else '?'}{urlencode(query)}", str(cookie)


def _exchange(config: SsoConnection, said: dict[str, Any], row: SignInAttempt, code: str) -> str:
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": row.origin + PATH,
        "code_verifier": unseal(row.sealed_verifier or ""),
    }
    headers = {"Accept": "application/json"}
    if config.sealed_secret is None:
        form["client_id"] = config.client_id
    elif BASIC in (methods := said.get("token_endpoint_auth_methods_supported") or [BASIC]):
        pair = f"{quote(config.client_id, safe='')}:{quote(unseal(config.sealed_secret), safe='')}"
        headers["Authorization"] = f"Basic {base64.b64encode(pair.encode()).decode()}"
    elif POST in methods:
        form |= {"client_id": config.client_id, "client_secret": unseal(config.sealed_secret)}
    try:
        answer = outbound.fetch("POST", said["token_endpoint"], headers=headers, form=form)
        body = answer.json() if answer.ok else None
    except OutboundError as exc:
        raise Unauthenticated(
            "Your organisation's sign-in did not answer", code="provider_unavailable"
        ) from exc
    token = body.get("id_token") if isinstance(body, dict) else None
    if not isinstance(token, str):
        raise Unauthenticated("Your organisation refused this sign-in", code="provider_refused")
    return token


def returned(*, state: str, code: str, issuer: str | None, cookie: str) -> tuple[str, str]:
    """Check the answer. Returns the origin to go back to and what the trip was for."""
    row = take_back("sso", state, cookie)
    with session_scope(row.tenant_id) as db:
        config = _open(db)
    if not code:
        raise Unauthenticated("Your organisation refused this sign-in", code="provider_refused")
    if issuer is not None and issuer != config.issuer:
        raise Unauthenticated("The answer came from somebody else", code="wrong_issuer")
    said = _describe(config.issuer)
    claims = oidc.read(
        _exchange(config, said, row, code), keys_url=said["jwks_uri"], issuer=config.issuer,
        client_id=config.client_id, nonce=row.nonce,
    )  # fmt: skip
    proved = _time(claims.get("auth_time"))
    with session_scope(row.tenant_id) as db:
        kept = rows.one(db, SignInAttempt, row.id, lock=True)
        assert kept is not None
        subject = str(claims["sub"])
        if row.purpose == "link":
            _link(db, kept, config, subject)
        elif row.purpose == "confirm":
            _confirm(db, kept, config, subject, proved)
        else:
            user = _person(db, config, subject, claims)
            kept.user_id = user.id
        kept.verified_at, kept.proved_at = utcnow(), proved
    return row.origin, row.purpose


def _time(value: object) -> datetime | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        return datetime.fromtimestamp(value, UTC)
    except (OverflowError, ValueError, OSError):
        return None


def join(db: TenantSession, user: User, kind: str, issuer: str, subject: str) -> None:
    db.add(
        ExternalIdentity(
            id=uuid.uuid4(), tenant_id=db.tenant_id, user_id=user.id, kind=kind, issuer=issuer,
            subject=subject, created_at=utcnow(),
        )
    )  # fmt: skip
    audit.record(
        db, "auth.identity_linked", entity_type="user", entity_id=str(user.id),
        actor_ref=str(user.actor_ref), kind=kind,
    )  # fmt: skip
    db.flush()


def _usable(user: User | None) -> User:
    if user is None or user.status != UserStatus.ACTIVE:
        raise Unauthenticated("This account is not open", code="account_closed")
    return user


def _person(db: TenantSession, config: SsoConnection, subject: str, claims: dict[str, Any]) -> User:
    if known := repo.identity(db, "sso", config.issuer, subject):
        return _usable(identity.user(db, known.user_id))
    # The client's directory may have told us about this person already, by the provider's own id.
    ids = [str(i) for i in (subject, claims.get("oid")) if i]
    listed = [identity.user(db, r.user_id) for r in repo.scim_user_by_external(db, ids)]
    made = [u for u in listed if u and u.origin == "scim" and u.roles == ["worker"]]
    if len(made) == 1:
        user = _usable(made[0])
        join(db, user, "sso", config.issuer, subject)
        return user
    if not config.create_accounts:
        raise Unauthenticated("Ask your administrator for an account", code="account_unknown")
    email = str(claims.get("email") or "").strip().lower()
    if claims.get("email_verified") is not True or "@" not in email:
        raise Unauthenticated("Your email address is not verified", code="email_not_verified")
    if email.rsplit("@", 1)[1] not in config.domains:
        raise Unauthenticated("Your email domain is not allowed here", code="domain_not_allowed")
    user = new_person(
        db, login=email, name=str(claims.get("name") or email.split("@")[0]), email=email,
        origin="sso",
    )  # fmt: skip
    join(db, user, "sso", config.issuer, subject)
    return user


def new_person(
    db: TenantSession,
    *,
    login: str,
    name: str,
    origin: str,
    email: str | None = None,
    role: str = "worker",
    **more: Any,
) -> User:
    """An open account without a password. A worker, unless an LTI setting says otherwise."""
    org = identity.organisation(db)
    assert org is not None
    clean = " ".join("".join(c if c.isprintable() else " " for c in name).split())
    user = User(
        id=uuid.uuid4(), tenant_id=db.tenant_id, login_id=login[:120], email=email,
        display_name=clean[:120] or login[:120], roles=[role], status=UserStatus.ACTIVE.value,
        origin=origin, language=org.default_language, **more,
    )  # fmt: skip
    if identity.user_by_login(db, user.login_id):
        raise Conflict("An account with this sign-in name exists", code="account_exists")
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        raise Conflict("An account with this sign-in name exists", code="account_exists") from exc
    audit.record(
        db, "user.created", entity_type="user", entity_id=str(user.id), actor_ref=None,
        roles=user.roles, is_minor=False, source=origin,
    )  # fmt: skip
    return user


def _link(db: TenantSession, row: SignInAttempt, config: SsoConnection, subject: str) -> None:
    session = identity.session(db, row.session_id) if row.session_id else None
    if session is None or session.revoked_at or session.user_id != row.user_id:
        raise lost()
    known = repo.identity(db, "sso", config.issuer, subject)
    if known and known.user_id != row.user_id:
        raise Conflict("This is connected to another account", code="identity_taken")
    if known is None:
        assert row.user_id
        join(db, _usable(identity.user(db, row.user_id)), "sso", config.issuer, subject)


def _confirm(
    db: TenantSession,
    row: SignInAttempt,
    config: SsoConnection,
    subject: str,
    proved: datetime | None,
) -> None:
    """Somebody without a password shows again who they are, at their provider."""
    known = repo.identity(db, "sso", config.issuer, subject)
    if known is None or known.user_id != row.user_id or row.session_id is None:
        raise Forbidden("Sign in as yourself", code="other_person")
    if proved is None or utcnow() - proved > NOW:
        raise Forbidden("Sign in again at your organisation", code="not_recent")
    session = identity.session(db, row.session_id, lock=True)
    if session is None or session.revoked_at:
        raise lost()
    session.authenticated_at = utcnow()
    audit.record(
        db, "auth.reauthenticated", entity_type="user", entity_id=str(row.user_id),
        actor_ref=str(_usable(identity.user(db, known.user_id)).actor_ref),
    )  # fmt: skip


def finish(cookie: str, *, user_agent: str) -> auth.Issued | auth.NextStep:
    """Open the session, once. The same rules for a second factor apply as with a password."""
    held = Trip.read(cookie)
    if held is None:
        raise lost()
    with session_scope(held.tenant_id) as db:
        row = rows.one(db, SignInAttempt, held.attempt_id, lock=True)
        if (
            row is None
            or row.kind != "sso"
            or row.purpose != "sign_in"
            or row.verified_at is None
            or row.used_at
            or row.user_id is None
            or row.expires_at <= utcnow()
            or not constant_equal(row.browser_hash, sha256_hex(held.secret))
        ):
            raise lost()
        row.used_at = utcnow()
        # Without a time from the provider, the person has to show it again for risky changes.
        proved = row.proved_at or utcnow() - timedelta(days=1)
        return auth.enter(db, row.user_id, proved_at=proved, user_agent=user_agent)


def forget_old(db: TenantSession) -> None:
    repo.forget_attempts(db, utcnow())


# ---------------------------------------------------------------------------- own account


def own(db: TenantSession, who: Principal) -> list[s.IdentityOut]:
    return [
        s.IdentityOut(id=r.id, issuer=oidc.host_of(r.issuer), created_at=r.created_at)
        for r in repo.identities(db, who.user_id)
        if r.kind == "sso"
    ]


def unlink(db: TenantSession, who: Principal, identity_id: uuid.UUID) -> None:
    auth.require_recent(who)
    row = rows.one(db, ExternalIdentity, identity_id)
    if row is None or row.user_id != who.user_id:
        raise NotFound("Connection not found")
    user = identity.user(db, who.user_id)
    if user is None or user.password_hash is None:
        raise Conflict("Choose a password first", code="no_password")
    db.delete(row)
    audit.record(
        db, "auth.identity_unlinked", entity_type="user", entity_id=str(who.user_id),
        actor_ref=who.actor_ref, kind=row.kind,
    )  # fmt: skip
