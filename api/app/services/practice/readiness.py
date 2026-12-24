"""Whether each course and path is backed by guidance in effect. Computed each time."""

from __future__ import annotations

import uuid

from app.core.db import TenantSession
from app.models import LearningPath, ScenarioVersion
from app.repositories import knowledge, learn
from app.repositories import practice as store
from app.schemas import practice as p
from app.services.practice.citations import Shelf
from app.services.practice.scenarios import body_of


def course_status(published: bool, live: list[bool], paused: bool) -> p.Ready:
    if not published or not any(live):
        return "gap"
    return "partial" if paused or not all(live) else "ready"


def path_status(courses: list[p.Ready]) -> p.Ready:
    if not courses or all(c == "gap" for c in courses):
        return "gap"
    return "ready" if all(c == "ready" for c in courses) else "partial"


def overview(db: TenantSession) -> p.Readiness:
    shelf = Shelf(db)
    found = store.newest_courses(db)
    links = store.guides_by_version(db, [v.id for _, v in found])
    guides = _guides(db, shelf, {g for ids in links.values() for g in ids})
    about = _scenarios(db, shelf)
    courses = []
    for course, version in found:
        own = sorted(links.get(version.id, ()), key=lambda g: guides[g].title.casefold())
        practice = {x.id: x for g in own for x in about.get(g, [])}
        published = version.state == "published"
        status = course_status(
            published, [guides[g].live for g in own], any(x.paused for x in practice.values())
        )
        courses.append(
            p.CourseReady(
                id=course.id, title=version.title, status=status, published=published,
                guides=[guides[g] for g in own],
                scenarios=sorted(practice.values(), key=lambda x: x.title.casefold()),
            )
        )  # fmt: skip
    order = {"gap": 0, "partial": 1, "ready": 2}
    courses.sort(key=lambda c: (order[c.status], c.title.casefold()))
    by_id, members = {c.id: c.status for c in courses}, store.path_courses(db)
    paths = []
    for path in learn.every(db, LearningPath):
        # An archived course is not listed above, and leaves a gap in its path.
        ids = members.get(path.id, [])
        paths.append(
            p.PathReady(
                id=path.id, title=path.title, courses=ids,
                status=path_status([by_id.get(c, "gap") for c in ids]),
            )
        )  # fmt: skip
    paths.sort(key=lambda x: (order[x.status], x.title.casefold()))
    return p.Readiness(paths=paths, courses=courses)


def _guides(db: TenantSession, shelf: Shelf, ids: set[uuid.UUID]) -> dict[uuid.UUID, p.GuideReady]:
    versions = {v.guide_id: v for v in reversed(knowledge.versions(db, ids))}  # newest wins
    live = {g: shelf.live[g] for g in ids if g in shelf.live}
    languages: dict[uuid.UUID, list[str]] = {}
    for t in knowledge.translations(db, [v.id for v in live.values()], "approved"):
        languages.setdefault(t.version_id, []).append(t.language)
    out = {}
    for g in knowledge.guides(db, ids):
        v = live.get(g.id) or versions[g.id]
        spoken = [v.language, *sorted(languages.get(v.id, []))] if g.id in live else []
        out[g.id] = p.GuideReady(
            id=g.id, key=g.key, title=v.title, live=g.id in live, languages=spoken
        )
    return out


def _scenarios(db: TenantSession, shelf: Shelf) -> dict[uuid.UUID, list[p.ScenarioReady]]:
    """Published scenarios by the guides they cite."""
    out: dict[uuid.UUID, list[p.ScenarioReady]] = {}
    for v in store.versions(db, None, "published"):
        v_out = _ready(shelf, v)
        for g in {r.guide_id for r in body_of(v).rules if r.guide_id}:
            out.setdefault(g, []).append(v_out)
    return out


def _ready(shelf: Shelf, v: ScenarioVersion) -> p.ScenarioReady:
    paused = bool(shelf.changed(v, body_of(v)))
    return p.ScenarioReady(id=v.scenario_id, title=v.title, paused=paused)
