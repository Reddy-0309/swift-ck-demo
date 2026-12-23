"""Queries for certificates and skills. Each filters by tenant as well as RLS."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import date

from sqlalchemy import and_, delete, func, or_, select

from app.core.db import TenantSession
from app.models import (
    Certificate,
    CertificateRule,
    CourseSkill,
    Enrolment,
    RoleSkill,
    Skill,
    User,
)


def rules(db: TenantSession) -> dict[uuid.UUID, CertificateRule]:
    rows = db.scalars(select(CertificateRule).where(CertificateRule.tenant_id == db.tenant_id))
    return {r.course_id: r for r in rows}


def rule(db: TenantSession, course_id: uuid.UUID) -> CertificateRule | None:
    return db.scalars(
        select(CertificateRule).where(
            CertificateRule.tenant_id == db.tenant_id, CertificateRule.course_id == course_id
        )
    ).one_or_none()


def by_code(db: TenantSession, code: str) -> Certificate | None:
    return db.scalars(
        select(Certificate).where(Certificate.tenant_id == db.tenant_id, Certificate.code == code)
    ).one_or_none()


def of_enrolment(db: TenantSession, enrolment_id: uuid.UUID) -> Certificate | None:
    return db.scalars(
        select(Certificate).where(
            Certificate.tenant_id == db.tenant_id, Certificate.enrolment_id == enrolment_id
        )
    ).one_or_none()


def held(db: TenantSession, user_ids: Iterable[uuid.UUID] | None = None) -> Sequence[Certificate]:
    q = select(Certificate).where(Certificate.tenant_id == db.tenant_id)
    if user_ids is not None:
        q = q.where(Certificate.user_id.in_(list(user_ids)))
    return db.scalars(q.order_by(Certificate.number.desc())).all()


def search(
    db: TenantSession, words: str, limit: int, offset: int
) -> tuple[Sequence[tuple[Certificate, str]], int]:
    where = [Certificate.tenant_id == db.tenant_id]
    if words:
        like = "%" + words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append(
            or_(
                Certificate.holder.ilike(like),
                Certificate.title.ilike(like),
                User.login_id.ilike(like),
                *(
                    [Certificate.number == int(words)]
                    if words.isdecimal() and len(words) < 10
                    else []
                ),
            )
        )
    joined = and_(User.tenant_id == Certificate.tenant_id, User.id == Certificate.user_id)
    total = db.scalar(
        select(func.count()).select_from(Certificate).join(User, joined).where(*where)
    )
    rows = db.execute(
        select(Certificate, User.login_id)
        .join(User, joined)
        .where(*where)
        .order_by(Certificate.number.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [(c, login) for c, login in rows], total or 0


def ending(db: TenantSession, today: date) -> Sequence[tuple[Certificate, Enrolment]]:
    """Certificates whose course should open again, for people who have not started that yet."""
    rows = db.execute(
        select(Certificate, Enrolment)
        .join(
            CertificateRule,
            and_(
                CertificateRule.tenant_id == Certificate.tenant_id,
                CertificateRule.course_id == Certificate.course_id,
            ),
        )
        .join(
            Enrolment,
            and_(
                Enrolment.tenant_id == Certificate.tenant_id,
                Enrolment.id == Certificate.enrolment_id,
            ),
        )
        .join(User, and_(User.tenant_id == Certificate.tenant_id, User.id == Certificate.user_id))
        .where(
            Certificate.tenant_id == db.tenant_id,
            Certificate.revoked_at.is_(None),
            Certificate.expires_on - CertificateRule.renew_days <= today,
            Enrolment.replaced_at.is_(None),
            Enrolment.removed_at.is_(None),
            User.status == "active",
        )
        .order_by(Certificate.id)
        .limit(1000)
    ).all()
    return [(c, e) for c, e in rows]


# ---------------------------------------------------------------------------- skills


def course_skills(db: TenantSession, course_id: uuid.UUID | None = None) -> Sequence[CourseSkill]:
    q = select(CourseSkill).where(CourseSkill.tenant_id == db.tenant_id)
    if course_id:
        q = q.where(CourseSkill.course_id == course_id)
    return db.scalars(q).all()


def replace_course_skills(
    db: TenantSession, course_id: uuid.UUID, levels: dict[uuid.UUID, int]
) -> None:
    db.execute(
        delete(CourseSkill).where(
            CourseSkill.tenant_id == db.tenant_id, CourseSkill.course_id == course_id
        )
    )
    db.add_all(
        CourseSkill(tenant_id=db.tenant_id, course_id=course_id, skill_id=k, level=v)
        for k, v in levels.items()
    )
    db.flush()


def role_skills(db: TenantSession) -> Sequence[RoleSkill]:
    return db.scalars(
        select(RoleSkill).where(RoleSkill.tenant_id == db.tenant_id).order_by(RoleSkill.work_role)
    ).all()


def replace_role_skills(db: TenantSession, skill_id: uuid.UUID, levels: dict[str, int]) -> None:
    db.execute(
        delete(RoleSkill).where(RoleSkill.tenant_id == db.tenant_id, RoleSkill.skill_id == skill_id)
    )
    db.add_all(
        RoleSkill(tenant_id=db.tenant_id, skill_id=skill_id, work_role=k, level=v)
        for k, v in levels.items()
    )
    db.flush()


def skill_by_name(db: TenantSession, name: str) -> Skill | None:
    return db.scalars(
        select(Skill).where(Skill.tenant_id == db.tenant_id, func.lower(Skill.name) == name.lower())
    ).first()


def finished(db: TenantSession, user_ids: Iterable[uuid.UUID]) -> set[tuple[uuid.UUID, uuid.UUID]]:
    """Person and course, for every course finished in any round."""
    rows = db.execute(
        select(Enrolment.user_id, Enrolment.course_id)
        .where(
            Enrolment.tenant_id == db.tenant_id,
            Enrolment.user_id.in_(list(user_ids)),
            Enrolment.completed_at.is_not(None),
        )
        .distinct()
    )
    return {(u, c) for u, c in rows}


def workers(db: TenantSession, work_role: str | None, limit: int) -> Sequence[User]:
    q = select(User).where(User.tenant_id == db.tenant_id, User.status.in_(("active", "invited")))
    if work_role:
        q = q.where(User.work_role == work_role)
    return db.scalars(q.order_by(func.lower(User.display_name), User.id).limit(limit)).all()
