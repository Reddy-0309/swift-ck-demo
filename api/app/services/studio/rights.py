"""Which licences reach which courses and guides, and what happens when one runs out."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.capabilities import ROLE_CAPS, Cap
from app.core.config import SWIFT_TENANT
from app.core.db import TenantSession, tenant_scope
from app.core.errors import Conflict
from app.core.security import utcnow
from app.models import Asset, AssetUse, CourseStep, RightsRecord
from app.repositories import assets as store
from app.repositories import identity
from app.repositories import knowledge as guides
from app.schemas import assets as z
from app.services import mail

WARN = timedelta(days=60)
#: A message goes out as each of these is reached.
STEPS = (0, 7, 30, 60)


def state(rights: RightsRecord, now: datetime) -> z.RightsState:
    if rights.expires_at is None or rights.expires_at > now + WARN:
        return "valid"
    return "expiring" if rights.expires_at > now else "expired"


@dataclass(frozen=True)
class Files:
    """What some content is made of."""

    uploads: set[uuid.UUID] = field(default_factory=set)
    videos: set[uuid.UUID] = field(default_factory=set)
    packages: set[uuid.UUID] = field(default_factory=set)

    def __bool__(self) -> bool:
        return bool(self.uploads or self.videos or self.packages)


def files_of(steps: Iterable[CourseStep]) -> Files:
    out = Files()
    for x in steps:
        out.uploads.update(
            uuid.UUID(str(b["upload_id"])) for b in x.body.get("blocks", []) if b.get("upload_id")
        )
        if x.video_id:
            out.videos.add(x.video_id)
        if x.courseware_id:
            out.packages.add(x.courseware_id)
    return out


@dataclass(frozen=True)
class Reach:
    """For every file, the assets that are in it."""

    uploads: dict[uuid.UUID, set[uuid.UUID]]
    videos: dict[uuid.UUID, set[uuid.UUID]]
    packages: dict[uuid.UUID, set[uuid.UUID]]

    def assets(self, files: Files) -> set[uuid.UUID]:
        out: set[uuid.UUID] = set()
        for known, wanted in (
            (self.uploads, files.uploads), (self.videos, files.videos),
            (self.packages, files.packages),
        ):  # fmt: skip
            for i in wanted:
                out |= known.get(i, set())
        return out


def reach(db: TenantSession, assets: Collection[Asset], declared: Iterable[AssetUse]) -> Reach:
    own = {a.sha256: a.id for a in assets if a.sha256}
    out = Reach(defaultdict(set), defaultdict(set), defaultdict(set))
    for upload, sha256 in store.uploads(db, own):
        out.uploads[upload].add(own[sha256])
    for video, upload in store.videos(db, out.uploads):
        out.videos[video] |= out.uploads[upload]
    for package, upload in store.packages(db, out.uploads):
        out.packages[package] |= out.uploads[upload]
    for package, sha256 in store.packed(db, own):
        out.packages[package].add(own[sha256])
    ids = {a.id for a in assets}
    for x in declared:
        if x.asset_id in ids:
            if x.video_id:
                out.videos[x.video_id].add(x.asset_id)
            if x.courseware_id:
                out.packages[x.courseware_id].add(x.asset_id)
    return out


def uses(db: TenantSession, rights_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, list[z.UseOut]]:
    """Every course and guide that these rights reach, live or draft."""
    assets = {a.id: a for a in store.assets(db) if a.rights_id in rights_ids}
    declared = store.declared(db)
    found = reach(db, assets.values(), declared)
    versions = {v.id: v for v in store.versions(db)}
    #: rights, asset, kind and id, to the title and "is live"
    out: dict[tuple[uuid.UUID, uuid.UUID | None, str, uuid.UUID], tuple[str, bool]] = {}
    said: dict[tuple[uuid.UUID, uuid.UUID], set[uuid.UUID]] = defaultdict(set)

    def add(
        rights: uuid.UUID, asset: uuid.UUID | None, kind: str, at: uuid.UUID, title: str, live: bool
    ) -> None:
        old = out.get((rights, asset, kind, at))
        out[rights, asset, kind, at] = (old[0], old[1] or live) if old else (title, live)

    by_version: dict[uuid.UUID, list[CourseStep]] = defaultdict(list)
    for x in store.steps(db, versions):
        by_version[x.version_id].append(x)
    for version_id, steps in by_version.items():
        v, files = versions[version_id], files_of(steps)
        for asset in found.assets(files):
            add(assets[asset].rights_id, asset, "course", v.course_id, v.title, v.state != "draft")
        for d in declared:
            if d.asset_id in assets and (
                d.video_id in files.videos or d.courseware_id in files.packages
            ):
                said[d.asset_id, v.course_id].add(d.id)

    hashes = {a.sha256: a for a in assets.values() if a.sha256}
    media = store.media(db, rights_ids, hashes)
    titles: dict[uuid.UUID, str] = {}
    for g in guides.versions(db, {m.guide_id for m in media}):  # the newest first
        titles.setdefault(g.guide_id, g.title)
    courses = defaultdict(list)
    for version_id, guide_id in store.guide_courses(db, titles):
        if version_id in versions:
            courses[guide_id].append(versions[version_id])
    for m in media:
        same = hashes.get(m.sha256 or "")
        owners: set[tuple[uuid.UUID, uuid.UUID | None]] = (
            {(m.rights_id, None)} if m.rights_id in rights_ids else set()
        )
        if same:
            owners = {(same.rights_id, same.id)}
        live = m.state in ("approved", "minor_revision_pending")
        for rights_id, asset_id in owners:
            add(rights_id, asset_id, "guide", m.guide_id, titles.get(m.guide_id, m.title), live)
            for v in courses[m.guide_id]:
                shown = live and v.state != "draft"
                add(rights_id, asset_id, "course", v.course_id, v.title, shown)
    for rights_id, table_id, title in store.spoken(db, rights_ids):
        add(rights_id, None, "strings", table_id, title, False)

    listed: dict[uuid.UUID, list[z.UseOut]] = defaultdict(list)
    for (rights_id, asset_id, kind, at), (title, live) in sorted(
        out.items(), key=lambda x: (x[0][2], x[1][0].casefold(), str(x[0]))
    ):
        listed[rights_id].append(
            z.UseOut.model_validate(
                {
                    "asset_id": asset_id, "kind": kind, "id": at, "title": title, "live": live,
                    "declared": sorted(said[asset_id, at]) if asset_id else [],
                }
            )
        )  # fmt: skip
    return listed


def everything(db: TenantSession) -> list[z.RightsUse]:
    now, records = utcnow(), guides.rights(db)
    found = uses(db, {r.id for r in records})
    return [
        z.RightsUse(
            rights_id=r.id, title=r.title, holder=r.holder, kind=r.kind, expires_at=r.expires_at,
            state=state(r, now), uses=found.get(r.id, []),
        )
        for r in records
    ]  # fmt: skip


# ---------------------------------------------------------------------------- gates


@dataclass(frozen=True)
class Standing:
    """How the files of some content stand: with a licence, without one, or with an old one."""

    known: int
    expired: list[str]
    expiring: list[str]
    unknown: int


def standing(db: TenantSession, files: Files) -> Standing:
    assets = {a.id: a for a in store.assets(db)}
    found = reach(db, assets.values(), store.declared(db))
    used = [assets[i] for i in found.assets(files)]
    now, records = utcnow(), {r.id: r for r in guides.rights(db)}

    def of(wanted: str) -> list[str]:
        return sorted(a.title for a in used if state(records[a.rights_id], now) == wanted)

    unknown = sum(
        not known.get(i)
        for known, wanted in (
            (found.uploads, files.uploads), (found.videos, files.videos),
            (found.packages, files.packages),
        )
        for i in wanted
    )  # fmt: skip
    return Standing(len(used), of("expired"), of("expiring"), unknown)


def check_publish(db: TenantSession, steps: Sequence[CourseStep]) -> None:
    files = files_of(steps)
    if files and (gone := standing(db, files).expired):
        raise Conflict(
            f"The rights have expired: {', '.join(gone)}. Renew them or replace the files.",
            code="rights_expired",
        )


# ---------------------------------------------------------------------------- alerts


def remind(db: TenantSession, now: datetime | None = None) -> int:
    """Worker, hourly: one message as a licence comes to 60, 30 and 7 days, and when it ends."""
    now = now or utcnow()
    org = identity.organisation(db)
    if org is None or not org.active or not 8 <= now.astimezone(ZoneInfo(org.timezone)).hour < 20:
        return 0
    due = []
    for r in store.ending(db, now + WARN):
        assert r.expires_at
        left = (r.expires_at - now).total_seconds() / 86400
        reached = next(d for d in STEPS if left <= d)
        if r.alerted_days is None or reached < r.alerted_days:
            due.append((r, reached))
    if not due:
        return 0
    found = uses(db, {r.id for r, _ in due})
    people = _people(db)
    for r, reached in due:
        store.alerted(db, r.id, reached)
        names = sorted({u.title for u in found.get(r.id, []) if u.kind != "strings"})
        listed = ", ".join(names[:20]) + (f" and {len(names) - 20} more" if len(names) > 20 else "")
        for name, email in people:
            mail.queue(
                db, to=email, template="rights_expired" if reached == 0 else "rights_expiring",
                org=org, path="/assets", name=name, rights=r.title,
                when=r.expires_at.astimezone(ZoneInfo(org.timezone)).date().isoformat()
                if r.expires_at else "",
                used=listed or "nothing yet",
            )  # fmt: skip
    return len(due)


def _people(db: TenantSession) -> list[tuple[str, str]]:
    """Everybody who may renew a licence here: in this organisation, or assigned to it by Swift."""
    client = db.tenant_id
    roles = {r for r, caps in ROLE_CAPS.items() if Cap.RIGHTS_MANAGE in caps}
    found = {u.id: u for r in roles for u in identity.with_role(db, r)}
    out = [(u.display_name, u.email) for u in found.values() if u.email]
    if client != SWIFT_TENANT:
        with tenant_scope(db, SWIFT_TENANT):
            out += [
                (u.display_name, u.email)
                for u in identity.crew(db, client)
                if u.email and roles & set(u.roles)
            ]
    return sorted(set(out))
