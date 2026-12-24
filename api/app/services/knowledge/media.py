"""Slides, narration and diagrams of a guide, and what happens to them when the text changes."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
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
from app.models import GuideVersion, MediaAsset, RightsRecord, SlideTemplate, Translation
from app.repositories import knowledge as repo
from app.services import uploads
from app.services.knowledge import guides, people, texts, wording
from app.services.knowledge.labels import LABELS

PPTX = f"{uploads.OFFICE}.presentationml.presentation"
#: Delivered to workers.
SERVED = ("approved", "minor_revision_pending")
OPEN = ("building", "draft", *SERVED)
KIND_OF_UPLOAD = {"audio": "audio", "diagram": "image"}


def _event(db: TenantSession, action: str, asset: MediaAsset, ref: str, **details: Any) -> None:
    audit.record(db, action, entity_type="media", entity_id=str(asset.id), actor_ref=ref, **details)


def get(db: TenantSession, media_id: uuid.UUID, *, lock: bool = False) -> MediaAsset:
    row = repo.one(db, MediaAsset, media_id, lock=lock)
    if row is None:
        raise NotFound("Media not found")
    return row


# ---------------------------------------------------------------------------- rights, templates


def expired(rights: RightsRecord, now: datetime) -> bool:
    return rights.expires_at is not None and rights.expires_at <= now


def valid_rights(db: TenantSession, rights_id: uuid.UUID) -> RightsRecord:
    row = repo.one(db, RightsRecord, rights_id)
    if row is None:
        raise Invalid("Choose a rights record", code="rights_required")
    if expired(row, utcnow()):
        raise Conflict("These rights have expired", code="rights_expired")
    return row


def record_rights(
    db: TenantSession,
    actor: Principal,
    *,
    title: str,
    holder: str,
    licence: str,
    expires_at: datetime | None,
    kind: str = "licence",
) -> RightsRecord:
    row = RightsRecord(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        title=title,
        kind=kind,
        holder=holder,
        licence=licence,
        expires_at=expires_at,
        created_by_ref=actor.actor_ref,
    )
    db.add(row)
    db.flush()
    _rights_event(db, "rights.recorded", row, actor)
    return row


def change_rights(
    db: TenantSession,
    actor: Principal,
    rights_id: uuid.UUID,
    *,
    row_version: int,
    licence: str,
    expires_at: datetime | None,
) -> RightsRecord:
    row = repo.one(db, RightsRecord, rights_id, lock=True)
    if row is None:
        raise NotFound("Rights record not found")
    if row.row_version != row_version:
        raise Conflict("Someone else changed this record first", code="stale")
    if row.expires_at != expires_at:
        row.alerted_days = None
    row.licence, row.expires_at = licence, expires_at
    db.flush()
    _rights_event(db, "rights.changed", row, actor)
    return row


def _rights_event(db: TenantSession, action: str, row: RightsRecord, actor: Principal) -> None:
    audit.record(
        db,
        action,
        entity_type="rights",
        entity_id=str(row.id),
        actor_ref=actor.actor_ref,
        expires=row.expires_at.isoformat() if row.expires_at else None,
    )


def add_template(
    db: TenantSession, actor: Principal, *, upload_id: uuid.UUID, name: str
) -> SlideTemplate:
    upload = uploads.get(db, actor, upload_id, lock=True)
    if upload.kind != "template" or upload.status != "ready" or not upload.object_key:
        raise Conflict("The file is not ready yet", code="upload_not_ready")
    if any(t.sha256 == upload.sha256 for t in repo.templates(db)):
        raise Conflict("This template is already here", code="duplicate_template")
    row = SlideTemplate(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        name=name,
        object_key=upload.object_key,
        sha256=upload.sha256,
        created_by_ref=actor.actor_ref,
        created_at=utcnow(),
    )
    db.add(row)
    db.flush()
    audit.record(
        db,
        "template.added",
        entity_type="template",
        entity_id=str(row.id),
        actor_ref=actor.actor_ref,
        sha256=row.sha256,
    )
    return row


# ---------------------------------------------------------------------------- making


def approved_text(db: TenantSession, version: GuideVersion, language: str) -> texts.Text:
    if version.state != "published":
        raise Conflict("Publish this version first", code="not_published")
    text = texts.approved(db, version, language)
    if text is None:
        raise Conflict("This language is not approved yet", code="language_not_approved")
    return text


@dataclass(frozen=True)
class ScriptLine:
    key: uuid.UUID
    type: str
    label: str
    text: str


def script(db: TenantSession, version_id: uuid.UUID, language: str) -> tuple[str, list[ScriptLine]]:
    """What a narrator reads. Every line is an approved block."""
    text = approved_text(db, guides.get_version(db, version_id), language)
    labels = LABELS.get(language, LABELS["en"])
    lines = [ScriptLine(x.key, x.type, labels.get(x.type, ""), x.text) for x in text.lines]
    return text.title, lines


@dataclass(frozen=True)
class Label:
    x: float
    y: float
    text: str
    block_key: uuid.UUID | None = None


def create(
    db: TenantSession,
    actor: Principal,
    *,
    version_id: uuid.UUID,
    language: str,
    kind: str,
    title: str,
    rights_id: uuid.UUID,
    upload_id: uuid.UUID | None = None,
    template_id: uuid.UUID | None = None,
    labels: Sequence[Label] = (),
) -> MediaAsset:
    version = guides.get_version(db, version_id)
    text = approved_text(db, version, language)
    valid_rights(db, rights_id)
    row = MediaAsset(
        id=uuid.uuid4(),
        tenant_id=db.tenant_id,
        guide_id=version.guide_id,
        version_id=version.id,
        translation_id=text.translation.id if text.translation else None,
        text_hash=text.hash,
        plays_with_id=version.id,
        language=language,
        kind=kind,
        title=title,
        state="building" if kind == "slides" else "draft",
        rights_id=rights_id,
        labels=[],
        created_by_ref=actor.actor_ref,
    )
    if kind == "slides":
        if template_id and repo.one(db, SlideTemplate, template_id) is None:
            raise Invalid("Choose a template from the list", code="invalid_template")
        row.template_id = template_id
    else:
        if upload_id is None:
            raise Invalid("Add a file", code="file_required")
        upload = uploads.get(db, actor, upload_id, lock=True)
        if upload.kind != KIND_OF_UPLOAD[kind] or upload.status != "ready":
            raise Conflict("The file is not ready yet", code="upload_not_ready")
        row.object_key, row.sha256 = upload.object_key, upload.sha256
        row.size, row.media_type = upload.size, upload.media_type
    if kind == "diagram":
        row.labels = _labels(labels, text)
    db.add(row)
    db.flush()
    _event(
        db,
        "media.created",
        row,
        actor.actor_ref,
        kind=kind,
        language=language,
        number=version.number,
        rights_id=str(rights_id),
    )
    if kind == "slides":
        enqueue(db, "media.slides", media_id=str(row.id))
    return row


def _labels(labels: Sequence[Label], text: texts.Text) -> list[dict[str, Any]]:
    """A label that belongs to a block may not state other numbers or codes than the block."""
    lines = {x.key: x.text for x in text.lines}
    allowed = wording.protected(" ".join(lines.values()), text.language)
    if not labels:
        raise Invalid("Add at least one label", code="labels_required")
    out = []
    for label in labels:
        if label.block_key and label.block_key not in lines:
            raise Invalid("The label points to a block that is not there", code="invalid_blocks")
        own = (
            wording.protected(lines[label.block_key], text.language) if label.block_key else allowed
        )
        if set(wording.protected(label.text, text.language)) - set(own):
            raise Invalid(
                "A label has a number, unit or code that is not in the guide",
                code="values_changed",
            )
        out.append(
            {
                "x": label.x,
                "y": label.y,
                "text": label.text,
                "block_key": str(label.block_key) if label.block_key else None,
            }
        )
    return out


# ---------------------------------------------------------------------------- slides, in the worker


@dataclass
class SlideJob:
    template_key: str | None
    options: dict[str, Any]


def slide_job(db: TenantSession, media_id: uuid.UUID) -> SlideJob | None:
    row = get(db, media_id)
    if row.state != "building":
        return None
    version = guides.get_version(db, row.version_id)
    text = texts.approved(db, version, row.language)
    if text is None or text.hash != row.text_hash:
        return None  # the text moved on, so this asset is stale already
    template = repo.one(db, SlideTemplate, row.template_id) if row.template_id else None
    guide = guides.get_guide(db, row.guide_id)
    return SlideJob(
        template.object_key if template else None,
        {
            "language": row.language,
            "title": text.title,
            "footer": f"{guide.key}, version {version.number}, {row.language}",
            "labels": LABELS.get(row.language, LABELS["en"]),
            "blocks": [{"type": x.type, "text": x.text} for x in text.lines],
        },
    )


def build_slides(job: SlideJob) -> tuple[bytes, int]:
    """No transaction is open while this runs."""
    data = b"".join(private_storage().read(job.template_key)) if job.template_key else b""
    with parsing.run("slides", data, timeout=300, **job.options) as out:
        return out.file(out.reply["file"]), out.reply["slides"]


def finish_slides(
    db: TenantSession, media_id: uuid.UUID, built: tuple[bytes, int] | None, error: str = ""
) -> None:
    row = get(db, media_id, lock=True)
    if row.state != "building":
        return
    if built is None:
        row.state, row.reason = "failed", error
        _event(db, "media.build_failed", row, row.created_by_ref, reason=error)
        return
    data, slides = built
    key = f"{db.tenant_id}/slides/{row.id}.pptx"
    private_storage().put(key, data, PPTX)
    row.object_key, row.sha256, row.size = key, sha256_hex(data), len(data)
    row.media_type, row.state = PPTX, "draft"
    _event(db, "media.built", row, row.created_by_ref, sha256=row.sha256, slides=slides)


# ---------------------------------------------------------------------------- checking


def _checkable(
    db: TenantSession, actor: Principal, media_id: uuid.UUID, row_version: int
) -> MediaAsset:
    row = get(db, media_id, lock=True)
    if row.state != "draft":
        raise Conflict("This media is not waiting for approval", code="not_a_draft")
    if row.row_version != row_version:
        raise Conflict("Someone else changed this media first", code="stale")
    if actor.actor_ref == row.created_by_ref:
        raise Forbidden("You made this, so someone else must check it", code="own_work")
    return row


def listened(
    db: TenantSession, actor: Principal, media_id: uuid.UUID, row_version: int
) -> MediaAsset:
    """Someone who knows the language heard the whole recording and compared it with the text."""
    row = _checkable(db, actor, media_id, row_version)
    if row.kind != "audio":
        raise Conflict("Only audio needs a listening check", code="not_audio")
    people.require_language(db, actor, row.language)
    row.checked_by_ref, row.checked_at = actor.actor_ref, utcnow()
    db.flush()
    _event(db, "media.listened", row, actor.actor_ref, language=row.language)
    return row


def approve(
    db: TenantSession, actor: Principal, media_id: uuid.UUID, row_version: int
) -> MediaAsset:
    actor.require(Cap.MEDIA_APPROVE)
    row = _checkable(db, actor, media_id, row_version)
    valid_rights(db, row.rights_id)
    if row.kind == "audio" and row.checked_by_ref is None:
        raise Conflict("Someone must listen to it first", code="not_listened")
    text = approved_text(db, guides.get_version(db, row.plays_with_id), row.language)
    if text.hash != row.text_hash:
        raise Conflict("The text changed after this was made", code="stale_text")
    row.state, row.approved_by_ref, row.approved_at = "approved", actor.actor_ref, utcnow()
    db.flush()
    _event(
        db,
        "media.approved",
        row,
        actor.actor_ref,
        kind=row.kind,
        language=row.language,
        sha256=row.sha256,
    )
    return row


def keep(db: TenantSession, actor: Principal, media_id: uuid.UUID, row_version: int) -> MediaAsset:
    """The producer decided that a minor revision does not need a new recording."""
    row = get(db, media_id, lock=True)
    if row.state != "minor_revision_pending":
        raise Conflict("There is nothing to decide", code="not_pending")
    if row.row_version != row_version:
        raise Conflict("Someone else changed this media first", code="stale")
    version = guides.get_version(db, row.plays_with_id)
    row.state = "approved"
    db.flush()
    _event(
        db,
        "media.kept",
        row,
        actor.actor_ref,
        kind=row.kind,
        language=row.language,
        number=version.number,
    )
    return row


def withdraw(db: TenantSession, actor: Principal, media_id: uuid.UUID) -> MediaAsset:
    row = get(db, media_id, lock=True)
    if row.state in ("withdrawn", "building"):
        raise Conflict("This media cannot be withdrawn now", code="not_published")
    row.state = "withdrawn"
    db.flush()
    _event(db, "media.withdrawn", row, actor.actor_ref, kind=row.kind, language=row.language)
    return row


# ---------------------------------------------------------------------------- the text moved on


def _stale(db: TenantSession, row: MediaAsset, cause: str, ref: str) -> None:
    row.state, row.reason = "stale", cause
    _event(db, "media.stale", row, ref, cause=cause)


def _move(db: TenantSession, row: MediaAsset, version: GuideVersion, *, changed: bool) -> None:
    """Deliver it with the new version. A draft made from other words cannot move."""
    assert version.published_by_ref
    if changed and row.state not in SERVED:
        _stale(db, row, "text_changed", version.published_by_ref)
        return
    row.plays_with_id = version.id
    if changed:
        row.state = "minor_revision_pending"
        _event(db, "media.minor_revision", row, version.published_by_ref, number=version.number)


def follow(db: TenantSession, version: GuideVersion) -> None:
    """A version took over. Only a confirmed minor revision keeps media in use (PRD §5)."""
    assert version.published_by_ref
    for row in repo.media(db, version.guide_id, *OPEN):
        if row.plays_with_id == version.id:
            continue
        if not version.minor:
            _stale(db, row, "text_changed", version.published_by_ref)
            continue
        text = texts.approved(db, version, row.language)
        # A language that is not approved yet is settled when its translation is.
        if text is not None:
            _settle(db, row, version, text)
    db.flush()


def translation_approved(db: TenantSession, row: Translation, version: GuideVersion) -> None:
    if version.state != "published" or version not in repo.effective(
        db, utcnow(), version.guide_id
    ):
        return
    text = texts.translated_text(db, row, repo.blocks(db, version.id))
    for asset in repo.media(db, version.guide_id, *OPEN, language=row.language):
        _settle(db, asset, version, text)
    db.flush()


def _settle(db: TenantSession, row: MediaAsset, version: GuideVersion, now: texts.Text) -> None:
    if row.text_hash == now.hash:
        _move(db, row, version, changed=False)
        return
    made_from = guides.get_version(db, row.version_id)
    blocks = repo.blocks(db, made_from.id)
    old = texts.source_text(made_from, blocks)
    if row.translation_id and (origin := repo.one(db, Translation, row.translation_id)):
        old = texts.translated_text(db, origin, blocks)
    # Checked against the words that were recorded, so small steps cannot add up unnoticed.
    if wording.why_not_minor(
        old.lines,
        now.lines,
        fields_before={"title": old.title, "escalation_route": old.escalation_route},
        fields_after={"title": now.title, "escalation_route": now.escalation_route},
        names=[*version.equipment_models, *version.asset_ids],
        language=row.language,
    ):
        assert version.published_by_ref
        _stale(db, row, "text_changed", version.published_by_ref)
    else:
        _move(db, row, version, changed=True)


def guide_withdrawn(db: TenantSession, version: GuideVersion, ref: str) -> int:
    rows = [m for m in repo.media(db, version.guide_id, *OPEN) if m.plays_with_id == version.id]
    for row in rows:
        _stale(db, row, "guide_withdrawn", ref)
    db.flush()
    return len(rows)


def translation_withdrawn(
    db: TenantSession, row: Translation, version: GuideVersion, ref: str
) -> None:
    for asset in repo.media(db, version.guide_id, *OPEN, language=row.language):
        if asset.plays_with_id == version.id:
            _stale(db, asset, "translation_withdrawn", ref)
    db.flush()


# ---------------------------------------------------------------------------- reading


@dataclass
class Shown:
    asset: MediaAsset
    rights: RightsRecord
    url: str | None


def _shown(m: MediaAsset, rights: RightsRecord) -> Shown:
    if not m.object_key:
        return Shown(m, rights, None)
    return Shown(m, rights, private_storage().presign_view(m.object_key, m.media_type or ""))


def shown(db: TenantSession, media_id: uuid.UUID) -> Shown:
    row = get(db, media_id)
    rights = repo.one(db, RightsRecord, row.rights_id)
    assert rights
    return _shown(row, rights)


def all_rights(db: TenantSession) -> Sequence[RightsRecord]:
    return repo.rights(db)


def all_templates(db: TenantSession) -> Sequence[SlideTemplate]:
    return repo.templates(db)


def listing(db: TenantSession, guide_id: uuid.UUID) -> list[Shown]:
    rights = {r.id: r for r in repo.rights(db)}
    guide = guides.get_guide(db, guide_id)
    return [_shown(m, rights[m.rights_id]) for m in repo.media(db, guide.id)]


def served(db: TenantSession, version: GuideVersion, language: str) -> list[Shown]:
    """What a worker may open: approved, for exactly this version, with rights still valid."""
    now = utcnow()
    rights = {r.id: r for r in repo.rights(db)}
    return [
        _shown(m, rights[m.rights_id])
        for m in repo.media(db, version.guide_id, *SERVED, language=language)
        if m.plays_with_id == version.id and m.object_key and not expired(rights[m.rights_id], now)
    ]
