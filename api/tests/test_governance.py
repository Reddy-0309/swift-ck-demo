"""A-02 to A-04: intake, provenance, draft review, publication, translation and withdrawal."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.errors import Conflict, Forbidden, InvalidState, ValidationFailed
from app.models import (
    AuditEntry,
    DistributionClass,
    ImmutableRecordError,
    MediaAsset,
    RiskClass,
    SourceStatus,
    VariantState,
    VersionState,
)
from app.schemas.contracts import Outcome
from app.seed import FIXTURES
from app.services import governance
from app.services.extraction import HeuristicExtractor
from tests.conftest import ADDRESS, CONVEYOR, DAMAGED, PICKUP, principal, version_of
from tests.helpers import ask


def test_extracted_blocks_link_to_exact_source_spans(seeded):
    version = version_of(seeded, DAMAGED, "published")
    source = version.source_document
    for block in version.source_variant.blocks:
        span = block["source_span"]
        assert source.text[span["start"] : span["end"]] == span["quote"]
        assert block["text"] in span["quote"]
        assert span["section"] == "Damaged packaging at pickup"
    types = [b["type"] for b in version.source_variant.blocks]
    assert types == ["exception", "step", "step", "step", "warning", "prohibition", "escalation"]


def test_hedged_wording_is_flagged_and_blocks_approval(seeded):
    version = version_of(seeded, ADDRESS)
    assert version.state == VersionState.IN_REVIEW
    flagged = [b for b in version.source_variant.blocks if b["uncertain"]]
    assert flagged and "as appropriate" in flagged[0]["uncertainty_note"]
    with pytest.raises(ValidationFailed, match="uncertain"):
        governance.approve_and_publish(
            seeded,
            principal(seeded, "vikram.sme"),
            version,
            risk_class=RiskClass.MEDIUM,
            distribution_class=DistributionClass.GENERAL,
        )


def test_author_cannot_approve_own_object(seeded):
    author = principal(seeded, "asha.author")
    version = version_of(seeded, ADDRESS)
    with pytest.raises(Forbidden):  # an author lacks the review capability entirely
        governance.approve_and_publish(
            seeded, author, version, risk_class=None, distribution_class=DistributionClass.GENERAL
        )


def test_sme_cannot_approve_a_draft_they_wrote(seeded):
    sme = principal(seeded, "vikram.sme")
    version = governance.create_manual_draft(
        seeded,
        sme,
        object_key="manual-test",
        title="Manual",
        language="en",
        blocks=[{"type": "step", "text": "Do the thing."}],
        applicability={"roles": ["delivery_associate"], "task_ids": ["T-X"]},
        source=None,
    )
    governance.submit_for_review(seeded, sme, version)
    with pytest.raises(Forbidden) as exc:
        governance.approve_and_publish(
            seeded,
            sme,
            version,
            risk_class=RiskClass.LOW,
            distribution_class=DistributionClass.GENERAL,
        )
    assert exc.value.code == "self_approval"


def test_unclassified_risk_is_treated_as_high(seeded):
    author, sme = principal(seeded, "asha.author"), principal(seeded, "vikram.sme")
    version = governance.create_manual_draft(
        seeded,
        author,
        object_key="unclassified",
        title="Unclassified",
        language="en",
        blocks=[{"type": "step", "text": "Step one."}],
        applicability={"roles": ["delivery_associate"], "task_ids": ["T-UNCLASSIFIED"]},
        source=None,
    )
    governance.submit_for_review(seeded, author, version)
    governance.approve_and_publish(
        seeded, sme, version, risk_class=None, distribution_class=DistributionClass.GENERAL
    )
    assert version.risk_class is None and version.effective_risk == RiskClass.HIGH
    assert ask(seeded, "arjun.rider", task_id="T-UNCLASSIFIED").risk_class == "HIGH"


def test_publication_writes_named_audit_entry(seeded):
    version = version_of(seeded, PICKUP, "published")
    entry = seeded.scalar(
        select(AuditEntry).where(
            AuditEntry.entity_id == version.id, AuditEntry.action == "version.published"
        )
    )
    assert entry is not None and entry.actor_name.startswith("Vikram")
    assert version.approver_id == principal(seeded, "vikram.sme").user_id


def test_published_content_is_immutable(seeded):
    version = version_of(seeded, PICKUP, "published")
    version.applicability = {**version.applicability, "roles": ["someone_else"]}
    with pytest.raises(ImmutableRecordError):
        seeded.flush()
    seeded.rollback()


def test_approved_variant_text_is_immutable(seeded):
    variant = version_of(seeded, PICKUP, "published").variant("kn")
    variant.blocks = [{**b, "text": "changed"} for b in variant.blocks]
    with pytest.raises(ImmutableRecordError):
        seeded.flush()
    seeded.rollback()


def test_audit_log_is_append_only(seeded):
    entry = seeded.scalars(select(AuditEntry)).first()
    entry.action = "tampered"
    with pytest.raises(ImmutableRecordError):
        seeded.flush()
    seeded.rollback()


def test_new_version_supersedes_old_and_marks_media_stale(seeded):
    sme, sme2 = principal(seeded, "vikram.sme"), principal(seeded, "meera.sme")
    v1 = version_of(seeded, PICKUP, "published")
    v2 = governance.new_version_from(seeded, sme2, v1)
    governance.submit_for_review(seeded, sme2, v2)
    governance.approve_and_publish(
        seeded, sme, v2, risk_class=RiskClass.LOW, distribution_class=DistributionClass.GENERAL
    )
    assert v1.state == VersionState.SUPERSEDED and v1.superseded_by_id == v2.id
    media = seeded.scalars(select(MediaAsset).where(MediaAsset.version_id == v1.id)).all()
    assert media and all(m.stale for m in media)
    response = ask(seeded, "arjun.rider", task_id="T-PICKUP")
    assert response.object_version == 2 and not response.media_refs
    # Kannada was approved for v1 only: v2 needs its own language approval.
    assert (
        ask(seeded, "arjun.rider", task_id="T-PICKUP", language="kn").reason
        == "language_not_approved"
    )


def test_withdrawal_blocks_answers_immediately(seeded):
    version = version_of(seeded, DAMAGED, "published")
    governance.withdraw_version(seeded, principal(seeded, "vikram.sme"), version, "Recall")
    response = ask(seeded, "arjun.rider", task_id="T-PICKUP", situation_code="DAMAGED_PACKAGE")
    assert response.outcome is Outcome.ABSTAIN
    assert all(v.state == VariantState.WITHDRAWN for v in version.variants)


def test_source_revision_suspends_dependents_until_re_review(seeded):
    author, sme = principal(seeded, "asha.author"), principal(seeded, "vikram.sme")
    old_source = version_of(seeded, PICKUP, "published").source_document
    revised = governance.upload_source(
        seeded,
        author,
        filename="sop-dl-014-parcel-pickup.md",
        data=(FIXTURES / "sop-dl-014-parcel-pickup-r2.md").read_bytes(),
        rights_cleared=True,
        rights_note="synthetic",
        synthetic=True,
    )
    assert revised.revision == 2 and old_source.status == SourceStatus.SUPERSEDED
    suspended = version_of(seeded, PICKUP)
    assert suspended.state == VersionState.SUSPENDED
    assert ask(seeded, "arjun.rider", task_id="T-PICKUP").outcome is Outcome.ABSTAIN

    report = governance.extract_drafts(seeded, author, revised, HeuristicExtractor())
    new = next(v for v in report.created_versions if v.knowledge_object.object_key == PICKUP)
    governance.submit_for_review(seeded, author, new)
    governance.approve_and_publish(
        seeded, sme, new, risk_class=RiskClass.LOW, distribution_class=DistributionClass.GENERAL
    )
    response = ask(seeded, "arjun.rider", task_id="T-PICKUP")
    assert response.object_version == new.version
    assert any("12 kg" in b.text for b in response.content)
    assert response.source_citation.revision == 2


def test_same_file_twice_is_rejected(seeded):
    with pytest.raises(Conflict):
        governance.upload_source(
            seeded,
            principal(seeded, "asha.author"),
            filename="sop-dl-014-parcel-pickup.md",
            data=(FIXTURES / "sop-dl-014-parcel-pickup.md").read_bytes(),
            rights_cleared=True,
            rights_note="",
            synthetic=True,
        )


def test_rights_must_be_cleared(seeded):
    with pytest.raises(ValidationFailed) as exc:
        governance.upload_source(
            seeded,
            principal(seeded, "asha.author"),
            filename="x.md",
            data=b"# T\n1. Step",
            rights_cleared=False,
            rights_note="",
            synthetic=False,
        )
    assert exc.value.code == "rights_not_cleared"


def test_translation_must_keep_protected_terms(seeded):
    author = principal(seeded, "asha.author")
    version = version_of(seeded, CONVEYOR, "published")
    blocks = [
        {"id": b["id"], "text": b["text"].replace("20 mm", "೨೦ ಮಿಮೀ")}
        for b in version.source_variant.blocks
    ]
    with pytest.raises(ValidationFailed) as exc:
        governance.upsert_translation(
            seeded, author, version, language="kn", title="ಪರಿಶೀಲನೆ", blocks=blocks
        )
    assert exc.value.code == "protected_terms"
    assert "20 mm" in str(exc.value.details)


def test_translation_needs_independent_bilingual_and_hazard_review(seeded):
    author, bilingual = principal(seeded, "asha.author"), principal(seeded, "kavya.bilingual")
    hazard = principal(seeded, "ravi.hazard")
    version = version_of(seeded, CONVEYOR, "published")
    blocks = [{"id": b["id"], "text": b["text"]} for b in version.source_variant.blocks]
    variant = governance.upsert_translation(
        seeded, bilingual, version, language="kn", title="ಕನ್ವೇಯರ್ ಪರಿಶೀಲನೆ", blocks=blocks
    )
    with pytest.raises(Forbidden):
        governance.bilingual_approve(seeded, bilingual, variant)  # own translation
    variant = governance.upsert_translation(
        seeded, author, version, language="kn", title="ಕನ್ವೇಯರ್ ಪರಿಶೀಲನೆ", blocks=blocks
    )
    governance.bilingual_approve(seeded, bilingual, variant)
    assert variant.state == VariantState.DRAFT  # HIGH risk: hazard check still required
    assert (
        ask(
            seeded, "lakshmi.tech", task_id="T-CONV-INSPECT", asset_id="EQ-1000-A", language="kn"
        ).reason
        == "language_not_approved"
    )
    governance.hazard_check(seeded, hazard, variant)
    assert variant.state == VariantState.APPROVED
    assert (
        ask(
            seeded, "lakshmi.tech", task_id="T-CONV-INSPECT", asset_id="EQ-1000-A", language="kn"
        ).outcome
        is Outcome.ANSWER
    )


def test_withdrawn_translation_is_no_longer_served(seeded):
    variant = version_of(seeded, PICKUP, "published").variant("kn")
    governance.withdraw_variant(seeded, principal(seeded, "vikram.sme"), variant, "wording")
    assert (
        ask(seeded, "arjun.rider", task_id="T-PICKUP", language="kn").reason
        == "language_not_approved"
    )
    assert ask(seeded, "arjun.rider", task_id="T-PICKUP").outcome is Outcome.ANSWER


def test_only_drafts_can_be_edited(seeded):
    with pytest.raises(InvalidState):
        governance.update_draft(
            seeded,
            principal(seeded, "vikram.sme"),
            version_of(seeded, PICKUP, "published"),
            title="New",
        )


def test_manual_draft_quotes_must_exist_in_source(seeded):
    source = version_of(seeded, PICKUP, "published").source_document
    with pytest.raises(ValidationFailed, match="not in source"):
        governance.create_manual_draft(
            seeded,
            principal(seeded, "asha.author"),
            object_key="manual-q",
            title="Q",
            language="en",
            blocks=[{"type": "step", "text": "Invented step", "source_quote": "Invented step"}],
            applicability={"roles": ["delivery_associate"], "task_ids": ["T-PICKUP"]},
            source=source,
        )
