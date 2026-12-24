"""Demonstration guides, made with the same services that people use.

The approvals here belong to fictional reviewers and only show how the work looks. Translations are
machine-assisted samples: they stay unapproved, because no native reader has checked them.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.adapters.storage import private_storage
from app.core.capabilities import capabilities
from app.core.config import SWIFT_TENANT
from app.core.db import TenantSession, tenant_scope
from app.core.principal import Principal
from app.core.security import sha256_hex, utcnow
from app.models import GuideVersion, User
from app.repositories import identity as identity_repo
from app.repositories import knowledge as repo
from app.services.knowledge import extraction, guides, review, sources, translations

CONTENT = Path(__file__).parent / "content"


@dataclass(frozen=True)
class Document:
    file: str
    key: str
    title: str
    #: Guide title to where it stops: "draft", "in_review", "hazard" (waits for the hazard
    #: reviewer) or "published". Guides that are not named stay drafts.
    states: tuple[tuple[str, str], ...]


DOCUMENTS: dict[str, tuple[Document, ...]] = {
    "logistics": (
        Document(
            "sop-dl-014-r1.md",
            "SOP-DL-014",
            "Parcel pickup and pickup exceptions",
            (
                ("Standard parcel pickup", "published"),
                ("Damaged packaging at pickup", "published"),
                ("Address mismatch at pickup", "published"),
                ("Cash-on-delivery discrepancy review", "published"),
            ),
        ),
        # The weight limit changes from 15 to 12 kg: one guide has a new draft to compare.
        Document("sop-dl-014-r2.md", "SOP-DL-014", "Parcel pickup and pickup exceptions", ()),
        # For everyone, so these can go into a signed package.
        Document(
            "sop-dl-020.md",
            "SOP-DL-020",
            "Safety on the road",
            (
                ("Vehicle breakdown on the road", "published"),
                ("Address that feels unsafe", "published"),
            ),
        ),
    ),
    "manufacturing": (
        Document(
            "sop-mt-012.md",
            "SOP-MT-012",
            "Isolation and vehicle pre-use checks",
            (
                ("Lockout and tagout before maintenance", "hazard"),
                ("Forklift pre-use check", "published"),
            ),
        ),
    ),
    "bank": (
        Document(
            "sop-br-003.md",
            "SOP-BR-003",
            "Branch counter procedures",
            (
                ("Opening the cash counter", "published"),
                ("Customer identity check before account opening", "published"),
                ("Suspicious cash deposit", "in_review"),
            ),
        ),
        Document(
            "sop-br-011.md",
            "SOP-BR-011",
            "Everyone in the branch",
            (
                ("Fire alarm in the branch", "published"),
                ("Unattended bag in the banking hall", "published"),
            ),
        ),
    ),
    "retail": (
        Document(
            "sop-rt-005.md",
            "SOP-RT-005",
            "Store floor safety",
            (
                ("Cleaning up a spill on the shop floor", "published"),
                ("Daily fire exit and extinguisher check", "published"),
            ),
        ),
    ),
}
#: These wait in the bilingual reviewer's list. The others are open drafts.
SUBMITTED = {("sop-dl-014.damaged-packaging-at-pickup", "kn"),
             ("sop-dl-014.damaged-packaging-at-pickup", "hi")}  # fmt: skip


def person(db: TenantSession, login: str) -> Principal:
    """A fictional member of staff, as the services see them inside a client."""
    client = db.tenant_id
    with tenant_scope(db, SWIFT_TENANT):
        user = identity_repo.user_by_login(db, login)
        assert user is not None
    return as_principal(user, SWIFT_TENANT, client)


def as_principal(user: User, home: str, client: str) -> Principal:
    return Principal(
        user_id=user.id,
        actor_ref=str(user.actor_ref),
        display_name=user.display_name,
        home_tenant=home,
        tenant_id=client,
        session_id=uuid.uuid4(),
        roles=tuple(user.roles),
        caps=capabilities(user.roles),
        authenticated_at=utcnow(),
        synthetic=True,
    )


def load(db: TenantSession) -> int:
    """Add the guides of the organisation this session is in, unless it already has documents."""
    documents = DOCUMENTS.get(db.tenant_id, ())
    if not documents or repo.sources(db):
        return 0
    people = {n: person(db, n) for n in ("designer", "sme", "hazard")}
    return sum(_load(db, people, d) for d in documents)


def _load(db: TenantSession, people: dict[str, Principal], document: Document) -> int:
    author = people["designer"]
    data = (CONTENT / document.file).read_bytes()
    digest = sha256_hex(data)
    key = f"{db.tenant_id}/files/{digest}"
    private_storage().put(key, data, "text/markdown")
    source = sources.create(
        db,
        actor_ref=author.actor_ref,
        document_key=document.key,
        language="en",
        title=document.title,
        filename=document.file,
        media_type="text/markdown",
        object_key=key,
        sha256=digest,
        size=len(data),
    )
    sources.finish(db, source.id, sources.read_file(source))
    run = extraction.request(db, author, source.id, engine="rules")
    found = extraction.begin(db, run.id)
    assert found is not None
    extraction.finish(db, run.id, extraction.compute(source, found[2], "rules"))

    states, texts = dict(document.states), _translations()
    made = 0
    for row in guides.listing(db):
        if row.latest.state != "draft" or row.latest.source_id != source.id:
            continue
        made += 1
        _advance(db, people, row.latest, states.get(row.latest.title, "draft"))
        if row.latest.state != "published":
            continue
        for language, text in texts.get(row.guide.key, {}).items():
            t = translations.create(db, row.latest, language, author.actor_ref, sample=text)
            if (row.guide.key, language) in SUBMITTED:
                translations.submit(db, author, t.id, t.row_version)
    return made


def _translations() -> dict[str, dict[str, dict[str, Any]]]:
    out: dict[str, dict[str, dict[str, Any]]] = json.loads(
        (CONTENT / "translations.json").read_text("utf-8")
    )
    return out


def _advance(
    db: TenantSession, people: dict[str, Principal], version: GuideVersion, target: str
) -> None:
    if target == "draft":
        return
    review.submit(db, people["designer"], version.id, row_version=version.row_version, minor=False)
    assert version.content_hash
    reviewers = {"in_review": (), "hazard": ("sme",), "published": ("sme", "hazard")}[target]
    for name in reviewers:
        if review.outstanding(version, repo.approvals(db, version.id)) != name:
            continue
        review.decide(
            db,
            people[name],
            version.id,
            content_hash=version.content_hash,
            approve=True,
            note="Demonstration data",
        )
    if target == "published":
        review.publish(db, people["sme"], version.id, content_hash=version.content_hash)
