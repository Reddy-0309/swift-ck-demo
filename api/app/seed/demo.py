"""Synthetic demonstration data. Every organisation and person here is fictional.

The production image does not contain this package, and it also refuses to run there.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, replace

from app.core.config import SWIFT_TENANT, get_settings
from app.core.db import TenantSession, session_scope, tenant_scope
from app.core.security import hash_password, new_totp_secret, seal, utcnow
from app.models import StaffAssignment, TotpDevice, User, UserStatus
from app.repositories import identity as repo
from app.seed import (
    grievance,
    history,
    hosts,
    knowledge,
    learn,
    lifecycle,
    practice,
    privacy,
    studio,
    usage,
)
from app.services import orgs, users


@dataclass(frozen=True)
class Person:
    login: str
    name: str
    roles: tuple[str, ...]
    language: str = "en"
    reviews: tuple[str, ...] = ()
    work_role: str | None = None


ORGS: dict[str, tuple[str, str]] = {
    "logistics": ("Navdhara Logistics (demo)", "#1F4E79"),
    "retail": ("Suvarna Stores (demo)", "#6B2D5C"),
    "bank": ("Kaveri Cooperative Bank (demo)", "#14532D"),
    "manufacturing": ("Tungabhadra Engineering (demo)", "#7C2D12"),
    "healthcare": ("Arogya Sahyadri Hospitals (demo)", "#155E75"),
    "egov": ("Jana Seva e-Governance Portal (demo)", "#3730A3"),
}

SWIFT_STAFF = (
    Person("admin", "Priya Admin (demo)", ("admin",)),
    Person("sales", "Devika Sales (demo)", ("sales",)),
    Person("finance", "Suresh Finance (demo)", ("finance",)),
    Person("pm", "Arjun Project Manager (demo)", ("project_manager",)),
    Person("designer", "Asha Designer (demo)", ("instructional_designer",)),
    Person("qa", "Farhan QA (demo)", ("qa_reviewer",)),
    Person("sme", "Vikram Expert (demo)", ("sme",)),
    Person(
        "bilingual", "Kavya Bilingual (demo)", ("bilingual_reviewer",), "en", ("en", "kn", "hi")
    ),
    Person("hazard", "Ravi Hazard (demo)", ("hazard_reviewer",), "en", ("en", "kn", "hi")),
    Person("media", "Leela Media (demo)", ("media_producer",)),
    Person("analyst", "Nisha Analyst (demo)", ("analyst",)),
)

CLIENT_STAFF = (
    Person("client.admin", "Meena Client Admin (demo)", ("client_admin",)),
    Person("lead", "Joseph Learning Lead (demo)", ("learning_lead",)),
    Person("manager", "Sunita Manager (demo)", ("manager",), "hi"),
    Person("reviewer", "Harish Reviewer (demo)", ("client_reviewer",)),
    Person("trainer", "Latha Instructor (demo)", ("instructor",), "ta"),
    Person("worker.kn", "Manjunath Worker (demo)", ("worker",), "kn", (), "operator"),
    Person("worker.ta", "Selvi Worker (demo)", ("worker",), "ta", (), "operator"),
    Person("worker.hi", "Imran Worker (demo)", ("worker",), "hi", (), "supervisor"),
)


#: The job roles in each client's documents, for the demo operator and supervisor.
WORK_ROLES = {
    "logistics": ("delivery_associate", "hub_supervisor"),
    "manufacturing": ("maintenance_technician", "forklift_operator"),
    "bank": ("branch_officer", "branch_manager"),
    "retail": ("store_associate", "store_associate"),
}


@dataclass(frozen=True)
class Result:
    created: int
    guides: int
    courses: int
    projects: int
    password: str | None
    totp_secrets: dict[str, str]


def _refuse_in_production() -> None:
    if get_settings().is_production:
        raise RuntimeError("Synthetic data cannot be loaded when SCK_ENVIRONMENT=production")


def _client_staff(org_id: str) -> list[Person]:
    operator, supervisor = WORK_ROLES.get(org_id, ("operator", "supervisor"))
    names = {"operator": operator, "supervisor": supervisor}
    return [replace(p, work_role=names.get(p.work_role or "")) for p in CLIENT_STAFF]


def _person(db: TenantSession, p: Person, password_hash: str) -> User | None:
    if repo.user_by_login(db, p.login):
        return None
    user, _ = users.create(
        db,
        None,
        users.NewUser(
            login_id=p.login,
            display_name=p.name,
            roles=list(p.roles),
            language=p.language,
            review_languages=list(p.reviews),
            work_role=p.work_role,
        ),
        source="demo",
    )
    user.password_hash, user.status = password_hash, UserStatus.ACTIVE.value
    db.flush()
    return user


def run(password: str | None = None) -> Result:
    """Safe to run again: existing organisations and people are left as they are."""
    _refuse_in_production()
    password = password or f"demo-{secrets.token_urlsafe(12)}"
    hashed, created, added, secrets_shown = hash_password(password), 0, 0, {}
    courses = projects = 0
    region = get_settings().region
    with session_scope(SWIFT_TENANT) as db:
        if repo.organisation(db) is None:
            orgs.create(
                db,
                None,
                org_id=SWIFT_TENANT,
                name="Swift Solution Pvt Ltd (demo)",
                region=region,
                kind="swift",
                synthetic=True,
            )
        for p in SWIFT_STAFF:
            user = _person(db, p, hashed)
            if user is None:
                continue
            created += 1
            if "admin" in p.roles:
                secret = new_totp_secret()
                db.add(
                    TotpDevice(
                        tenant_id=SWIFT_TENANT,
                        user_id=user.id,
                        sealed_secret=seal(secret),
                        confirmed_at=utcnow(),
                    )
                )
                secrets_shown[p.login] = secret
        lifecycle.load(db)
        known = {o.id for o in repo.org_directory(db, list(ORGS))}
        for org_id, (name, colour) in ORGS.items():
            if org_id not in known:
                orgs.create(
                    db,
                    None,
                    org_id=org_id,
                    name=name,
                    region=region,
                    synthetic=True,
                    brand_colour=colour,
                )
            with tenant_scope(db, org_id):
                created += sum(_person(db, p, hashed) is not None for p in _client_staff(org_id))
            for p in SWIFT_STAFF:
                staff = repo.user_by_login(db, p.login)
                if staff and repo.assignment(db, staff.id, org_id) is None:
                    db.add(
                        StaffAssignment(
                            tenant_id=SWIFT_TENANT,
                            user_id=staff.id,
                            client_id=org_id,
                            created_at=utcnow(),
                        )
                    )
            db.flush()
            with tenant_scope(db, org_id):
                added += knowledge.load(db)
                hosts.load(db, knowledge.person(db, "admin"))
                courses += learn.load(db)
                lifecycle.agree(db)
                lifecycle.order(db)
                lifecycle.invoice(db)
                lifecycle.support(db)
                projects += studio.load(db)
                practice.load(db)
                history.load(db)
                privacy.load(db)
                grievance.load(db)
                usage.load(db)
    return Result(created, added, courses, projects, password if created else None, secrets_shown)


def finish(wait_seconds: float) -> bool:
    """The worker prepares the demo package and video. Publish their courses after that."""
    _refuse_in_production()
    until = time.monotonic() + wait_seconds
    while True:
        with session_scope("logistics") as db:
            if learn.finish(db):
                return True
        if time.monotonic() >= until:
            return False
        time.sleep(1)
