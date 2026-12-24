from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DB, CurrentUser, needs
from app.core.capabilities import Cap
from app.core.db import TenantSession
from app.core.principal import Principal
from app.schemas import knowledge as s
from app.schemas.contracts import C3VersionReference
from app.services.knowledge import guides, impact, review, translations, view

router = APIRouter(prefix="/api", tags=["guides"])
READ = needs(Cap.KNOWLEDGE_READ)
EDIT = needs(Cap.DRAFT_EDIT)
REVIEW = needs(Cap.VERSION_REVIEW)


def _version(db: TenantSession, who: Principal, version_id: uuid.UUID) -> s.VersionOut:
    db.flush()
    db.expire_all()
    x = view.version(db, who, version_id)
    v = x.version
    names = x.names
    return s.VersionOut.model_validate(
        s.fields(s.VersionOut, v)
        | {
            "guide_key": x.guide.key,
            "source_changed": x.guide.source_changed,
            "source_label": f"{x.source.document_key}, revision {x.source.revision}"
            if x.source
            else None,
            "newer_source_id": x.newer_source.id if x.newer_source else None,
            "blocks": [
                s.fields(s.BlockOut, b) | {"differs": list(x.differs.get(b.key, ()))}
                for b in x.blocks
            ],
            "problems": [{"code": p.code, "block_key": p.block_key} for p in x.problems],
            "not_minor": x.not_minor,
            "decisions": [
                s.fields(s.DecisionOut, a) | {"name": names.get(a.actor_ref)} for a in x.approvals
            ],
            "comments": [
                s.fields(s.CommentOut, c) | {"name": names.get(c.actor_ref)} for c in x.comments
            ],
            "translations": [s.TranslationRef.model_validate(t) for t in x.translations],
            "editors": [names[r] for r in v.editor_refs if r in names],
            "published_by": names.get(v.published_by_ref or ""),
            "next_role": x.next_role,
            "actions": x.actions,
        }
    )


def _translation(db: TenantSession, who: Principal, translation_id: uuid.UUID) -> s.TranslationOut:
    db.flush()
    db.expire_all()
    x = view.translation(db, who, translation_id)
    names = x.names
    return s.TranslationOut.model_validate(
        s.fields(s.TranslationOut, x.translation)
        | {
            "guide_id": x.guide.id,
            "guide_key": x.guide.key,
            "version": s.VersionRef.model_validate(x.version),
            "source_escalation_route": x.version.escalation_route,
            "blocks": [
                {
                    "key": b.key,
                    "type": b.type,
                    "source": b.text,
                    "text": x.text[b.key].text if b.key in x.text else "",
                }
                for b in x.blocks
            ],
            "problems": [s.ProblemOut.model_validate(vars(p)) for p in x.problems],
            "decisions": [
                s.fields(s.DecisionOut, a) | {"name": names.get(a.actor_ref)} for a in x.approvals
            ],
            "comments": [
                s.fields(s.CommentOut, c) | {"name": names.get(c.actor_ref)} for c in x.comments
            ],
            "translators": [names[r] for r in x.translation.translator_refs if r in names],
            "actions": x.actions,
        }
    )


# ---------------------------------------------------------------------------- guides


@router.get("/guides", dependencies=READ)
def list_guides(db: DB) -> list[s.GuideRow]:
    return [
        s.GuideRow.model_validate(
            s.fields(s.GuideRow, x.guide)
            | {
                "latest": s.VersionRef.model_validate(x.latest),
                "published": s.VersionRef.model_validate(x.published) if x.published else None,
                "languages": x.languages,
            }
        )
        for x in guides.listing(db)
    ]


@router.post("/guides", status_code=201, dependencies=EDIT)
def create_guide(body: s.GuideNew, who: CurrentUser, db: DB) -> s.VersionOut:
    return _version(db, who, guides.create(db, who, **body.model_dump()).id)


@router.get("/reviews", dependencies=READ)
def my_reviews(who: CurrentUser, db: DB) -> list[s.TaskOut]:
    return [
        s.TaskOut(
            kind=t.kind,
            guide_key=t.guide.key,
            title=t.version.title,
            risk=t.version.risk,
            language=t.translation.language if t.translation else t.version.language,
            version_id=t.version.id,
            number=t.version.number,
            translation_id=t.translation.id if t.translation else None,
            since=(t.translation or t.version).updated_at,
        )
        for t in review.waiting(db, who)
    ]


@router.get("/guides/{guide_id}", dependencies=READ)
def get_guide(guide_id: uuid.UUID, db: DB) -> s.GuideOut:
    guide, versions = guides.history(db, guide_id)
    return s.GuideOut.model_validate(s.fields(s.GuideOut, guide) | {"versions": list(versions)})


@router.post("/guides/{guide_id}/versions", status_code=201, dependencies=EDIT)
def new_version(guide_id: uuid.UUID, who: CurrentUser, db: DB) -> s.VersionOut:
    return _version(db, who, guides.new_version(db, who, guide_id).id)


@router.post("/guides/{guide_id}/source-checked", status_code=204, dependencies=REVIEW)
def confirm_source(guide_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    guides.confirm_source(db, who, guide_id)


# ---------------------------------------------------------------------------- versions


@router.get("/versions/{version_id}", dependencies=READ)
def get_version(version_id: uuid.UUID, who: CurrentUser, db: DB) -> s.VersionOut:
    return _version(db, who, version_id)


@router.put("/versions/{version_id}", dependencies=EDIT)
def save_draft(version_id: uuid.UUID, body: s.DraftIn, who: CurrentUser, db: DB) -> s.VersionOut:
    values = body.model_dump(exclude={"row_version", "blocks"})
    blocks = [
        guides.BlockEdit(
            b.key,
            b.type,
            b.text.strip(),
            guides.Citation(**b.cite.model_dump()) if b.cite else None,
            (b.uncited_reason or "").strip() or None,
        )
        for b in body.blocks
    ]
    guides.save(db, who, version_id, row_version=body.row_version, fields=values, blocks=blocks)
    return _version(db, who, version_id)


@router.delete("/versions/{version_id}", status_code=204, dependencies=EDIT)
def discard_draft(version_id: uuid.UUID, row_version: int, who: CurrentUser, db: DB) -> None:
    guides.discard(db, who, version_id, row_version)


@router.post("/versions/{version_id}/risk", dependencies=needs(Cap.DRAFT_EDIT, Cap.VERSION_REVIEW))
def set_risk(version_id: uuid.UUID, body: s.RiskIn, who: CurrentUser, db: DB) -> s.VersionOut:
    guides.set_risk(db, who, version_id, **body.model_dump())
    return _version(db, who, version_id)


@router.post("/versions/{version_id}/submit", dependencies=EDIT)
def submit(version_id: uuid.UUID, body: s.SubmitIn, who: CurrentUser, db: DB) -> s.VersionOut:
    review.submit(db, who, version_id, row_version=body.row_version, minor=body.minor)
    return _version(db, who, version_id)


@router.post("/versions/{version_id}/recall", dependencies=EDIT)
def recall(version_id: uuid.UUID, who: CurrentUser, db: DB) -> s.VersionOut:
    review.recall(db, who, version_id)
    return _version(db, who, version_id)


@router.post(
    "/versions/{version_id}/decision",
    dependencies=needs(Cap.VERSION_REVIEW, Cap.HAZARD_CHECK),
)
def decide(version_id: uuid.UUID, body: s.DecisionIn, who: CurrentUser, db: DB) -> s.VersionOut:
    review.decide(db, who, version_id, **body.model_dump())
    return _version(db, who, version_id)


@router.post("/versions/{version_id}/publish", dependencies=REVIEW)
def publish(version_id: uuid.UUID, body: s.PublishIn, who: CurrentUser, db: DB) -> s.VersionOut:
    review.publish(db, who, version_id, **body.model_dump())
    return _version(db, who, version_id)


@router.post("/versions/{version_id}/suspend", dependencies=REVIEW)
def suspend(version_id: uuid.UUID, body: s.StopIn, who: CurrentUser, db: DB) -> s.VersionOut:
    review.suspend(db, who, version_id, body.reason)
    return _version(db, who, version_id)


@router.post("/versions/{version_id}/resume", dependencies=REVIEW)
def resume(version_id: uuid.UUID, who: CurrentUser, db: DB) -> s.VersionOut:
    review.resume(db, who, version_id)
    return _version(db, who, version_id)


@router.post("/versions/{version_id}/withdraw", dependencies=REVIEW)
def withdraw(version_id: uuid.UUID, body: s.StopIn, who: CurrentUser, db: DB) -> s.VersionOut:
    review.withdraw(db, who, version_id, body.reason)
    return _version(db, who, version_id)


@router.get("/versions/{version_id}/impact", dependencies=READ)
def get_impact(version_id: uuid.UUID, who: CurrentUser, db: DB) -> s.ImpactOut:
    return s.ImpactOut.model_validate(impact.of(db, who, version_id))


@router.get("/versions/{version_id}/reference", dependencies=READ)
def get_reference(version_id: uuid.UUID, db: DB) -> C3VersionReference:
    return view.reference(db, version_id)


@router.post("/versions/{version_id}/comments", status_code=204, dependencies=READ)
def add_comment(version_id: uuid.UUID, body: s.CommentIn, who: CurrentUser, db: DB) -> None:
    guides.comment(db, who, version_id, **body.model_dump())


@router.post("/comments/{comment_id}/resolve", status_code=204, dependencies=READ)
def resolve_comment(comment_id: uuid.UUID, who: CurrentUser, db: DB) -> None:
    guides.resolve_comment(db, who, comment_id)


# ---------------------------------------------------------------------------- translations


@router.post(
    "/versions/{version_id}/translations", status_code=201, dependencies=needs(Cap.LANGUAGE_DRAFT)
)
def start_translation(
    version_id: uuid.UUID, body: s.TranslationNew, who: CurrentUser, db: DB
) -> s.TranslationOut:
    return _translation(db, who, translations.start(db, who, version_id, body.language).id)


@router.get("/translations/{translation_id}", dependencies=READ)
def get_translation(translation_id: uuid.UUID, who: CurrentUser, db: DB) -> s.TranslationOut:
    return _translation(db, who, translation_id)


@router.put("/translations/{translation_id}", dependencies=needs(Cap.LANGUAGE_DRAFT))
def save_translation(
    translation_id: uuid.UUID, body: s.TranslationIn, who: CurrentUser, db: DB
) -> s.TranslationOut:
    translations.save(
        db,
        who,
        translation_id,
        row_version=body.row_version,
        title=body.title.strip(),
        escalation_route=(body.escalation_route or "").strip() or None,
        text={k: v.strip() for k, v in body.blocks.items()},
    )
    return _translation(db, who, translation_id)


@router.post("/translations/{translation_id}/submit", dependencies=needs(Cap.LANGUAGE_DRAFT))
def submit_translation(
    translation_id: uuid.UUID, body: s.Versioned, who: CurrentUser, db: DB
) -> s.TranslationOut:
    translations.submit(db, who, translation_id, body.row_version)
    return _translation(db, who, translation_id)


@router.post("/translations/{translation_id}/recall", dependencies=needs(Cap.LANGUAGE_DRAFT))
def recall_translation(translation_id: uuid.UUID, who: CurrentUser, db: DB) -> s.TranslationOut:
    translations.recall(db, who, translation_id)
    return _translation(db, who, translation_id)


@router.post(
    "/translations/{translation_id}/decision",
    dependencies=needs(Cap.LANGUAGE_APPROVE, Cap.HAZARD_CHECK),
)
def decide_translation(
    translation_id: uuid.UUID, body: s.TranslationDecision, who: CurrentUser, db: DB
) -> s.TranslationOut:
    translations.decide(db, who, translation_id, **body.model_dump())
    return _translation(db, who, translation_id)


@router.post(
    "/translations/{translation_id}/withdraw",
    dependencies=needs(Cap.LANGUAGE_APPROVE, Cap.VERSION_REVIEW),
)
def withdraw_translation(
    translation_id: uuid.UUID, body: s.StopIn, who: CurrentUser, db: DB
) -> s.TranslationOut:
    translations.withdraw(db, who, translation_id, body.reason)
    return _translation(db, who, translation_id)
