"""LTI 1.3 with Swift as the tool: launch, choosing a course, people, and results going back.

The addresses that a client registers in its learning system name the organisation, so nothing is
looked up before the tenant is known. Like single sign-on, a launch works once and only in the
browser that began it.
"""

from __future__ import annotations

import json
import secrets
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from jwt.algorithms import RSAAlgorithm

from app.adapters import outbound
from app.adapters.outbound import OutboundError
from app.core import audit
from app.core.config import get_settings
from app.core.db import TenantSession, session_scope
from app.core.errors import Conflict, Invalid, NotFound, Unauthenticated
from app.core.principal import Principal
from app.core.security import constant_equal, seal, sha256_hex, unseal, utcnow
from app.jobs.queue import enqueue
from app.models import (
    Enrolment,
    LtiGrade,
    LtiPlatform,
    LtiRoster,
    SignInAttempt,
    User,
    UserStatus,
)
from app.repositories import external as people
from app.repositories import identity, learn, rows
from app.repositories import integrations as repo
from app.schemas import integrations as i
from app.services import auth, oidc, sso
from app.services.learn import enrolment, outcomes

LTI = "https://purl.imsglobal.org/spec/lti/claim/"
DEEP = "https://purl.imsglobal.org/spec/lti-dl/claim/"
GRADES = "https://purl.imsglobal.org/spec/lti-ags/claim/endpoint"
SCORE = "https://purl.imsglobal.org/spec/lti-ags/scope/score"
PEOPLE = "https://purl.imsglobal.org/spec/lti-nrps/claim/namesroleservice"
MEMBERS = "https://purl.imsglobal.org/spec/lti-nrps/scope/contextmembership.readonly"
MEMBERS_TYPE = "application/vnd.ims.lti-nrps.v2.membershipcontainer+json"
STAFF = ("#Instructor", "#Administrator", "#ContentDeveloper", "#Mentor")
#: Nobody who holds more than this here is signed in by a learning system.
CEILING = {"worker", "instructor", "learning_lead"}
MAX_PEOPLE = 5000


def _address(tenant_id: str, name: str) -> str:
    return f"{get_settings().app_origin}/api/lti/{tenant_id}/{name}"


# ---------------------------------------------------------------------------- settings


def shown(db: TenantSession) -> i.LtiSetup:
    platforms = repo.platforms(db)
    names = {p.id: p.name for p in platforms}
    titles = {v.course_id: v.title for v in learn.versions(db, None, "published")}
    return i.LtiSetup(
        login_url=_address(db.tenant_id, "login"), launch_url=_address(db.tenant_id, "launch"),
        select_url=_address(db.tenant_id, "select"), keys_url=_address(db.tenant_id, "keys"),
        platforms=[i.PlatformOut.model_validate(p) for p in platforms],
        rosters=[
            i.RosterOut(
                id=r.id, platform=names[r.platform_id], title=r.title,
                course=titles.get(r.course_id, ""), synced_at=r.synced_at, found=r.found,
                added=r.added, problem=r.problem,
            )
            for r in repo.rosters(db)
        ],
    )  # fmt: skip


def check_addresses(body: i.PlatformIn) -> None:
    for url in (body.auth_url, body.token_url, body.keys_url):
        try:
            outbound.resolve(url)
        except OutboundError as exc:
            raise Invalid("An address cannot be used", code=f"address_{exc.reason}") from exc


def _new_key() -> tuple[str, dict[str, Any]]:
    """RS256 is the one algorithm that every LTI platform accepts."""
    key = generate_private_key(65537, 2048)
    public = RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    more = {"kid": secrets.token_hex(8), "alg": "RS256", "use": "sig"}
    return seal(pem.decode()), {**public, **more}


def save(
    db: TenantSession, who: Principal, platform_id: uuid.UUID | None, body: i.PlatformIn
) -> uuid.UUID:
    auth.require_recent(who)
    for other in repo.platforms(db):
        if other.id != platform_id and (other.issuer, other.client_id) == (
            body.issuer,
            body.client_id,
        ):
            raise Conflict("This system is registered already", code="platform_exists")
    if platform_id is None:
        sealed, public = _new_key()
        row = LtiPlatform(
            id=uuid.uuid4(), tenant_id=db.tenant_id, sealed_key=sealed, public_key=public
        )
        db.add(row)
    else:
        row = _platform(db, platform_id, lock=True)
        if row.row_version != body.row_version:
            raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    for name, value in body.model_dump(exclude={"row_version"}).items():
        setattr(row, name, value)
    row.deployments = sorted(set(body.deployments))
    db.flush()
    audit.record(
        db, "lti.platform_changed", entity_type="lti_platform", entity_id=str(row.id),
        actor_ref=who.actor_ref, enabled=row.enabled, staff_role=row.staff_role,
        issuer=oidc.host_of(row.issuer),
    )  # fmt: skip
    return row.id


def _platform(db: TenantSession, platform_id: uuid.UUID, *, lock: bool = False) -> LtiPlatform:
    row = rows.one(db, LtiPlatform, platform_id, lock=lock)
    if row is None:
        raise NotFound("Learning system not found")
    return row


def keys(tenant_id: str) -> dict[str, Any]:
    with session_scope(tenant_id) as db:
        return {"keys": [p.public_key for p in repo.platforms(db)]}


# ---------------------------------------------------------------------------- launch


def login(
    tenant_id: str, *, issuer: str, client_id: str | None, login_hint: str, message_hint: str
) -> tuple[str, str]:
    """The learning system announces a launch. Returns where to go, and the cookie."""
    with session_scope(tenant_id) as db:
        found = repo.platform_by(db, issuer, client_id)
        org = identity.organisation(db)
        if len(found) != 1 or org is None or not org.active:
            raise NotFound("This learning system is not registered", code="platform_unknown")
        platform = found[0]
        row, state, cookie = sso.begin(
            db, "lti", get_settings().app_origin, detail={"platform": str(platform.id)}
        )
        query = {
            "scope": "openid",
            "response_type": "id_token",
            "response_mode": "form_post",
            "prompt": "none",
            "client_id": platform.client_id,
            "redirect_uri": _address(tenant_id, "launch"),
            "login_hint": login_hint,
            "state": str(state),
            "nonce": row.nonce,
        }
        if message_hint:
            query["lti_message_hint"] = message_hint
        page = platform.auth_url
    return f"{page}{'&' if '?' in page else '?'}{urlencode(query)}", str(cookie)


def _refused(reason: str) -> Unauthenticated:
    return Unauthenticated("This launch was not accepted", code=reason)


def _object(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def launch(tenant_id: str, *, token: str, state: str, cookie: str) -> bool:
    """Check the statement. Nothing is opened until the browser asks for it with its cookie.

    True if a teacher wants to choose a course, false if somebody wants to open one."""
    row = sso.take_back("lti", state, cookie)
    if row.tenant_id != tenant_id:
        raise sso.lost()
    with session_scope(tenant_id) as db:
        platform = _platform(db, uuid.UUID((row.detail or {})["platform"]))
        if not platform.enabled:
            raise _refused("platform_unknown")
    if not token:
        raise _refused("provider_refused")
    try:
        claims = oidc.read(
            token, keys_url=platform.keys_url, issuer=platform.issuer,
            client_id=platform.client_id, nonce=row.nonce,
        )  # fmt: skip
    except OutboundError as exc:
        raise _refused("provider_unavailable") from exc
    if claims.get(f"{LTI}version") != "1.3.0":
        raise _refused("wrong_version")
    if claims.get(f"{LTI}deployment_id") not in platform.deployments:
        raise _refused("wrong_deployment")
    roles = claims.get(f"{LTI}roles")
    staff = isinstance(roles, list) and any(str(r).endswith(STAFF) for r in roles)
    kind = claims.get(f"{LTI}message_type")
    with session_scope(tenant_id) as db:
        kept = rows.one(db, SignInAttempt, row.id, lock=True)
        assert kept is not None
        if kind == "LtiDeepLinkingRequest":
            kept.detail = {**(row.detail or {}), **_choosing(claims, staff)}
        elif kind == "LtiResourceLinkRequest":
            course, user = _open(db, platform, claims, staff)
            kept.user_id = user.id
            kept.detail = {**(row.detail or {}), "course": str(course)}
        else:
            raise _refused("wrong_message")
        kept.verified_at = utcnow()
        return kept.user_id is None


def _choosing(claims: dict[str, Any], staff: bool) -> dict[str, Any]:
    if not staff:
        raise _refused("staff_only")
    asked = _object(claims.get(f"{DEEP}deep_linking_settings"))
    url = asked.get("deep_link_return_url")
    if not isinstance(url, str) or "ltiResourceLink" not in (asked.get("accept_types") or []):
        raise _refused("wrong_message")
    try:
        outbound.check_url(url)
    except OutboundError as exc:
        raise _refused("wrong_message") from exc
    return {
        "return": url,
        "data": asked.get("data"),
        "deployment": claims[f"{LTI}deployment_id"],
    }


def _open(
    db: TenantSession, platform: LtiPlatform, claims: dict[str, Any], staff: bool
) -> tuple[uuid.UUID, User]:
    try:
        course_id = uuid.UUID(str(_object(claims.get(f"{LTI}custom")).get("course")))
    except ValueError as exc:
        raise _refused("no_course") from exc
    try:
        enrolment.open_course(db, course_id)
    except (NotFound, Conflict) as exc:
        raise _refused("no_course") from exc
    subject = str(claims["sub"])
    user = _person(db, platform, subject, str(claims.get("name") or ""), staff)
    if user.status != UserStatus.ACTIVE:
        raise _refused("account_closed")
    if set(user.roles) - CEILING:
        raise _refused("role_above_lti")
    enrolment.enrol(db, user.id, course_id, source="lti")
    row = learn.enrolment(db, user.id, course_id)
    if row is None or row.removed_at:
        raise _refused("removed_from_course")
    if not staff:
        _expect_grade(db, platform, claims, row, subject)
    _expect_people(db, platform, claims, course_id)
    return course_id, user


def _person(db: TenantSession, platform: LtiPlatform, subject: str, name: str, staff: bool) -> User:
    """Known by issuer and subject. The email address that the system sends is not used."""
    issuer = f"{platform.issuer} {platform.client_id}"[:500]
    if known := people.identity(db, "lti", issuer, subject):
        user = identity.user(db, known.user_id)
        assert user is not None
        return user
    short = sha256_hex(f"{issuer} {subject}")[:12]
    role = platform.staff_role if staff and platform.staff_role else "worker"
    user = sso.new_person(db, login=f"lti-{short}", name=name or short, origin="lti", role=role)
    sso.join(db, user, "lti", issuer, subject)
    return user


def _expect_grade(
    db: TenantSession, platform: LtiPlatform, claims: dict[str, Any], row: Enrolment, subject: str
) -> None:
    service = _object(claims.get(GRADES))
    line = service.get("lineitem")
    if not isinstance(line, str) or SCORE not in (service.get("scope") or []):
        return
    repo.note_grade(
        db,
        {
            "enrolment_id": row.id, "platform_id": platform.id, "line_item": line[:1000],
            "subject": subject, "created_at": utcnow(),
        },
    )  # fmt: skip
    if row.completed_at:
        outcomes.queue_grades(db, row.id)


def _expect_people(
    db: TenantSession, platform: LtiPlatform, claims: dict[str, Any], course_id: uuid.UUID
) -> None:
    url = _object(claims.get(PEOPLE)).get("context_memberships_url")
    context = _object(claims.get(f"{LTI}context"))
    if isinstance(url, str) and context.get("id"):
        title = str(context.get("title") or context.get("label") or context["id"])
        repo.note_roster(
            db,
            {
                "platform_id": platform.id, "course_id": course_id,
                "context_id": str(context["id"])[:255], "title": title[:200],
                "members_url": url[:1000],
            },
        )  # fmt: skip


def _held(db: TenantSession, cookie: sso.Trip) -> SignInAttempt:
    row = rows.one(db, SignInAttempt, cookie.attempt_id, lock=True)
    if (
        row is None
        or row.kind != "lti"
        or row.verified_at is None
        or row.used_at
        or row.expires_at <= utcnow()
        or not constant_equal(row.browser_hash, sha256_hex(cookie.secret))
    ):
        raise sso.lost()
    return row


def _trip(cookie: str, tenant_id: str | None = None) -> sso.Trip:
    held = sso.Trip.read(cookie)
    if held is None or tenant_id not in (None, held.tenant_id):
        raise sso.lost()
    return held


def finish(cookie: str, *, user_agent: str) -> tuple[uuid.UUID, auth.Issued | auth.NextStep]:
    held = _trip(cookie)
    with session_scope(held.tenant_id) as db:
        row = _held(db, held)
        if row.user_id is None:
            raise sso.lost()
        row.used_at = utcnow()
        # The learning system does not say when the person signed in there, so this sign-in does
        # not count as a recent one.
        entered = auth.enter(
            db, row.user_id, proved_at=utcnow() - timedelta(days=1), user_agent=user_agent
        )
        return uuid.UUID((row.detail or {})["course"]), entered


@dataclass(frozen=True)
class Course:
    id: uuid.UUID
    title: str
    language: str


def _choice(db: TenantSession, held: sso.Trip) -> tuple[SignInAttempt, LtiPlatform]:
    row = _held(db, held)
    if "return" not in (row.detail or {}):
        raise sso.lost()
    return row, _platform(db, uuid.UUID((row.detail or {})["platform"]))


def choices(tenant_id: str, cookie: str) -> tuple[str, list[Course]]:
    """The site that may show the page in a frame, and what the teacher can choose."""
    held = _trip(cookie, tenant_id)
    with session_scope(held.tenant_id) as db:
        _, platform = _choice(db, held)
        listed = learn.versions(db, None, "published")
        return platform.auth_url, [Course(v.course_id, v.title, v.language) for v in listed]


def _signed(platform: LtiPlatform, claims: dict[str, Any]) -> str:
    now = int(time.time())
    return jwt.encode(
        {"iat": now, "exp": now + 300, "iss": platform.client_id, **claims},
        unseal(platform.sealed_key), "RS256", headers={"kid": platform.public_key["kid"]},
    )  # fmt: skip


def choose(tenant_id: str, cookie: str, course_id: uuid.UUID) -> tuple[str, str]:
    """Where the browser posts the answer, and the signed answer."""
    held = _trip(cookie, tenant_id)
    with session_scope(held.tenant_id) as db:
        row, platform = _choice(db, held)
        detail = row.detail or {}
        enrolment.open_course(db, course_id)
        version = learn.versions(db, [course_id], "published")[0]
        row.used_at = utcnow()
        item = {
            "type": "ltiResourceLink",
            "title": version.title,
            "url": _address(db.tenant_id, "launch"),
            "custom": {"course": str(course_id)},
            "lineItem": {"scoreMaximum": 100, "label": version.title},
            # Browsers may block our cookies inside another site's frame.
            "window": {"targetName": "_blank"},
        }
        claims = {
            "aud": platform.issuer,
            "nonce": secrets.token_urlsafe(24),
            f"{LTI}deployment_id": detail["deployment"],
            f"{LTI}message_type": "LtiDeepLinkingResponse",
            f"{LTI}version": "1.3.0",
            f"{DEEP}content_items": [item],
        }
        if detail.get("data") is not None:
            claims[f"{DEEP}data"] = detail["data"]
        return detail["return"], _signed(platform, claims)


# ---------------------------------------------------------------------------- services


def _token(platform: LtiPlatform, scope: str) -> str:
    proof = _signed(
        platform, {"sub": platform.client_id, "aud": platform.token_url, "jti": str(uuid.uuid4())}
    )
    kind = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
    answer = outbound.fetch(
        "POST",
        platform.token_url,
        headers={"Accept": "application/json"},
        form={
            "grant_type": "client_credentials",
            "client_assertion_type": kind,
            "client_assertion": proof,
            "scope": scope,
        },
    )
    said = answer.json() if answer.ok else {}
    if not isinstance(said, dict) or not isinstance(said.get("access_token"), str):
        raise OutboundError("no_token")
    return str(said["access_token"])


@dataclass(frozen=True)
class GradeJob:
    platform: LtiPlatform
    line_item: str
    subject: str
    score: float
    at: str


def grade_job(db: TenantSession, grade_id: uuid.UUID) -> GradeJob | None:
    grade = rows.one(db, LtiGrade, grade_id)
    row = rows.one(db, Enrolment, grade.enrolment_id) if grade else None
    if grade is None or row is None or grade.sent_at or row.completed_at is None:
        return None
    # A course without a quiz has no score: whoever finished it has all of it.
    best = repo.score(db, row.id)
    score = 100.0 if best is None else round(best * 100, 2)
    platform = _platform(db, grade.platform_id)
    return GradeJob(platform, grade.line_item, grade.subject, score, row.completed_at.isoformat())


def send_grade(work: GradeJob) -> str | None:
    """None if it arrived, else a word for what went wrong."""
    parts = urlsplit(work.line_item)
    url = urlunsplit(parts._replace(path=f"{parts.path.rstrip('/')}/scores"))
    body = {
        "userId": work.subject,
        "scoreGiven": work.score,
        "scoreMaximum": 100,
        "activityProgress": "Completed",
        "gradingProgress": "FullyGraded",
        "timestamp": work.at,
    }
    try:
        answer = outbound.fetch(
            "POST",
            url,
            headers={
                "Authorization": f"Bearer {_token(work.platform, SCORE)}",
                "Content-Type": "application/vnd.ims.lis.v1.score+json",
            },
            content=json.dumps(body).encode(),
        )
    except OutboundError as exc:
        return exc.reason
    return None if answer.ok else "refused"


def grade_done(db: TenantSession, grade_id: uuid.UUID, problem: str | None) -> None:
    grade = rows.one(db, LtiGrade, grade_id, lock=True)
    if grade:
        grade.problem = problem
        grade.sent_at = None if problem else utcnow()


# ---------------------------------------------------------------------------- people


def ask_people(db: TenantSession, roster_id: uuid.UUID) -> None:
    if rows.one(db, LtiRoster, roster_id) is None:
        raise NotFound("Class not found")
    enqueue(db, "lti.people", roster_id=str(roster_id))


def people_job(db: TenantSession, roster_id: uuid.UUID) -> tuple[LtiPlatform, str] | None:
    roster = rows.one(db, LtiRoster, roster_id)
    return (_platform(db, roster.platform_id), roster.members_url) if roster else None


@dataclass(frozen=True)
class Member:
    subject: str
    name: str


def fetch_people(platform: LtiPlatform, url: str) -> list[Member]:
    """Active learners. Pages follow each other through the Link header."""
    token = _token(platform, MEMBERS)
    found: list[Member] = []
    for page in _pages(url, token):
        listed = page.get("members")
        for m in listed if isinstance(listed, list) else []:
            m = _object(m)
            roles = [str(r) for r in m.get("roles") or []]
            active = str(m.get("status") or "Active") == "Active"
            learner = any(r.endswith(("#Learner", "Learner")) for r in roles)
            if active and learner and m.get("user_id"):
                found.append(Member(str(m["user_id"])[:255], str(m.get("name") or "")))
        if len(found) > MAX_PEOPLE:
            raise OutboundError("too_many")
    return found


def _pages(url: str, token: str) -> Iterator[dict[str, Any]]:
    home = oidc.host_of(url)
    headers = {"Authorization": f"Bearer {token}", "Accept": MEMBERS_TYPE}
    for _ in range(100):
        answer = outbound.fetch("GET", url, headers=headers)
        if not answer.ok:
            raise OutboundError("refused")
        yield _object(answer.json())
        after = _next_page(answer.headers.get("link", ""))
        if after is None:
            return
        url = urljoin(url, after)
        if oidc.host_of(url) != home:  # the token goes to nobody else
            raise OutboundError("other_host")
    raise OutboundError("too_many")


def _next_page(link: str) -> str | None:
    for part in link.split(","):
        address, _, rest = part.strip().partition(">")
        if 'rel="next"' in rest.replace("'", '"').lower() or "rel=next" in rest.lower():
            return address.lstrip("<")
    return None


def people_done(
    db: TenantSession, roster_id: uuid.UUID, found: list[Member], problem: str | None
) -> None:
    roster = rows.one(db, LtiRoster, roster_id, lock=True)
    if roster is None:
        return
    roster.problem, roster.synced_at = problem, utcnow()
    if problem:
        return
    platform = _platform(db, roster.platform_id)
    added = 0
    for m in found:
        user = _person(db, platform, m.subject, m.name, staff=False)
        if user.status == UserStatus.ACTIVE:
            added += enrolment.enrol(db, user.id, roster.course_id, source="lti")
    roster.found, roster.added = len(found), added
    audit.record(
        db, "lti.people_read", entity_type="lti_platform", entity_id=str(platform.id),
        actor_ref=None, course_id=str(roster.course_id), found=len(found), added=added,
    )  # fmt: skip
