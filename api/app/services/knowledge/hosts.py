"""Client applications that ask Swift for guidance (Model B, docs/SECURITY.md T9).

A request carries the application's API key and a short claim about its user, signed with a second
secret. Both secrets are shown once. Nothing here can reach a language model.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from app.core import audit
from app.core.config import get_settings
from app.core.db import TenantSession, session_scope
from app.core.errors import Conflict, Forbidden, NotFound, Unauthenticated
from app.core.principal import Principal
from app.core.security import constant_equal, seal, unseal, utcnow
from app.models import HostApp, HostDeployment, HostKey
from app.repositories import delivery as repo
from app.schemas.contracts import C1ContextRequest, C2KnowledgeResponse, Outcome
from app.services import auth, limits
from app.services.knowledge import resolve
from app.services.knowledge.delivery import Reader

AUDIENCE = "swift-knowledge"
CLAIM_LIFE = 300
CLOCK = 30
_KEY = re.compile(r"sck_host_([a-z0-9][a-z0-9-]{1,62})\.([0-9a-f]{32})\.([A-Za-z0-9_-]{43})")
_JTI = re.compile(r"[A-Za-z0-9._-]{8,64}")


def _digest(value: str) -> str:
    pepper = get_settings().host_key_pepper.get_secret_value().encode()
    return hmac.new(pepper, value.encode(), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------------------- administration


@dataclass(frozen=True)
class Secrets:
    """Shown once. Only a hash of the first and a sealed copy of the second are stored."""

    api_key: str
    claim_secret: str


def listing(db: TenantSession) -> tuple[Sequence[HostApp], Sequence[HostDeployment]]:
    return repo.hosts(db), repo.deployments(db)


def get(db: TenantSession, host_id: uuid.UUID, *, lock: bool = False) -> HostApp:
    row = repo.host(db, host_id, lock=lock)
    if row is None:
        raise NotFound("Application not found")
    return row


def _event(db: TenantSession, action: str, host: HostApp, ref: str | None, **more: Any) -> None:
    audit.record(db, action, entity_type="host_app", entity_id=str(host.id), actor_ref=ref, **more)


def _new_key(db: TenantSession, host: HostApp) -> Secrets:
    key_id = uuid.uuid4()
    made = Secrets(
        f"sck_host_{db.tenant_id}.{key_id.hex}.{secrets.token_urlsafe(32)}",
        secrets.token_urlsafe(48),
    )
    db.add(
        HostKey(
            id=key_id,
            tenant_id=db.tenant_id,
            host_app_id=host.id,
            key_hash=_digest(made.api_key),
            sealed_secret=seal(made.claim_secret),
            created_at=utcnow(),
        )
    )
    db.flush()
    return made


def _name_is_free(db: TenantSession, name: str, own: uuid.UUID | None = None) -> None:
    if any(h.name.casefold() == name.casefold() and h.id != own for h in repo.hosts(db)):
        raise Conflict("Another application has this name", code="name_taken")


def create(
    db: TenantSession, actor: Principal, *, name: str, work_roles: list[str]
) -> tuple[HostApp, Secrets]:
    auth.require_recent(actor)
    _name_is_free(db, name)
    host = HostApp(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        name=name,
        status="active",
        work_roles=work_roles,
        created_by_ref=actor.actor_ref,
        created_at=utcnow(),
    )
    db.add(host)
    db.flush()
    _event(db, "host.created", host, actor.actor_ref, work_roles=work_roles)
    return host, _new_key(db, host)


def rotate(db: TenantSession, actor: Principal, host_id: uuid.UUID) -> tuple[HostApp, Secrets]:
    """The old key stops with this transaction."""
    auth.require_recent(actor)
    host = get(db, host_id, lock=True)
    if old := repo.live_key(db, host.id):
        old.revoked_at = utcnow()
        db.flush()
    made = _new_key(db, host)
    _event(db, "host.key_rotated", host, actor.actor_ref)
    return host, made


def change(
    db: TenantSession,
    actor: Principal,
    host_id: uuid.UUID,
    *,
    row_version: int,
    name: str,
    work_roles: list[str],
    active: bool,
) -> HostApp:
    host = get(db, host_id, lock=True)
    if host.row_version != row_version:
        raise Conflict("Someone else changed this application first", code="stale")
    status = "active" if active else "disabled"
    wider = set(work_roles) - set(host.work_roles) or (active and host.status == "disabled")
    if wider:  # stopping one is never held up
        auth.require_recent(actor)
    _name_is_free(db, name, host.id)
    fields = [
        f
        for f, new in (("name", name), ("work_roles", work_roles), ("status", status))
        if getattr(host, f) != new
    ]
    host.name, host.work_roles, host.status = name, work_roles, status
    db.flush()
    if fields:
        _event(db, "host.changed", host, actor.actor_ref, fields=fields, status=status)
    return host


# ---------------------------------------------------------------------------- requests


@contextmanager
def session(api_key: str, ip: str) -> Iterator[tuple[TenantSession, HostApp, HostKey]]:
    """A transaction in the tenant that the key belongs to, if the key is right."""
    match = _KEY.fullmatch(api_key)
    if match is None:
        raise _bad_key(ip)
    with session_scope(match.group(1)) as db:
        key = repo.host_key(db, uuid.UUID(match.group(2)))
        given = _digest(api_key)
        # Compared even when nothing was found, so the time taken says nothing.
        right = constant_equal(given, key.key_hash if key else "0" * 64)
        host = repo.host(db, key.host_app_id) if key and right and not key.revoked_at else None
        if key is None or host is None or host.status != "active":
            raise _bad_key(ip)
        limits.hit(limits.RESOLVE_HOST, str(host.id))
        now = utcnow()
        if host.last_used_at is None or now - host.last_used_at > timedelta(minutes=1):
            repo.host_used(db, host.id, now)
        yield db, host, key


def _bad_key(ip: str) -> Unauthenticated:
    limits.hit(limits.HOST_IP, ip)
    return Unauthenticated("The application key is not valid", code="invalid_host_key")


def _refuse(db: TenantSession, host: HostApp, reason: str) -> Unauthenticated:
    _event(db, "host.claim_refused", host, None, reason=reason)
    return Unauthenticated("The user claim is not valid", code=reason, persist=True)


def person(db: TenantSession, host: HostApp, key: HostKey, claim: str) -> Reader:
    """Who the application says is asking. The claim works once and for five minutes at most."""
    try:
        said = jwt.decode(
            claim,
            unseal(key.sealed_secret),
            algorithms=["HS256"],
            audience=AUDIENCE,
            issuer=str(host.id),
            leeway=CLOCK,
            options={"require": ["exp", "iat", "jti", "sub", "aud", "iss"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise _refuse(db, host, "claim_expired") from exc
    except (jwt.PyJWTError, OverflowError) as exc:
        raise _refuse(db, host, "claim_invalid") from exc
    issued, expires, jti, sub = (said[k] for k in ("iat", "exp", "jti", "sub"))
    if not all(type(x) in (int, float) for x in (issued, expires)):
        raise _refuse(db, host, "claim_invalid")
    if not isinstance(jti, str) or not _JTI.fullmatch(jti) or not 0 < len(str(sub)) <= 200:
        raise _refuse(db, host, "claim_invalid")
    if not 0 < expires - issued <= CLAIM_LIFE:
        raise _refuse(db, host, "claim_too_long")
    until = datetime.fromtimestamp(expires + CLOCK, UTC)
    if not repo.use_claim(db, host.id, jti, until):
        raise _refuse(db, host, "claim_replayed")
    claimed = said.get("roles", [])
    names = (
        {r.casefold() for r in claimed if isinstance(r, str)} if type(claimed) is list else set()
    )
    allowed = frozenset(names & {r.casefold() for r in host.work_roles})
    # The same person keeps one pseudonym, and nobody can get back from it to the host's id.
    return Reader("h-" + _digest(f"{db.tenant_id}:{host.id}:{sub}")[:40], work_roles=allowed)


def ask(
    db: TenantSession, host: HostApp, who: Reader, request: C1ContextRequest
) -> C2KnowledgeResponse:
    if request.host_app_id != str(host.id):
        raise Forbidden("This request names another application", code="host_mismatch")
    reply = resolve.resolve(db, who, request, channel="host")
    if reply.outcome is Outcome.ANSWER:
        assert reply.object_id
        guide_id = uuid.UUID(reply.object_id)
        repo.note_dependent(db, guide_id, "host", str(host.id), host.name, utcnow())
    return reply
