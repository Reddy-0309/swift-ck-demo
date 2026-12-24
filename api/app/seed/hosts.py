"""Keys and packages for the two demo client applications in hosts/ (never in production)."""

from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path

from app.adapters.storage import private_storage
from app.core.db import TenantSession
from app.core.principal import Principal
from app.core.security import utcnow
from app.models import Package
from app.repositories import delivery as repo
from app.services.knowledge import hosts, packages

#: Tenant to the folder, the name, the roles it may claim and the guides in its package.
HOSTS = {
    "bank": (
        "bank",
        "Tamarind counter desk (demo)",
        ["branch_officer", "branch_manager"],
        ("Fire alarm in the branch", "Unattended bag in the banking hall"),
    ),
    "logistics": (
        "portal",
        "Delivery partner portal (demo)",
        ["delivery_associate", "hub_supervisor"],
        ("Vehicle breakdown on the road", "Address that feels unsafe"),
    ),
}


def load(db: TenantSession, admin: Principal) -> int:
    """Nothing happens unless SCK_DEMO_HOSTS_DIR names the folder that the demo hosts read."""
    folder = os.environ.get("SCK_DEMO_HOSTS_DIR")
    if not folder or db.tenant_id not in HOSTS:
        return 0
    name, label, roles, titles = HOSTS[db.tenant_id]
    target = Path(folder) / name
    host = next((h for h in repo.hosts(db) if h.name == label), None)
    if host and _written_for(target) == str(host.id):
        return 0
    if host:  # the folder was emptied, and a secret is shown only once
        host, made = hosts.rotate(db, admin, host.id)
    else:
        host, made = hosts.create(db, admin, name=label, work_roles=roles)
    target.mkdir(parents=True, exist_ok=True)
    chosen = [o.guide_id for o in packages.options(db) if o.title in titles]
    now = utcnow()
    for file, title, days, at in (
        ("current", "Safety basics (demo)", 90, now),
        ("expired", "Safety basics, expired (demo)", 30, now - timedelta(days=60)),
    ):
        row = packages.create(
            db, admin, name=title, guide_ids=chosen, languages=["en"], days=days, at=at
        )
        _write(target / f"{file}.zip", _bytes(row))
    keys = {k.key_id: k.public_key for k in packages.keys(db)}
    _write(target / "trusted-keys.json", json.dumps(keys).encode())
    credentials = {
        "tenant": db.tenant_id,
        "host_id": str(host.id),
        "api_key": made.api_key,
        "claim_secret": made.claim_secret,
    }
    _write(target / "credentials.json", json.dumps(credentials).encode())
    return 1


def _written_for(target: Path) -> str | None:
    try:
        return str(json.loads((target / "credentials.json").read_text())["host_id"])
    except (OSError, ValueError, KeyError):
        return None


def _bytes(row: Package) -> bytes:
    return b"".join(private_storage().read(row.object_key))


def _write(path: Path, data: bytes) -> None:
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(data)
