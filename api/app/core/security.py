"""Password hashing, signed identity claims and role-based capabilities."""

from __future__ import annotations

import enum
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.core.config import get_settings
from app.core.errors import DomainError

ISSUER = "swift-ck"


class PlatformRole(enum.StrEnum):
    ADMIN = "admin"
    AUTHOR = "author"
    SME = "sme"
    BILINGUAL_REVIEWER = "bilingual_reviewer"
    HAZARD_REVIEWER = "hazard_reviewer"
    ANALYST = "analyst"
    CLIENT_ADMIN = "client_admin"
    LEARNING_LEAD = "learning_lead"
    WORKER = "worker"


class Capability(enum.StrEnum):
    SOURCE_UPLOAD = "source.upload"
    DRAFT_EDIT = "draft.edit"
    VERSION_REVIEW = "version.review"
    LANGUAGE_DRAFT = "language.draft"
    LANGUAGE_APPROVE = "language.approve"
    HAZARD_CHECK = "hazard.check"
    MEDIA_PRODUCE = "media.produce"
    MEDIA_APPROVE = "media.approve"
    ANALYTICS_VIEW = "analytics.view"
    AUDIT_VIEW = "audit.view"
    PACKAGE_EXPORT = "package.export"
    KNOWLEDGE_QUERY = "knowledge.query"
    PRACTICE = "practice.attempt"
    SCENARIO_MANAGE = "scenario.manage"
    KNOWLEDGE_READ = "knowledge.read"  # management views: sources, drafts, all versions
    PROGRAMME_MANAGE = "programme.manage"
    PACKAGE_DOWNLOAD = "package.download"
    HOST_MANAGE = "host.manage"
    ORG_MANAGE = "org.manage"
    PORTFOLIO_VIEW = "portfolio.view"
    USER_MANAGE = "user.manage"
    LMS_MANAGE = "lms.manage"  # build and assign courses, host packages
    LMS_REPORT = "lms.report"  # completion, scores and certificates across learners


_ALL_USERS = {Capability.KNOWLEDGE_QUERY, Capability.PRACTICE}

ROLE_CAPABILITIES: dict[PlatformRole, set[Capability]] = {
    PlatformRole.ADMIN: {
        Capability.KNOWLEDGE_READ,
        Capability.AUDIT_VIEW,
        Capability.ANALYTICS_VIEW,
        Capability.PACKAGE_EXPORT,
        Capability.PACKAGE_DOWNLOAD,
        Capability.SCENARIO_MANAGE,
        Capability.PROGRAMME_MANAGE,
        Capability.HOST_MANAGE,
        Capability.ORG_MANAGE,
        Capability.PORTFOLIO_VIEW,
        Capability.USER_MANAGE,
        Capability.LMS_MANAGE,
        Capability.LMS_REPORT,
    },
    PlatformRole.AUTHOR: {
        Capability.KNOWLEDGE_READ,
        Capability.SOURCE_UPLOAD,
        Capability.DRAFT_EDIT,
        Capability.LANGUAGE_DRAFT,
        Capability.MEDIA_PRODUCE,
        Capability.SCENARIO_MANAGE,
        Capability.PROGRAMME_MANAGE,
        Capability.LMS_MANAGE,
    },
    PlatformRole.SME: {
        Capability.KNOWLEDGE_READ,
        Capability.DRAFT_EDIT,
        Capability.VERSION_REVIEW,
        Capability.MEDIA_PRODUCE,
        Capability.MEDIA_APPROVE,
        Capability.ANALYTICS_VIEW,
        Capability.AUDIT_VIEW,
        Capability.PACKAGE_EXPORT,
        Capability.PACKAGE_DOWNLOAD,
        Capability.LMS_REPORT,
    },
    PlatformRole.BILINGUAL_REVIEWER: {
        Capability.KNOWLEDGE_READ,
        Capability.LANGUAGE_DRAFT,
        Capability.LANGUAGE_APPROVE,
    },
    PlatformRole.HAZARD_REVIEWER: {Capability.KNOWLEDGE_READ, Capability.HAZARD_CHECK},
    PlatformRole.ANALYST: {
        Capability.KNOWLEDGE_READ,
        Capability.ANALYTICS_VIEW,
        Capability.AUDIT_VIEW,
        Capability.PORTFOLIO_VIEW,
        Capability.LMS_REPORT,
    },
    # Client-side roles never change governed content: they see their own organisation's library,
    # analytics, audit trail and packages. A client admin also manages their own people.
    PlatformRole.CLIENT_ADMIN: {
        Capability.KNOWLEDGE_READ,
        Capability.ANALYTICS_VIEW,
        Capability.AUDIT_VIEW,
        Capability.PACKAGE_DOWNLOAD,
        Capability.USER_MANAGE,  # own organisation's people only; never governed content
        Capability.LMS_MANAGE,
        Capability.LMS_REPORT,
    },
    PlatformRole.LEARNING_LEAD: {
        Capability.KNOWLEDGE_READ,
        Capability.ANALYTICS_VIEW,
        Capability.LMS_MANAGE,
        Capability.LMS_REPORT,
    },
    PlatformRole.WORKER: set(),
}


def capabilities_for(roles: list[str]) -> set[Capability]:
    caps: set[Capability] = set(_ALL_USERS)
    for role in roles:
        try:
            caps |= ROLE_CAPABILITIES[PlatformRole(role)]
        except ValueError:
            continue
    return caps


def hash_password(password: str) -> str:
    return bcrypt.hashpw(
        password.encode("utf-8"), bcrypt.gensalt(rounds=get_settings().bcrypt_rounds)
    ).decode("ascii")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("ascii"))
    except ValueError:
        return False


@dataclass(frozen=True)
class Principal:
    """The verified identity carried by a signed claim (C1 ``user/role claim``)."""

    user_id: str
    tenant_id: str  # the organisation this request works on
    display_name: str
    roles: tuple[str, ...]
    work_role: str | None
    home_org: str = ""  # the organisation the user belongs to

    @property
    def is_swift_staff(self) -> bool:
        return (self.home_org or self.tenant_id) == get_settings().swift_org

    @property
    def capabilities(self) -> set[Capability]:
        return capabilities_for(list(self.roles))

    def can(self, capability: Capability) -> bool:
        return capability in self.capabilities


class AuthError(DomainError):
    status_code = 401
    code = "unauthenticated"


def issue_token(principal: Principal) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "iss": ISSUER,
        "sub": principal.user_id,
        "tenant": principal.home_org or principal.tenant_id,
        "name": principal.display_name,
        "roles": list(principal.roles),
        "work_role": principal.work_role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_ttl_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> Principal:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            issuer=ISSUER,
            options={"require": ["exp", "iat", "sub", "iss"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("Token expired") from exc
    except jwt.PyJWTError as exc:
        raise AuthError("Invalid token") from exc
    return Principal(
        user_id=str(payload["sub"]),
        tenant_id=str(payload["tenant"]),
        display_name=str(payload.get("name", "")),
        roles=tuple(payload.get("roles", [])),
        work_role=payload.get("work_role"),
        home_org=str(payload["tenant"]),
    )
