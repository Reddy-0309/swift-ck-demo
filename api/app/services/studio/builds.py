"""Builds: frozen copies that Swift and the client look at, comment on and sign off."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from app import parsing
from app.adapters.storage import private_storage
from app.core import audit
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.jobs.queue import enqueue
from app.models import (
    Build,
    Deliverable,
    Project,
    ProjectStage,
    ReviewPin,
    ReviewReply,
    SignOff,
)
from app.repositories import identity, ops, rows
from app.repositories import studio as store
from app.schemas import studio as s
from app.schemas.knowledge import fields
from app.schemas.learn import LaunchOut, PlayOut
from app.services import mail, uploads
from app.services.knowledge import guides, people
from app.services.learn import courses, courseware, videos
from app.services.studio import gate, projects


def _get(db: TenantSession, build_id: uuid.UUID, *, lock: bool = False) -> Build:
    row = rows.one(db, Build, build_id, lock=lock)
    if row is None:
        raise NotFound("Build not found")
    return row


def visible(db: TenantSession, who: Principal, build_id: uuid.UUID) -> Build:
    """A client reaches a build only after it was shared."""
    row = _get(db, build_id)
    if not who.is_swift and row.shared_at is None:
        raise NotFound("Build not found")
    return row


@dataclass
class Place:
    project: Project
    item: Deliverable
    stage: ProjectStage


def place(db: TenantSession, build: Build) -> Place:
    item = projects.deliverable(db, build.deliverable_id)
    stage = rows.one(db, ProjectStage, build.stage_id)
    assert stage is not None
    return Place(projects.get(db, item.project_id), item, stage)


# ---------------------------------------------------------------------------- making


def add(
    db: TenantSession, who: Principal, deliverable_id: uuid.UUID, body: s.BuildNew
) -> uuid.UUID:
    project = projects.open_project(db, projects.deliverable(db, deliverable_id).project_id)
    item = projects.deliverable(db, deliverable_id, lock=True)
    before = store.builds(db, [item.id])
    row = Build(
        id=uuid.uuid4(), tenant_id=db.tenant_id, deliverable_id=item.id, stage_id=item.stage_id,
        number=before[0].number + 1 if before else 1, kind=body.kind, status="ready",
        note=body.note, internal_note=body.internal_note, pages=[], scenes=[],
        created_by_ref=who.actor_ref, created_at=utcnow(),
    )  # fmt: skip
    makers = {who.actor_ref} | _fill(db, who, item, row, body)
    row.maker_refs = sorted(makers)
    db.add(row)
    db.flush()
    projects.note(db, who, project.id, "build_added", item=item.id, number=row.number)
    projects.event(
        db, "build.added", who, "build", row.id, kind=row.kind, number=row.number,
        sha256=row.sha256,
    )  # fmt: skip
    if row.status == "processing":
        enqueue(db, "build.render", build_id=str(row.id))
    return row.id


def _fill(
    db: TenantSession, who: Principal, item: Deliverable, row: Build, body: s.BuildNew
) -> set[str]:
    """What the build shows and its hash. Returns the other people who made it."""
    target = body.target_id
    if body.kind == "app":
        return _fill_app(db, item, row, body)
    if body.kind == "storyboard":
        row.scenes = [
            {
                "key": uuid.uuid4().hex,
                "title": x.title,
                "lines": [
                    [k, v]
                    for k, v in (
                        ("screen", x.screen), ("visual", x.visual), ("narration", x.narration)
                    )
                    if v
                ],
            }
            for x in body.scenes
        ]  # fmt: skip
        content = [[x["title"], x["lines"]] for x in row.scenes]
        row.sha256 = sha256_hex(json.dumps(content, ensure_ascii=False))
        return set()
    assert target is not None
    if body.kind == "pdf":
        upload = uploads.get(db, who, target)
        if upload.status != "ready" or upload.media_type != "application/pdf":
            raise Conflict("The upload is not ready", code="upload_not_ready")
        row.upload_id, row.sha256, row.status = upload.id, upload.sha256, "processing"
        return set()
    if body.kind in ("video", "live"):
        return _fill_media(db, row, target)
    if body.kind == "course":
        version = courses.get_version(db, target)
        if version.course_id != item.course_id:
            raise Conflict("Link the course to this deliverable first", code="not_linked")
        found = courses.snapshot(db, version)
        row.course_version_id, row.sha256 = version.id, found.sha256
        row.scenes = [
            {
                "key": x.key, "title": x.title, "lines": [list(line) for line in x.lines],
                "courseware_id": str(x.courseware_id) if x.courseware_id else None,
                "video_id": str(x.video_id) if x.video_id else None,
                "images": list(x.images),
            }
            for x in found.scenes
        ]  # fmt: skip
        return found.makers
    guide, blocks = guides.get_version(db, target), guides.blocks_of(db, target)
    if guide.guide_id != item.guide_id:
        raise Conflict("Link the guide to this deliverable first", code="not_linked")
    row.guide_version_id = guide.id
    row.sha256 = guide.content_hash or guides.hashes(guide, blocks)[0]
    row.scenes = [
        {"key": str(b.key), "title": "", "lines": [[b.type, b.text]]} for b in blocks
    ]  # fmt: skip
    return set(guide.editor_refs)


def _fill_app(db: TenantSession, item: Deliverable, row: Build, body: s.BuildNew) -> set[str]:
    """The address is never opened from here. The hash covers what was said about it."""
    if item.kind != "application":
        raise Conflict("Only an application has a test address", code="not_an_application")
    if any(b.version == body.version for b in store.builds(db, [item.id])):
        raise Conflict("There is a build of this version already", code="version_used")
    for ref in body.made_with:
        projects.check_crew(db, ref)
    row.address, row.version = body.address, body.version
    row.sha256 = sha256_hex(json.dumps([body.address, body.version], ensure_ascii=False))
    return set(body.made_with)


def _fill_media(db: TenantSession, row: Build, target: uuid.UUID) -> set[str]:
    found = videos.get(db, target) if row.kind == "video" else courseware.get(db, target)
    if found.status != "ready":
        raise Conflict("It is still being prepared", code="not_ready")
    if row.kind == "video":
        row.video_id = found.id
    else:
        row.courseware_id = found.id
    upload = ops.upload(db, found.upload_id)
    assert upload is not None
    row.sha256 = upload.sha256
    return {found.created_by_ref, upload.created_by_ref}


@dataclass(frozen=True)
class Job:
    tenant_id: str
    build_id: uuid.UUID
    object_key: str


def job(db: TenantSession, build_id: uuid.UUID) -> Job | None:
    row = _get(db, build_id)
    upload = ops.upload(db, row.upload_id) if row.upload_id else None
    if row.status != "processing" or upload is None or upload.object_key is None:
        return None
    return Job(db.tenant_id, row.id, upload.object_key)


def _page_key(tenant_id: str, build_id: uuid.UUID, number: int) -> str:
    return f"{tenant_id}/builds/{build_id}/{number}.jpg"


def render(work: Job) -> list[dict[str, int]]:
    """Outside any transaction. Raises ``ParseError`` for a file that can never work."""
    storage = private_storage()
    data = b"".join(storage.read(work.object_key))
    with parsing.run("pictures", data) as done:
        pages: list[dict[str, Any]] = done.reply["pages"]
        for number, page in enumerate(pages, start=1):
            key = _page_key(work.tenant_id, work.build_id, number)
            storage.put(key, done.file(page["file"]), "image/jpeg")
        return [{"width": p["width"], "height": p["height"]} for p in pages]


def finish(
    db: TenantSession, build_id: uuid.UUID, pages: list[dict[str, int]] | None, error: str
) -> None:
    row = _get(db, build_id, lock=True)
    if row.status != "processing":
        return
    if pages is None:
        row.status, row.reason = "failed", error
        audit.record(
            db, "build.failed", entity_type="build", entity_id=str(row.id), actor_ref=None,
            reason=error,
        )  # fmt: skip
        return
    row.pages, row.status = pages, "ready"


def share(db: TenantSession, who: Principal, build_id: uuid.UUID) -> None:
    found = place(db, _get(db, build_id))
    projects.open_project(db, found.project.id)
    row = _get(db, build_id, lock=True)
    if row.status != "ready":
        raise Conflict("It is still being prepared", code="not_ready")
    if row.shared_at:
        return
    row.shared_at = utcnow()
    db.flush()
    known = gate.facts(db, [found.stage], [found.item])
    round_ = known.rounds(found.item, found.stage)
    projects.note(
        db, who, found.project.id, "build_shared", item=found.item.id, number=row.number,
        round=round_, included=found.stage.rounds,
    )  # fmt: skip
    projects.event(db, "build.shared", who, "build", row.id, number=row.number, sha256=row.sha256)
    tell_reviewers(
        db, "build_shared", f"/reviews/builds/{row.id}", deliverable=found.item.title,
        number=row.number, project=found.project.title,
    )  # fmt: skip


def tell_reviewers(db: TenantSession, template: str, path: str, **values: object) -> None:
    org = identity.organisation(db)
    assert org is not None
    for user in identity.with_role(db, "client_reviewer"):
        if user.email:
            mail.queue(
                db, to=user.email, template=template, org=org, path=path,
                name=user.display_name, **values,
            )  # fmt: skip


# ---------------------------------------------------------------------------- looking


def listing(db: TenantSession, deliverable_id: uuid.UUID) -> list[s.BuildListed]:
    found = store.builds(db, [projects.deliverable(db, deliverable_id).id])
    signs = store.sign_offs(db, [b.id for b in found])
    names = people.names(db, {x.by_ref for x in signs})
    return [
        s.BuildListed.model_validate(
            {**fields(s.BuildListed, b), "sign_offs": _signs(signs, b.id, names)}
        )
        for b in found
    ]


def _signs(
    found: Iterable[SignOff], build_id: uuid.UUID, names: dict[str, str]
) -> list[s.SignOffOut]:
    return [
        s.SignOffOut.model_validate({**fields(s.SignOffOut, x), "by": names.get(x.by_ref)})
        for x in found
        if x.build_id == build_id
    ]


def signs(db: TenantSession, build: Build) -> list[s.SignOffOut]:
    found = store.sign_offs(db, [build.id])
    return _signs(found, build.id, people.names(db, {x.by_ref for x in found}))


def waiting(db: TenantSession) -> list[s.ReviewListed]:
    """For a client: the newest shared build of every deliverable, those that wait first."""
    out = []
    found = store.projects(db)
    ids = [p.id for p in found]
    stages: dict[uuid.UUID, list[ProjectStage]] = {}
    items: dict[uuid.UUID, list[Deliverable]] = {}
    for x in store.stages(db, ids):
        stages.setdefault(x.project_id, []).append(x)
    for d in store.deliverables(db, ids):
        items.setdefault(d.project_id, []).append(d)
    known = gate.facts(db, [], [d for ds in items.values() for d in ds])
    newest = {
        d.id: b
        for ds in items.values()
        for d in ds
        if (b := next((b for b in known.builds.get(d.id, []) if b.shared_at), None))
    }
    open_ = store.open_client_pins(db, list(newest))
    for p in found:
        for d in items.get(p.id, []):
            b = newest.get(d.id)
            if b is None or b.shared_at is None:
                continue
            stage = next(x for x in stages[p.id] if x.id == b.stage_id)
            sign = known.decision(b, "client")
            out.append(
                s.ReviewListed(
                    build_id=b.id, number=b.number, kind=b.kind, project=p.title,
                    deliverable=d.title, stage=stage.title, shared_at=b.shared_at,
                    decision=sign.decision if sign else None, open_comments=open_.get(d.id, 0),
                    waiting=sign is None and _may_decide(known, p, d, stage, b),
                )
            )  # fmt: skip
    return sorted(out, key=lambda r: (not r.waiting, -r.shared_at.timestamp()))


def _may_decide(
    known: gate.Facts, project: Project, item: Deliverable, stage: ProjectStage, build: Build
) -> bool:
    newest = known.newest(item)
    return (
        project.state == "active"
        and stage.gate == "client"
        and item.stage_id == stage.id
        and build.shared_at is not None
        and newest is not None
        and newest.id == build.id
    )


def _common(db: TenantSession, who: Principal, build: Build) -> dict[str, Any]:
    at = place(db, build)
    known = gate.facts(db, [at.stage], [at.item])
    newest = known.newest(at.item)
    storage = private_storage()
    language = at.project.languages[0]
    if build.course_version_id:
        language = courses.get_version(db, build.course_version_id).language
    elif build.guide_version_id:
        language = guides.get_version(db, build.guide_version_id).language
    return {
        **fields(s.ClientBuild, build),
        "project": at.project.title,
        "project_id": at.project.id,
        "deliverable": at.item.title,
        "stage": at.stage.title,
        "language": language,
        "fingerprint": build.sha256[:12],
        "superseded": newest is not None and newest.id != build.id,
        "may_sign": Cap.MILESTONE_SIGNOFF in who.caps
        and not who.is_swift
        and _may_decide(known, at.project, at.item, at.stage, build),
        "pages": [
            s.BuildPage(
                number=i, **page,
                url=storage.presign_view(_page_key(db.tenant_id, build.id, i), "image/jpeg"),
            )
            for i, page in enumerate(build.pages, start=1)
        ],
        "scenes": [_scene(x) for x in build.scenes],
        "sign_offs": [x for x in signs(db, build) if who.is_swift or x.kind == "client"],
    }  # fmt: skip


def _scene(x: dict[str, Any]) -> s.SceneOut:
    return s.SceneOut(
        key=x["key"],
        title=x["title"],
        lines=[s.Line(kind=kind, text=text) for kind, text in x["lines"]],
        opens="package" if x.get("courseware_id") else "video" if x.get("video_id") else None,
    )


def _pins(
    db: TenantSession, build: Build, *, client: bool
) -> tuple[list[ReviewPin], dict[uuid.UUID, int]]:
    """Comments on this build, and those on earlier builds that nobody closed yet."""
    numbers = {
        b.id: b.number
        for b in store.builds(db, [build.deliverable_id])
        if b.number <= build.number and (b.shared_at or not client)
    }
    found = [
        p
        for p in store.pins(db, numbers)
        if (p.build_id == build.id or p.state != "verified") and not (client and p.internal)
    ]
    return found, numbers


def for_client(db: TenantSession, who: Principal, build_id: uuid.UUID) -> s.ClientBuild:
    build = visible(db, who, build_id)
    found, numbers = _pins(db, build, client=True)
    answers = [r for r in store.replies(db, [p.id for p in found]) if not r.internal]
    names = people.names(db, {p.author_ref for p in found} | {r.author_ref for r in answers})
    pins = [_pin(who, p, numbers, names, answers, s.ReplyOut) for p in found]
    return s.ClientBuild.model_validate({**_common(db, who, build), "pins": pins})


def for_staff(db: TenantSession, who: Principal, build_id: uuid.UUID) -> s.StaffBuild:
    build = visible(db, who, build_id)
    found, numbers = _pins(db, build, client=False)
    answers = store.replies(db, [p.id for p in found])
    refs = {p.author_ref for p in found} | {p.owner_ref for p in found if p.owner_ref}
    names = people.names(db, refs | {r.author_ref for r in answers} | set(build.maker_refs))
    pins = [
        _pin(who, p, numbers, names, answers, s.StaffReplyOut)
        | {"internal": p.internal, "owner_ref": p.owner_ref, "owner": names.get(p.owner_ref or "")}
        for p in found
    ]
    return s.StaffBuild.model_validate(
        {
            **fields(s.StaffBuild, build),
            **_common(db, who, build),
            "pins": pins,
            "made_by": [names[r] for r in build.maker_refs if r in names],
            "crew": projects.crew(db),
        }
    )


def _pin(
    who: Principal, p: ReviewPin, numbers: dict[uuid.UUID, int], names: dict[str, str],
    answers: Sequence[ReviewReply], reply: type[s.ReplyOut],
) -> dict[str, Any]:  # fmt: skip
    return {
        **fields(s.PinOut, p),
        "build": numbers[p.build_id],
        "by": names.get(p.author_ref),
        "may_verify": _may_verify(who, p),
        "replies": [
            {**fields(reply, r), "by": names.get(r.author_ref)} for r in answers if r.pin_id == p.id
        ],
    }


# ---------------------------------------------------------------------------- opening


def _target(row: Build, scene: str | None, name: str) -> uuid.UUID:
    own: uuid.UUID | None = getattr(row, name)
    if own is None and scene:
        value = next((x.get(name) for x in row.scenes if x["key"] == scene), None)
        own = uuid.UUID(value) if value else None
    if own is None:
        raise NotFound("Nothing to open here")
    return own


def launch(db: TenantSession, who: Principal, build_id: uuid.UUID, scene: str | None) -> LaunchOut:
    row = visible(db, who, build_id)
    return courseware.preview(db, who, _target(row, scene, "courseware_id"))


def play(db: TenantSession, who: Principal, build_id: uuid.UUID, scene: str | None) -> PlayOut:
    row = visible(db, who, build_id)
    return videos.play(db, who, videos.get(db, _target(row, scene, "video_id")))


# ---------------------------------------------------------------------------- comments


def _check_anchor(db: TenantSession, build: Build, a: s.Anchor) -> None:
    keys = {x["key"] for x in build.scenes}
    video = videos.get(db, build.video_id) if build.video_id else None
    wrong = (
        (a.page is not None and a.page > len(build.pages))
        or (a.scene is not None and build.kind != "live" and a.scene not in keys)
        or (a.seconds is not None and video is not None and a.seconds > video.seconds + 1)
        or (a.seconds is not None and build.kind in ("pdf", "storyboard", "guide", "live", "app"))
        or (a.x is not None and build.kind == "app")
        or (a.x is not None and build.kind == "pdf" and a.page is None)
    )
    if wrong:
        raise Invalid("This place is not in the build", code="wrong_place")


def add_pin(
    db: TenantSession, who: Principal, build_id: uuid.UUID, body: s.PinNew | s.StaffPinNew
) -> uuid.UUID:
    build = visible(db, who, build_id)
    projects.open_project(db, place(db, build).project.id)
    if build.status != "ready":
        raise Conflict("It is still being prepared", code="not_ready")
    _check_anchor(db, build, body.anchor)
    internal, owner = False, None
    if isinstance(body, s.StaffPinNew):
        internal, owner = body.internal, body.owner_ref
        projects.check_crew(db, owner)
    row = ReviewPin(
        id=uuid.uuid4(), tenant_id=db.tenant_id, build_id=build.id, internal=internal,
        by_client=not who.is_swift, category=body.category, body=body.body, state="open",
        anchor=body.anchor.model_dump(exclude_none=True), owner_ref=owner,
        author_ref=who.actor_ref,
    )  # fmt: skip
    db.add(row)
    return row.id


def _pin_for(
    db: TenantSession, who: Principal, pin_id: uuid.UUID, *, lock: bool = False
) -> ReviewPin:
    row = rows.one(db, ReviewPin, pin_id, lock=lock)
    if row is None or (row.internal and not who.is_swift):
        raise NotFound("Comment not found")
    visible(db, who, row.build_id)
    return row


def reply(
    db: TenantSession, who: Principal, pin_id: uuid.UUID, body: s.ReplyNew | s.StaffReplyNew
) -> uuid.UUID:
    pin = _pin_for(db, who, pin_id)
    internal = isinstance(body, s.StaffReplyNew) and body.internal
    row = ReviewReply(
        id=uuid.uuid4(), tenant_id=db.tenant_id, pin_id=pin.id, body=body.body,
        internal=internal or pin.internal, author_ref=who.actor_ref, at=utcnow(),
    )  # fmt: skip
    db.add(row)
    return row.id


def _may_verify(who: Principal, pin: ReviewPin) -> bool:
    """The side that raised it says whether it is solved, and never the person who solved it."""
    if pin.resolved_by_ref == who.actor_ref:
        return False
    if pin.by_client:
        return not who.is_swift
    return who.is_swift and (pin.author_ref == who.actor_ref or Cap.REVIEW_MODERATE in who.caps)


def set_pin_state(db: TenantSession, who: Principal, pin_id: uuid.UUID, body: s.PinState) -> None:
    pin = _pin_for(db, who, pin_id, lock=True)
    if pin.row_version != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if pin.state == body.state:
        return
    if body.state == "resolved":
        if not who.is_swift:
            raise Forbidden("Only the project team marks a comment as resolved")
        pin.resolved_by_ref, pin.verified_by_ref = who.actor_ref, None
    elif body.state == "verified":
        if pin.state != "resolved":
            raise Conflict("Nobody resolved this yet", code="not_resolved")
        if not _may_verify(who, pin):
            raise Forbidden("Somebody else must check this", code="own_work")
        pin.verified_by_ref = who.actor_ref
    else:
        if not (_may_verify(who, pin) or pin.resolved_by_ref == who.actor_ref):
            raise Forbidden("Somebody else must check this", code="own_work")
        pin.resolved_by_ref = pin.verified_by_ref = None
    pin.state = body.state


def set_pin_owner(db: TenantSession, who: Principal, pin_id: uuid.UUID, body: s.PinOwner) -> None:
    pin = _pin_for(db, who, pin_id, lock=True)
    if pin.row_version != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    projects.check_crew(db, body.owner_ref, pin.owner_ref)
    pin.owner_ref = body.owner_ref


# ---------------------------------------------------------------------------- signing


def sign(
    db: TenantSession, who: Principal, build_id: uuid.UUID, kind: str, body: s.Decision
) -> None:
    """The caller has checked who may decide. Here: the newest build, and never one's own."""
    projects.open_project(db, place(db, visible(db, who, build_id)).project.id)
    build = _get(db, build_id, lock=True)
    at = place(db, build)
    newest = gate.facts(db, [], [at.item]).newest(at.item)
    if build.status != "ready" or newest is None or newest.id != build.id:
        raise Conflict("There is a newer build", code="build_superseded")
    if who.actor_ref in build.maker_refs:
        raise Forbidden("You worked on this, so somebody else must sign it off", code="own_work")
    db.add(
        SignOff(
            id=uuid.uuid4(), tenant_id=db.tenant_id, build_id=build.id, stage_id=build.stage_id,
            build_hash=build.sha256, maker_refs=build.maker_refs, kind=kind,
            decision=body.decision, note=body.note, by_ref=who.actor_ref, at=utcnow(),
        )
    )  # fmt: skip
    db.flush()
    projects.note(
        db, who, at.project.id, f"{kind}_{body.decision}", item=at.item.id, text=body.note,
        number=build.number,
    )  # fmt: skip
    projects.event(
        db, "build.signed", who, "build", build.id, kind=kind, decision=body.decision,
        sha256=build.sha256,
    )  # fmt: skip


def decide(db: TenantSession, who: Principal, build_id: uuid.UUID, body: s.Decision) -> None:
    if who.is_swift:
        raise Forbidden("Only the client decides this")
    build = visible(db, who, build_id)
    at = place(db, build)
    if at.stage.gate != "client" or at.item.stage_id != at.stage.id:
        raise Conflict("This stage does not wait for your decision", code="no_decision_needed")
    sign(db, who, build_id, "client", body)
