"""Writing courses: one editable draft, and published versions that never change."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.models import (
    Course,
    CourseStep,
    CourseVersion,
    Courseware,
    Group,
    QuestionBank,
    Video,
)
from app.repositories import learn as repo
from app.repositories import ops
from app.schemas import learn as s
from app.schemas.knowledge import fields
from app.services.knowledge import delivery
from app.services.knowledge.people import check_language
from app.services.learn import graph, questions
from app.services.studio import gate, rights

#: How each solution track starts. Staff can change both.
TRACKS: dict[str, dict[str, Any]] = {
    "general": {"visibility": "private", "ordered": False},
    "onboarding": {"visibility": "private", "ordered": True},
    "compliance": {"visibility": "private", "ordered": True},
    "sales": {"visibility": "catalogue", "ordered": False},
    "university": {"visibility": "cohort", "ordered": True},
}


@dataclass(frozen=True)
class Problem:
    code: str
    step: uuid.UUID | None = None


def get(db: TenantSession, course_id: uuid.UUID, *, lock: bool = False) -> Course:
    row = repo.one(db, Course, course_id, lock=lock)
    if row is None:
        raise NotFound("Course not found")
    return row


def get_version(db: TenantSession, version_id: uuid.UUID, *, lock: bool = False) -> CourseVersion:
    row = repo.one(db, CourseVersion, version_id, lock=lock)
    if row is None:
        raise NotFound("Course version not found")
    return row


def published(db: TenantSession, course_id: uuid.UUID) -> CourseVersion | None:
    return next(iter(repo.versions(db, [course_id], "published")), None)


def _event(
    db: TenantSession, action: str, actor: Principal, course_id: uuid.UUID, **d: Any
) -> None:
    audit.record(
        db, action, entity_type="course", entity_id=str(course_id), actor_ref=actor.actor_ref, **d
    )


def listing(db: TenantSession) -> list[s.CourseListed]:
    versions: dict[uuid.UUID, dict[str, CourseVersion]] = {}
    for v in repo.versions(db, None, "draft", "published"):
        versions.setdefault(v.course_id, {})[v.state] = v
    counts = repo.enrolment_counts(db)
    out = []
    for c in repo.every(db, Course):
        own = versions.get(c.id, {})
        live, draft = own.get("published"), own.get("draft")
        shown = live or draft
        if shown is None:
            continue
        people, finished = counts.get(c.id, (0, 0))
        out.append(
            s.CourseListed.model_validate(
                {
                    **fields(s.CourseListed, c),
                    "title": shown.title,
                    "language": shown.language,
                    "archived": c.archived_at is not None,
                    "published": live.number if live else None,
                    "has_draft": draft is not None,
                    "people": people,
                    "finished": finished,
                }
            )
        )
    return sorted(out, key=lambda c: (c.archived, c.title.casefold()))


def shown(db: TenantSession, course_id: uuid.UUID) -> s.CourseOut:
    course = get(db, course_id)
    by_state = {v.state: v for v in repo.versions(db, [course.id], "draft", "published")}
    draft, live = by_state.get("draft"), by_state.get("published")
    return s.CourseOut.model_validate(
        {
            **fields(s.CourseOut, course),
            "archived": course.archived_at is not None,
            "requires": sorted(repo.prerequisites(db).get(course.id, ())),
            "group_ids": sorted(repo.course_groups(db).get(course.id, ())),
            "draft": _version(db, draft) if draft else None,
            "published": _version(db, live) if live else None,
        }
    )


def _version(db: TenantSession, v: CourseVersion) -> dict[str, Any]:
    steps = repo.steps(db, [v.id])
    links = repo.step_guides(db, [x.id for x in steps])
    return {
        **fields(s.CourseVersionOut, v),
        "steps": [
            {
                **fields(s.StepOut, x),
                "guide_ids": links.get(x.id, []),
                "body": s.body_of(x.kind, x.body),
            }
            for x in steps
        ],
        "problems": [vars(p) for p in problems(db, v, steps, links)],
    }


def linkable(db: TenantSession) -> list[s.GuideChoice]:
    return [
        s.GuideChoice(id=i, key=key, title=title, language=language)
        for i, key, title, language in delivery.live_titles(db)
    ]


def problems(
    db: TenantSession,
    version: CourseVersion,
    steps: Sequence[CourseStep],
    links: dict[uuid.UUID, list[uuid.UUID]],
) -> list[Problem]:
    """What stops a draft from being published, or what went wrong with a live version."""
    out = [] if any(x.required for x in steps) else [Problem("no_required_step")]
    counts = repo.question_counts(db)
    live = delivery.live_guides(db, {g for ids in links.values() for g in ids})
    for x in steps:
        body = x.body
        if any(g not in live for g in links.get(x.id, [])):
            out.append(Problem("guide_not_live", x.key))
        if x.kind == "lesson" and not body.get("blocks"):
            out.append(Problem("empty_lesson", x.key))
        elif x.kind == "quiz" and version.state == "draft":
            n = counts.get(x.bank_id, 0) if x.bank_id else 0
            if n == 0:
                out.append(Problem("no_questions", x.key))
            elif n < body.get("draw", 0):
                out.append(Problem("too_few_questions", x.key))
        elif x.kind == "package":
            ware = repo.one(db, Courseware, x.courseware_id) if x.courseware_id else None
            if ware is None or ware.status != "ready":
                out.append(Problem("package_not_ready", x.key))
        elif x.kind == "video":
            video = repo.one(db, Video, x.video_id) if x.video_id else None
            if video is None or video.status != "ready":
                out.append(Problem("video_not_ready", x.key))
            elif any(q["at"] > video.seconds for q in body.get("questions", [])):
                out.append(Problem("question_after_end", x.key))
        elif x.kind == "assignment" and not (body.get("instructions") and body.get("rubric")):
            out.append(Problem("no_rubric", x.key))
    return out


# ---------------------------------------------------------------------------- frozen copies


@dataclass(frozen=True)
class Scene:
    key: str
    title: str
    lines: list[tuple[str, str]]
    courseware_id: uuid.UUID | None = None
    video_id: uuid.UUID | None = None
    #: Uploads shown in a lesson.
    images: tuple[str, ...] = ()


@dataclass(frozen=True)
class Snapshot:
    """A version as reviewers see it, and a hash of everything a learner would get."""

    sha256: str
    scenes: list[Scene]
    makers: set[str]


def snapshot(db: TenantSession, version: CourseVersion) -> Snapshot:
    steps = repo.steps(db, [version.id])
    links = repo.step_guides(db, [x.id for x in steps])
    makers, scenes, content = set(version.editor_refs), [], []
    for x in steps:
        lines = list(_lines(x))
        extra: Any = None
        if x.kind == "quiz" and x.bank_id:
            bank = questions.get_bank(db, x.bank_id)
            makers.add(bank.created_by_ref)
            asked = [
                questions.thaw(questions.freeze(q)).model_dump(mode="json")
                for q in repo.questions(db, bank.id)
            ]
            extra = asked
            lines += [line for q in asked for line in _question_lines(q)]
        elif target := (
            repo.one(db, Courseware, x.courseware_id)
            if x.courseware_id
            else repo.one(db, Video, x.video_id)
            if x.video_id
            else None
        ):
            upload = ops.upload(db, target.upload_id)
            assert upload is not None
            makers |= {target.created_by_ref, upload.created_by_ref}
            extra = [upload.sha256]
            if x.video_id:
                extra += [[c.language, c.cues] for c in repo.captions(db, [x.video_id])]
        images = tuple(b["upload_id"] for b in x.body.get("blocks", []) if b.get("upload_id"))
        scenes.append(Scene(str(x.key), x.title, lines, x.courseware_id, x.video_id, images))
        content.append(
            [
                str(x.key),
                x.kind,
                x.title,
                x.required,
                x.minutes,
                x.body,
                extra,
                sorted(map(str, links.get(x.id, []))),
            ]
        )
    head = [version.title, version.description, version.language, version.ordered]
    body = json.dumps([head, content], ensure_ascii=False, sort_keys=True)
    return Snapshot(sha256_hex(body), scenes, makers)


def _lines(x: CourseStep) -> Iterator[tuple[str, str]]:
    body = x.body
    for b in body.get("blocks", []):
        if b["text"]:
            yield b["type"], b["text"]
        for item in b["items"]:
            yield "list", item
    for name in ("instructions", "note", "url"):
        if body.get(name):
            yield "text", body[name]
    for c in body.get("rubric", []):
        yield "list", f"{c['title']} ({c['points']})"
    for q in body.get("questions", []):
        yield from _question_lines(q)


def _question_lines(q: dict[str, Any]) -> Iterator[tuple[str, str]]:
    yield "question", q["prompt"]
    for c in q["choices"]:
        yield "right" if c["right"] else "choice", c["text"]
    if q["answer"] is not None:
        yield "right", f"{q['answer']:g}"
    if q["explanation"]:
        yield "text", q["explanation"]


# ---------------------------------------------------------------------------- changes


def create(
    db: TenantSession, actor: Principal, *, code: str, title: str, language: str, track: str
) -> Course:
    check_language(language)
    if repo.course_by_code(db, code):
        raise Conflict("Another course already uses this code", code="code_taken")
    preset = TRACKS[track]
    course = Course(
        id=uuid.uuid4(), tenant_id=db.tenant_id, code=code, track=track,
        visibility=preset["visibility"], created_by_ref=actor.actor_ref,
    )  # fmt: skip
    db.add(course)
    db.flush()
    db.add(
        CourseVersion(
            id=uuid.uuid4(), tenant_id=db.tenant_id, course_id=course.id, number=1, state="draft",
            title=title, language=language, ordered=preset["ordered"],
            editor_refs=[actor.actor_ref],
        )
    )  # fmt: skip
    _event(db, "course.created", actor, course.id, code=code, track=track)
    db.flush()
    return course


def change(
    db: TenantSession,
    actor: Principal,
    course_id: uuid.UUID,
    *,
    track: str,
    visibility: str,
    requires: list[uuid.UUID],
    group_ids: list[uuid.UUID],
    row_version: int,
) -> None:
    graph.lock(db)
    course = get(db, course_id, lock=True)
    if course.row_version != row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    needed, groups = set(requires), set(group_ids)
    if any(repo.one(db, Course, c) is None for c in needed):
        raise NotFound("Course not found")
    if any(repo.one(db, Group, g) is None for g in groups):
        raise NotFound("Group not found")
    changed = [
        k for k, v in {"track": track, "visibility": visibility}.items() if getattr(course, k) != v
    ]
    if repo.prerequisites(db).get(course.id, set()) != needed:
        changed.append("requires")
        if course.id in needed:
            raise Invalid("A course cannot wait for itself", code="cycle")
        repo.replace_prerequisites(db, course.id, needed)
        graph.check(db)
    if repo.course_groups(db).get(course.id, set()) != groups:
        changed.append("groups")
        repo.replace_course_groups(db, course.id, groups)
    course.track, course.visibility, course.row_version = track, visibility, row_version + 1
    _event(db, "course.changed", actor, course.id, fields=changed)
    db.flush()


def archive(db: TenantSession, actor: Principal, course_id: uuid.UUID) -> None:
    course = get(db, course_id, lock=True)
    if course.archived_at is None:
        course.archived_at = utcnow()
        _event(db, "course.archived", actor, course.id)


def _draft(db: TenantSession, version_id: uuid.UUID) -> CourseVersion:
    version = get_version(db, version_id, lock=True)
    if version.state != "draft":
        raise Conflict("A published version cannot be changed", code="not_a_draft")
    return version


def newest(db: TenantSession, course_id: uuid.UUID) -> CourseVersion:
    return repo.versions(db, [get(db, course_id).id])[0]


def step_keys(db: TenantSession, version_id: uuid.UUID) -> list[uuid.UUID]:
    """In the order of the steps."""
    return [x.key for x in repo.steps(db, [version_id])]


def document(db: TenantSession, version: CourseVersion) -> dict[str, Any]:
    """The version as ``VersionIn`` takes it. Quiz steps carry the questions of their bank."""
    steps = repo.steps(db, [version.id])
    links = repo.step_guides(db, [x.id for x in steps])
    out = []
    for x in steps:
        step: dict[str, Any] = {
            "key": str(x.key), "title": x.title, "required": x.required, "minutes": x.minutes,
            "body": {**x.body, "kind": x.kind}, "guide_ids": [str(g) for g in links.get(x.id, [])],
            **{
                k: str(v) if (v := getattr(x, k)) else None
                for k in ("courseware_id", "video_id", "bank_id")
            },
        }  # fmt: skip
        if x.bank_id:
            step["questions"] = [
                questions.thaw(questions.freeze(q)).model_dump(mode="json")
                for q in repo.questions(db, x.bank_id)
            ]
        out.append(step)
    return {
        "title": version.title, "description": version.description, "language": version.language,
        "ordered": version.ordered, "steps": out,
    }  # fmt: skip


def draft_to_edit(db: TenantSession, actor: Principal, course_id: uuid.UUID) -> CourseVersion:
    found = newest(db, course_id)
    return found if found.state == "draft" else start_draft(db, actor, course_id)


def open_draft(db: TenantSession, course_id: uuid.UUID) -> CourseVersion:
    found = next((v for v in repo.versions(db, [course_id]) if v.state == "draft"), None)
    if found is None:
        raise NotFound("This course has no draft")
    return found


def start_draft(db: TenantSession, actor: Principal, course_id: uuid.UUID) -> CourseVersion:
    course = get(db, course_id, lock=True)
    all_ = repo.versions(db, [course.id])
    if any(v.state == "draft" for v in all_):
        raise Conflict("This course already has a draft", code="draft_exists")
    live = next(v for v in all_ if v.state == "published")
    draft = CourseVersion(
        id=uuid.uuid4(), tenant_id=db.tenant_id, course_id=course.id, number=all_[0].number + 1,
        state="draft", title=live.title, description=live.description, language=live.language,
        ordered=live.ordered, editor_refs=list(live.editor_refs),
    )  # fmt: skip
    db.add(draft)
    db.flush()
    old = repo.steps(db, [live.id])
    links = repo.step_guides(db, [x.id for x in old])
    copy = ("key", "position", "kind", "title", "required", "minutes", "body")
    targets = ("courseware_id", "video_id", "bank_id")
    rows, new_links = [], {}
    for x in old:
        row = CourseStep(
            id=uuid.uuid4(), tenant_id=db.tenant_id, version_id=draft.id, frozen=[],
            **{k: getattr(x, k) for k in (*copy, *targets)},
        )  # fmt: skip
        rows.append(row)
        new_links[row.id] = links.get(x.id, [])
    repo.replace_steps(db, draft.id, rows, new_links)
    return draft


def save(
    db: TenantSession, actor: Principal, version_id: uuid.UUID, doc: s.VersionIn
) -> CourseVersion:
    version = _draft(db, version_id)
    if version.row_version != doc.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    check_language(doc.language)
    known = repo.step_keys(db, version.course_id)
    rows, links, used = [], {}, set()
    for i, x in enumerate(doc.steps):
        key = x.key if x.key in known else uuid.uuid4()
        assert key is not None
        if key in used:
            raise Invalid("Two steps have the same key", code="duplicate_step")
        used.add(key)
        kind = x.body.kind
        _check_targets(db, x)
        row = CourseStep(
            id=uuid.uuid4(), tenant_id=db.tenant_id, version_id=version.id, key=key, position=i,
            kind=kind, title=x.title, required=x.required, minutes=x.minutes, frozen=[],
            body=x.body.model_dump(mode="json", exclude={"kind"}),
            courseware_id=x.courseware_id if kind == "package" else None,
            video_id=x.video_id if kind == "video" else None,
            bank_id=x.bank_id if kind == "quiz" else None,
        )  # fmt: skip
        rows.append(row)
        links[row.id] = list(dict.fromkeys(x.guide_ids))
    if not delivery.guides_exist(db, {g for ids in links.values() for g in ids}):
        raise NotFound("Guide not found")
    repo.replace_steps(db, version.id, rows, links)
    version.title, version.description = doc.title, doc.description
    version.language, version.ordered = doc.language, doc.ordered
    if actor.actor_ref not in version.editor_refs:
        version.editor_refs = [*version.editor_refs, actor.actor_ref]
    version.row_version = doc.row_version + 1
    db.flush()
    return version


def _check_targets(db: TenantSession, x: s.StepIn) -> None:
    missing = (
        (x.courseware_id and repo.one(db, Courseware, x.courseware_id) is None)
        or (x.video_id and repo.one(db, Video, x.video_id) is None)
        or (x.bank_id and repo.one(db, QuestionBank, x.bank_id) is None)
    )
    if missing:
        raise NotFound("Something this step uses was not found")
    if isinstance(x.body, s.LessonBody):
        for b in x.body.blocks:
            if b.type == "image" and b.upload_id:
                upload = ops.upload(db, b.upload_id)
                if upload is None or upload.kind != "image" or upload.status != "ready":
                    raise Invalid("The picture is not ready", code="picture_not_ready")


def publish(
    db: TenantSession, actor: Principal, version_id: uuid.UUID, row_version: int
) -> CourseVersion:
    version = _draft(db, version_id)
    if version.row_version != row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    course = get(db, version.course_id, lock=True)
    steps = repo.steps(db, [version.id])
    links = repo.step_guides(db, [x.id for x in steps])
    if found := problems(db, version, steps, links):
        raise Invalid(f"The course is not ready: {found[0].code}", code="course_not_ready")
    rights.check_publish(db, steps)
    gate.check_publish(db, snapshot(db, version).sha256, course_id=course.id)
    for x in steps:
        if x.kind == "quiz" and x.bank_id:
            x.frozen = [questions.freeze(q) for q in repo.questions(db, x.bank_id)]
        elif x.kind == "video":
            x.frozen = [
                {**questions.freeze(s.VideoQuestion(**q)), "at": q["at"]}
                for q in sorted(x.body.get("questions", []), key=lambda q: q["at"])
            ]
    db.flush()
    before = published(db, course.id)
    if before:
        before.state = "superseded"
        db.flush()
    version.state, version.published_at = "published", utcnow()
    version.published_by_ref = actor.actor_ref
    version.row_version = row_version + 1
    course.archived_at = None
    _event(
        db, "course.published", actor, course.id, number=version.number, steps=len(steps),
        guides=len({g for ids in links.values() for g in ids}),
    )  # fmt: skip
    db.flush()
    return version


def discard(db: TenantSession, actor: Principal, version_id: uuid.UUID) -> None:
    version = _draft(db, version_id)
    if version.number == 1:
        raise Conflict("Archive the course instead", code="only_version")
    _event(db, "course.draft_discarded", actor, version.course_id, number=version.number)
    db.delete(version)
    db.flush()
