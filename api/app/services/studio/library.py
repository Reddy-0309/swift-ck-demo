"""The asset library: brand kits, templates, characters and the files that Swift may use."""

from __future__ import annotations

import uuid
from typing import Any

from app.adapters.storage import private_storage
from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, Invalid, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Asset, AssetUse
from app.repositories import assets as store
from app.repositories import knowledge as guides
from app.repositories import ops, rows
from app.schemas import assets as z
from app.schemas.knowledge import fields
from app.services import uploads
from app.services.learn import courseware, videos
from app.services.studio import rights as rules


def _event(db: TenantSession, action: str, who: Principal, row: Asset, **d: Any) -> None:
    audit.record(
        db, action, entity_type="asset", entity_id=str(row.id), actor_ref=who.actor_ref,
        kind=row.kind, rights_id=str(row.rights_id), **d,
    )  # fmt: skip


def listing(db: TenantSession) -> list[z.AssetOut]:
    now, storage = utcnow(), private_storage()
    records = {r.id: r for r in guides.rights(db)}
    out = []
    for a in store.assets(db):
        r, upload = records[a.rights_id], ops.upload(db, a.upload_id) if a.upload_id else None
        url = None
        if upload and upload.object_key and upload.media_type:
            look = upload.media_type.startswith(("image/", "audio/"))
            url = (
                storage.presign_view(upload.object_key, upload.media_type)
                if look
                else storage.presign_download(upload.object_key, upload.filename)
            )
        out.append(
            z.AssetOut.model_validate(
                {
                    **fields(z.AssetOut, a),
                    "rights": r.title,
                    "rights_state": rules.state(r, now),
                    "expires_at": r.expires_at,
                    "filename": upload.filename if upload else None,
                    "media_type": upload.media_type if upload else None,
                    "url": url,
                }
            )
        )
    return out


def _links(db: TenantSession, body: z.AssetIn) -> None:
    if body.rights_id not in {r.id for r in guides.rights(db)}:
        raise Invalid("Choose a rights record", code="rights_required")
    if body.kit_id:
        kit = rows.one(db, Asset, body.kit_id)
        if kit is None or kit.kind != "brand_kit":
            raise Invalid("Choose a brand kit", code="unknown_kit")


def _fill(row: Asset, body: z.AssetIn) -> None:
    for name in ("title", "kind", "rights_id", "kit_id", "alt_text", "note"):
        setattr(row, name, getattr(body, name))
    row.colours = [c.model_dump() for c in body.colours]


def add(db: TenantSession, who: Principal, body: z.AssetNew) -> uuid.UUID:
    _links(db, body)
    row = Asset(id=uuid.uuid4(), tenant_id=db.tenant_id, created_by_ref=who.actor_ref)
    _fill(row, body)
    if body.upload_id:
        upload = uploads.get(db, who, body.upload_id, lock=True)
        if upload.status != "ready":
            raise Conflict("The upload is not ready", code="upload_not_ready")
        if store.by_hash(db, upload.sha256):
            raise Conflict("This file is in the library already", code="duplicate_asset")
        row.upload_id, row.sha256 = upload.id, upload.sha256
    db.add(row)
    db.flush()
    _event(db, "asset.added", who, row)
    return row.id


def _one(db: TenantSession, asset_id: uuid.UUID) -> Asset:
    row = rows.one(db, Asset, asset_id, lock=True)
    if row is None:
        raise NotFound("Asset not found")
    return row


def change(db: TenantSession, who: Principal, asset_id: uuid.UUID, body: z.AssetChange) -> None:
    row = _one(db, asset_id)
    if row.row_version != body.row_version:
        raise Conflict("Someone else changed this. Reload and try again.", code="stale")
    if (row.kind == "brand_kit") != (body.kind == "brand_kit"):
        raise Conflict("A brand kit stays a brand kit", code="kind_is_fixed")
    _links(db, body)
    _fill(row, body)
    if body.archived != (row.archived_at is not None):
        row.archived_at = utcnow() if body.archived else None
    db.flush()
    _event(db, "asset.changed", who, row, archived=body.archived)


def declare(db: TenantSession, who: Principal, asset_id: uuid.UUID, body: z.Declared) -> uuid.UUID:
    row = _one(db, asset_id)
    if row.kind == "brand_kit":
        raise Conflict("Choose one asset of the kit", code="kit_is_a_folder")
    if body.video_id:
        videos.get(db, body.video_id)
    else:
        assert body.courseware_id
        courseware.get(db, body.courseware_id)
    for x in store.declared(db):
        if (x.asset_id, x.video_id, x.courseware_id) == (
            row.id, body.video_id, body.courseware_id,
        ):  # fmt: skip
            return x.id
    use = AssetUse(
        id=uuid.uuid4(), tenant_id=db.tenant_id, asset_id=row.id, video_id=body.video_id,
        courseware_id=body.courseware_id, by_ref=who.actor_ref,
    )  # fmt: skip
    db.add(use)
    _event(db, "asset.use_declared", who, row, declared=True)
    return use.id


def undeclare(db: TenantSession, who: Principal, use_id: uuid.UUID) -> None:
    use = rows.one(db, AssetUse, use_id)
    if use is None:
        raise NotFound("Use not found")
    _event(db, "asset.use_declared", who, _one(db, use.asset_id), declared=False)
    db.delete(use)
