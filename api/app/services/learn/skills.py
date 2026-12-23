"""Skills: what courses prove, what work needs, and who has which."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, NotFound
from app.core.principal import Principal
from app.models import Certificate, Skill, User
from app.repositories import awards as store
from app.repositories import identity, rows
from app.schemas import awards as a
from app.services.learn import certificates, courses

MAX_PEOPLE = 500


@dataclass(frozen=True)
class Held:
    level: int = 0
    lapses_on: date | None = None
    lapsed: bool = False


def _better(one: Held, two: Held) -> Held:
    """The higher level wins, then the one that lasts longer."""
    lapsed = (one.lapsed or two.lapsed) and not (one.level or two.level)
    last = date.max
    best = max(one, two, key=lambda h: (h.level, h.lapses_on or last))
    return Held(best.level, best.lapses_on, lapsed)


def held(
    db: TenantSession, user_ids: Iterable[uuid.UUID]
) -> dict[tuple[uuid.UUID, uuid.UUID], Held]:
    """Worked out from finished courses each time, so it is never out of date.

    A course that gives a certificate proves its skills for as long as a certificate is valid.
    """
    ids = list(user_ids)
    org = identity.organisation(db)
    assert org is not None
    today = certificates.local_day(org)
    papers: dict[tuple[uuid.UUID, uuid.UUID], list[Certificate]] = {}
    for c in store.held(db, ids):
        papers.setdefault((c.user_id, c.course_id), []).append(c)
    proves: dict[uuid.UUID, list[tuple[uuid.UUID, int]]] = {}
    for link in store.course_skills(db):
        proves.setdefault(link.course_id, []).append((link.skill_id, link.level))
    out: dict[tuple[uuid.UUID, uuid.UUID], Held] = {}
    for user_id, course_id in store.finished(db, ids):
        own = papers.get((user_id, course_id), [])
        valid = [c for c in own if certificates.state(c, today) == "valid"]
        ends = None if any(c.expires_on is None for c in valid) else max(
            (c.expires_on for c in valid if c.expires_on), default=None
        )  # fmt: skip
        for skill_id, level in proves.get(course_id, []):
            new = Held(lapsed=True) if own and not valid else Held(level, ends)
            key = (user_id, skill_id)
            out[key] = _better(out[key], new) if key in out else new
    return out


def _skills(db: TenantSession) -> list[a.SkillOut]:
    needs: dict[uuid.UUID, list[a.RoleNeed]] = {}
    for n in store.role_skills(db):
        needs.setdefault(n.skill_id, []).append(a.RoleNeed(work_role=n.work_role, level=n.level))
    return sorted(
        (
            a.SkillOut(
                id=x.id, name=x.name, description=x.description, needs=needs.get(x.id, []),
                row_version=x.row_version,
            )
            for x in rows.every(db, Skill)
        ),
        key=lambda x: x.name.casefold(),
    )  # fmt: skip


def listing(db: TenantSession) -> list[a.SkillOut]:
    return _skills(db)


def save(
    db: TenantSession, who: Principal, skill_id: uuid.UUID | None, body: a.SkillIn
) -> uuid.UUID:
    taken = store.skill_by_name(db, body.name)
    if taken and taken.id != skill_id:
        raise Conflict("Another skill already has this name", code="name_taken")
    if skill_id is None:
        row = Skill(
            id=uuid.uuid4(), tenant_id=db.tenant_id, name=body.name, description=body.description
        )
        db.add(row)
    else:
        found = rows.one(db, Skill, skill_id, lock=True)
        if found is None:
            raise NotFound("Skill not found")
        row = found
        if row.row_version != body.row_version:
            raise Conflict("Someone else changed this. Reload and try again.", code="stale")
        # The needs are other rows, so the version moves even if only they change.
        row.name, row.description = body.name, body.description
        row.row_version = body.row_version + 1
    db.flush()
    store.replace_role_skills(db, row.id, {n.work_role: n.level for n in body.needs})
    audit.record(
        db, "skill.changed", entity_type="skill", entity_id=str(row.id), actor_ref=who.actor_ref,
        roles=len({n.work_role for n in body.needs}),
    )  # fmt: skip
    return row.id


def delete(db: TenantSession, who: Principal, skill_id: uuid.UUID) -> None:
    row = rows.one(db, Skill, skill_id, lock=True)
    if row is None:
        raise NotFound("Skill not found")
    db.delete(row)
    audit.record(
        db, "skill.deleted", entity_type="skill", entity_id=str(skill_id), actor_ref=who.actor_ref
    )
    db.flush()


# ---------------------------------------------------------------------------- one course


def outcomes(db: TenantSession, course_id: uuid.UUID) -> a.Outcomes:
    courses.get(db, course_id)
    rule = store.rule(db, course_id)
    return a.Outcomes(
        certificate=a.CertificateRuleIn(months=rule.months, renew_days=rule.renew_days)
        if rule else None,
        skills=[
            a.SkillLevel(skill_id=x.skill_id, level=x.level)
            for x in store.course_skills(db, course_id)
        ],
    )  # fmt: skip


def set_outcomes(db: TenantSession, who: Principal, course_id: uuid.UUID, body: a.Outcomes) -> None:
    courses.get(db, course_id)
    levels = {x.skill_id: x.level for x in body.skills}
    if len(rows.some(db, Skill, levels)) != len(levels):
        raise NotFound("Skill not found")
    certificates.set_rule(db, course_id, body.certificate)
    store.replace_course_skills(db, course_id, levels)
    audit.record(
        db, "course.outcomes_changed", entity_type="course", entity_id=str(course_id),
        actor_ref=who.actor_ref, certificate=body.certificate is not None,
        months=body.certificate.months if body.certificate else None, skills=len(levels),
    )  # fmt: skip


# ---------------------------------------------------------------------------- who has which


def _cells(
    skills: Sequence[a.SkillOut],
    person: User,
    has: dict[tuple[uuid.UUID, uuid.UUID], Held],
) -> list[a.SkillCell]:
    out = []
    for x in skills:
        need = next((n.level for n in x.needs if n.work_role == person.work_role), 0)
        own = has.get((person.id, x.id), Held())
        out.append(
            a.SkillCell(
                skill_id=x.id, needed=need, held=own.level, lapses_on=own.lapses_on,
                lapsed=own.lapsed,
            )
        )  # fmt: skip
    return out


def matrix(db: TenantSession, work_role: str | None) -> a.SkillMatrix:
    skills = _skills(db)
    people = list(store.workers(db, work_role, MAX_PEOPLE + 1))
    more, people = len(people) > MAX_PEOPLE, people[:MAX_PEOPLE]
    has = held(db, [p.id for p in people])
    return a.SkillMatrix(
        skills=skills,
        rows=[
            a.SkillRow(
                user_id=p.id, name=p.display_name, work_role=p.work_role,
                cells=_cells(skills, p, has),
            )
            for p in people
        ],
        more=more,
    )  # fmt: skip


def mine(db: TenantSession, who: Principal) -> list[a.MySkill]:
    """Skills the person has, had or needs for their work."""
    person = identity.user(db, who.user_id)
    assert person is not None
    skills = _skills(db)
    cells = _cells(skills, person, held(db, [person.id]))
    return [
        a.MySkill(name=x.name, description=x.description, **c.model_dump(exclude={"skill_id"}))
        for x, c in zip(skills, cells, strict=True)
        if c.needed or c.held or c.lapsed
    ]
