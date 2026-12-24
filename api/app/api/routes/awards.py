"""Certificates and skills."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Query, Request

from app.api.deps import DB, CurrentUser, HomeDB, client_ip, needs, public
from app.api.routes.learn import LEARN
from app.core.capabilities import Cap
from app.schemas import awards as a
from app.schemas.learn import Made
from app.services.learn import certificates, enrolment, skills

router = APIRouter(prefix="/api", tags=["awards"])
COURSES = needs(Cap.COURSE_MANAGE)
PEOPLE = needs(Cap.ENROLMENT_MANAGE)
SEE = needs(Cap.ENROLMENT_MANAGE, Cap.ANALYTICS_VIEW)


@router.get(
    "/verify/{code}",
    dependencies=public("Employers and inspectors check a certificate without an account"),
)
def verify(code: Annotated[str, Path(max_length=120)], request: Request) -> a.Verified:
    return certificates.verify(code, client_ip(request))


@router.get("/learn/certificates", dependencies=LEARN)
def mine(who: CurrentUser, db: HomeDB) -> list[a.CertificateOut]:
    return certificates.mine(db, who)


@router.get("/learn/skills", dependencies=LEARN)
def my_skills(who: CurrentUser, db: HomeDB) -> list[a.MySkill]:
    return skills.mine(db, who)


@router.get("/certificates", dependencies=SEE)
def listing(
    db: DB,
    search: Annotated[str, Query(max_length=100)] = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> a.CertificatePage:
    return certificates.listing(db, search, limit, offset)


@router.post("/certificates/{certificate_id}/revoke", status_code=204, dependencies=PEOPLE)
def revoke(certificate_id: uuid.UUID, body: a.Revoke, who: CurrentUser, db: DB) -> None:
    certificates.revoke(db, who, certificate_id, body.reason)


@router.post("/enrolments/{enrolment_id}/renew", status_code=204, dependencies=PEOPLE)
def renew(enrolment_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    """The person takes a finished course again. What they did before is kept."""
    enrolment.renew(db, enrolment.get(db, enrolment_id, lock=True), actor_ref=who.actor_ref)


@router.get("/courses/{course_id}/outcomes", dependencies=COURSES)
def outcomes(course_id: uuid.UUID, db: DB) -> a.Outcomes:
    return skills.outcomes(db, course_id)


@router.put("/courses/{course_id}/outcomes", status_code=204, dependencies=COURSES)
def set_outcomes(course_id: uuid.UUID, body: a.Outcomes, who: CurrentUser, db: DB) -> None:
    skills.set_outcomes(db, who, course_id, body)


@router.get("/skills", dependencies=COURSES)
def all_skills(db: DB) -> list[a.SkillOut]:
    return skills.listing(db)


@router.post("/skills", status_code=201, dependencies=COURSES)
def new_skill(body: a.SkillIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=skills.save(db, who, None, body))


@router.put("/skills/{skill_id}", dependencies=COURSES)
def change_skill(skill_id: uuid.UUID, body: a.SkillIn, who: CurrentUser, db: DB) -> Made:
    return Made(id=skills.save(db, who, skill_id, body))


@router.delete("/skills/{skill_id}", status_code=204, dependencies=COURSES)
def delete_skill(skill_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    skills.delete(db, who, skill_id)


@router.get("/skill-matrix", dependencies=SEE)
def matrix(db: DB, work_role: Annotated[str | None, Query(max_length=64)] = None) -> a.SkillMatrix:
    return skills.matrix(db, work_role)
