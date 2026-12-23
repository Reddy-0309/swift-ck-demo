"""The release gate: a checklist with evidence for one exact build, and the QA sign-off."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from app.adapters.storage import private_storage
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Build, ReleaseCheck
from app.repositories import ops, rows
from app.repositories import studio as store
from app.schemas import studio as s
from app.services import uploads
from app.services.knowledge import people
from app.services.learn import courseware, videos
from app.services.studio import builds, gate, projects, rights

RTL = frozenset({"ar"})
_ACCESS = ("keyboard", "screen_reader", "contrast", "alt_text")
#: What is checked, by the kind of deliverable. The first ones the system looks at itself.
CHECKS: dict[str, tuple[str, ...]] = {
    "course": (
        "comments",
        "rights",
        "tracking",
        "captions",
        "rtl",
        "responsive",
        *_ACCESS,
        "alt_text",
        "text",
    ),
    "video": ("comments", "rights", "captions", "contrast", "flashing", "sound", "text"),
    "guide": ("comments", "rights", "rtl", "responsive", "text"),
    "document": ("comments", "rights", "rtl", "headings", "contrast", "alt_text", "text"),
}


@dataclass(frozen=True)
class Seen:
    state: str
    evidence: str


#: Null means that the system cannot tell, so a person has to look.
Look = Callable[[TenantSession, Build, builds.Place], Seen | None]


def _comments(db: TenantSession, build: Build, at: builds.Place) -> Seen:
    ids = [b.id for b in store.builds(db, [at.item.id])]
    left = sum(p.state != "verified" for p in store.pins(db, ids))
    if left:
        return Seen("fail", f"{left} comments are not verified yet")
    return Seen("pass", "Every comment on every build is verified")


def _parts(build: Build, name: str) -> list[uuid.UUID]:
    own = getattr(build, name)
    found = [own] if own else [uuid.UUID(x[name]) for x in build.scenes if x.get(name)]
    return list(dict.fromkeys(found))


def _tracking(db: TenantSession, build: Build, at: builds.Place) -> Seen | None:
    packages = [courseware.get(db, i) for i in _parts(build, "courseware_id")]
    if not packages:
        return (
            Seen("pass", "The platform records progress itself") if build.kind == "course" else None
        )
    warned = [p.title for p in packages if p.warnings]
    if warned:
        return Seen("fail", f"Warnings while reading: {', '.join(warned)}"[:2000])
    kinds = ", ".join(sorted({p.standard or "" for p in packages}))
    return Seen("pass", f"Read without warnings: {kinds}")


def _captions(db: TenantSession, build: Build, at: builds.Place) -> Seen | None:
    ids = _parts(build, "video_id")
    if not ids:
        packaged = bool(_parts(build, "courseware_id")) or build.kind not in ("course", "guide")
        return None if packaged else Seen("not_applicable", "No video in this build")
    without = [v.title for v in videos.out(db, [videos.get(db, i) for i in ids]) if not v.captions]
    if without:
        return Seen("fail", f"No captions: {', '.join(without)}"[:2000])
    return Seen("pass", f"Captions for {len(ids)} videos")


def _rtl(db: TenantSession, build: Build, at: builds.Place) -> Seen | None:
    if RTL & set(at.project.languages):
        return None
    return Seen("not_applicable", "No language in this project is written from right to left")


def _rights(db: TenantSession, build: Build, at: builds.Place) -> Seen | None:
    files = rights.Files(
        {uuid.UUID(i) for x in build.scenes for i in x.get("images", [])},
        set(_parts(build, "video_id")),
        set(_parts(build, "courseware_id")),
    )
    if build.upload_id:
        files.uploads.add(build.upload_id)
    if not files:
        return Seen("not_applicable", "No files in this build")
    found = rights.standing(db, files)
    if found.expired:
        return Seen("fail", f"Expired: {', '.join(found.expired)}"[:2000])
    # Files without a record, and whatever else is inside a package, need a person.
    if found.unknown or files.packages:
        return None
    soon = f". Ending within 60 days: {', '.join(found.expiring)}" if found.expiring else ""
    return Seen("pass", f"Every file has valid rights{soon}"[:2000])


LOOKS: dict[str, Look] = {
    "comments": _comments,
    "rights": _rights,
    "tracking": _tracking,
    "captions": _captions,
    "rtl": _rtl,
}


def _automatic(db: TenantSession, build: Build, at: builds.Place) -> dict[str, Seen]:
    out = {}
    for code in CHECKS[at.item.kind]:
        if code in LOOKS and (seen := LOOKS[code](db, build, at)):
            out[code] = seen
    return out


def _build(db: TenantSession, build_id: uuid.UUID, *, lock: bool = False) -> Build:
    row = rows.one(db, Build, build_id, lock=lock)
    if row is None:
        raise NotFound("Build not found")
    return row


def shown(db: TenantSession, who: Principal, build_id: uuid.UUID) -> s.ReleaseOut:
    build = _build(db, build_id)
    at = builds.place(db, build)
    seen, kept = _automatic(db, build, at), store.checks(db, build.id)
    names = people.names(db, {c.by_ref for c in kept.values()})
    checks = []
    for code in CHECKS[at.item.kind]:
        auto, row = seen.get(code), kept.get(code)
        checks.append(
            s.CheckOut(
                code=code, automatic=auto is not None,
                state=auto.state if auto else row.state if row else None,
                evidence=auto.evidence if auto else row.evidence if row else "",
                evidence_url=None if auto else _evidence_url(db, row),
                by=None if auto or row is None else names.get(row.by_ref),
                at=None if auto or row is None else row.at,
            )
        )  # fmt: skip
    newest = gate.facts(db, [], [at.item]).newest(at.item)
    is_newest = newest is not None and newest.id == build.id and build.status == "ready"
    ready = all(c.state in ("pass", "not_applicable") for c in checks)
    return s.ReleaseOut(
        build_id=build.id, number=build.number, fingerprint=build.sha256[:12], newest=is_newest,
        ready=ready, checks=checks,
        may_sign=is_newest
        and at.project.state == "active"
        and Cap.QA_SIGNOFF in who.caps
        and who.actor_ref not in build.maker_refs,
        sign_offs=[x for x in builds.signs(db, build) if x.kind == "release"],
    )  # fmt: skip


def _evidence_url(db: TenantSession, row: ReleaseCheck | None) -> str | None:
    upload = ops.upload(db, row.evidence_id) if row and row.evidence_id else None
    if upload is None or upload.object_key is None:
        return None
    return private_storage().presign_download(upload.object_key, upload.filename)


def _not_own(who: Principal, build: Build) -> None:
    if who.actor_ref in build.maker_refs:
        raise Forbidden("You worked on this, so somebody else must check it", code="own_work")


def check(
    db: TenantSession, who: Principal, build_id: uuid.UUID, code: str, body: s.ReleaseCheckIn
) -> None:
    at = builds.place(db, _build(db, build_id))
    projects.open_project(db, at.project.id)
    build = _build(db, build_id, lock=True)
    _not_own(who, build)
    if code not in CHECKS[at.item.kind]:
        raise NotFound("Check not found")
    if code in _automatic(db, build, at):
        raise Conflict("The system checks this itself", code="automatic_check")
    if body.evidence_id and uploads.get(db, who, body.evidence_id).status != "ready":
        raise Conflict("The upload is not ready", code="upload_not_ready")
    _keep(db, who, build, code, body.state, body.evidence, body.evidence_id)
    projects.event(db, "release.checked", who, "build", build.id, code=code, state=body.state)


def _keep(
    db: TenantSession, who: Principal, build: Build, code: str, state: str, evidence: str,
    evidence_id: uuid.UUID | None = None,
) -> None:  # fmt: skip
    row = store.checks(db, build.id).get(code)
    if row is None:
        row = ReleaseCheck(tenant_id=db.tenant_id, build_id=build.id, code=code)
        db.add(row)
    row.state, row.evidence, row.evidence_id = state, evidence, evidence_id
    row.by_ref, row.at = who.actor_ref, utcnow()


def sign(db: TenantSession, who: Principal, build_id: uuid.UUID, body: s.Decision) -> None:
    projects.open_project(db, builds.place(db, _build(db, build_id)).project.id)
    build = _build(db, build_id, lock=True)
    _not_own(who, build)
    if body.decision == "approved":
        if not shown(db, who, build_id).ready:
            raise Invalid("Some checks are missing or failed", code="checks_missing")
        # What the system saw is kept as it was at this moment.
        for code, seen in _automatic(db, build, builds.place(db, build)).items():
            _keep(db, who, build, code, seen.state, seen.evidence)
        db.flush()
    builds.sign(db, who, build_id, "release", body)
