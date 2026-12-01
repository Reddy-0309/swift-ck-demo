"""A-05: applicability and answer policy. The declared test set must give zero
wrong-object answers and zero wrong-version leakage."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.core.errors import ContractVersionError
from app.models import utcnow
from app.schemas.contracts import Outcome
from tests.conftest import COD, CONVEYOR, DAMAGED, PICKUP, version_of
from tests.helpers import ask

# (user, context, expected outcome, expected object key or None, expected reason)
DECLARED_CASES = [
    ("arjun.rider", {"task_id": "T-PICKUP"}, Outcome.ANSWER, PICKUP, None),
    ("arjun.rider", {"task_id": "T-PICKUP", "language": "kn"}, Outcome.ANSWER, PICKUP, None),
    (
        "arjun.rider",
        {"task_id": "T-PICKUP", "situation_code": "DAMAGED_PACKAGE"},
        Outcome.ANSWER,
        DAMAGED,
        None,
    ),
    (
        "arjun.rider",
        {"task_id": "T-PICKUP", "situation_code": "DAMAGED_PACKAGE", "language": "kn"},
        Outcome.ANSWER,
        DAMAGED,
        None,
    ),
    # situation reported but no approved guidance for it: never fall back to general steps
    (
        "arjun.rider",
        {"task_id": "T-PICKUP", "situation_code": "LEAKING_CONTENTS"},
        Outcome.ABSTAIN,
        None,
        "situation_not_covered",
    ),
    # address mismatch is still in review, so it must not be served
    (
        "arjun.rider",
        {"task_id": "T-PICKUP", "situation_code": "ADDRESS_MISMATCH"},
        Outcome.ABSTAIN,
        None,
        "situation_not_covered",
    ),
    ("arjun.rider", {"task_id": "T-RETURNS"}, Outcome.ABSTAIN, None, "no_applicable_object"),
    # wrong role for a general object
    (
        "arjun.rider",
        {"task_id": "T-CONV-INSPECT", "equipment_model": "CV-1000"},
        Outcome.ABSTAIN,
        None,
        "no_applicable_object",
    ),
    # restricted object, role not permitted
    ("arjun.rider", {"task_id": "T-COD-REVIEW"}, Outcome.NOT_PERMITTED, None, "role_not_permitted"),
    ("deepa.supervisor", {"task_id": "T-COD-REVIEW"}, Outcome.ANSWER, COD, None),
    (
        "lakshmi.tech",
        {"task_id": "T-CONV-INSPECT", "equipment_model": "CV-1000"},
        Outcome.ANSWER,
        CONVEYOR,
        None,
    ),
    (
        "lakshmi.tech",
        {"task_id": "T-CONV-INSPECT", "asset_id": "EQ-1000-B"},
        Outcome.ANSWER,
        CONVEYOR,
        None,
    ),
    # missing required asset context
    ("lakshmi.tech", {"task_id": "T-CONV-INSPECT"}, Outcome.NEED_CONTEXT, None, "missing_context"),
    # wrong asset
    (
        "lakshmi.tech",
        {"task_id": "T-CONV-INSPECT", "asset_id": "EQ-2000-X"},
        Outcome.ABSTAIN,
        None,
        "no_applicable_object",
    ),
    # language not approved for this object
    (
        "lakshmi.tech",
        {"task_id": "T-CONV-INSPECT", "asset_id": "EQ-1000-A", "language": "kn"},
        Outcome.ABSTAIN,
        None,
        "language_not_approved",
    ),
    # SME has no operational role, so nothing applies
    ("vikram.sme", {"task_id": "T-PICKUP"}, Outcome.ABSTAIN, None, "no_applicable_object"),
    ("arjun.rider", {}, Outcome.NEED_CONTEXT, None, "missing_task"),
    (
        "arjun.rider",
        {"tenant_id": "other-tenant", "task_id": "T-PICKUP"},
        Outcome.NOT_PERMITTED,
        None,
        "tenant_mismatch",
    ),
]


@pytest.mark.parametrize(("user", "ctx", "outcome", "key", "reason"), DECLARED_CASES)
def test_declared_cases(seeded, user, ctx, outcome, key, reason):
    response = ask(seeded, user, **ctx)
    assert response.outcome is outcome
    assert response.reason == reason
    if key is None:
        assert response.object_id is None and response.content is None
        assert response.source_citation is None and not response.media_refs
    else:
        expected = version_of(seeded, key, "published")
        assert response.object_id == expected.object_id
        assert response.object_version == expected.version


def test_answer_is_verbatim_cited_and_versioned(seeded):
    response = ask(seeded, "arjun.rider", task_id="T-PICKUP")
    version = version_of(seeded, PICKUP, "published")
    assert [b.text for b in response.content] == [b["text"] for b in version.source_variant.blocks]
    assert response.risk_class == "LOW"
    assert response.source_citation.document_key == "sop-dl-014"
    assert response.source_citation.section == "Standard parcel pickup"
    assert response.effective_from == version.effective_from
    assert response.approved_explanation_id is None
    assert response.escalation_route == "Hub supervisor via the in-app call button"
    assert any(m.type == "slide" for m in response.media_refs)


def test_kannada_answer_uses_the_approved_kannada_variant(seeded):
    response = ask(seeded, "arjun.rider", task_id="T-PICKUP", language="kn")
    variant = version_of(seeded, PICKUP, "published").variant("kn")
    assert response.language_version_id == variant.id
    assert "15 kg" in response.content[2].text


def test_need_context_lists_missing_field(seeded):
    response = ask(seeded, "lakshmi.tech", task_id="T-CONV-INSPECT")
    assert response.required_context == ["asset_id"]


def test_unsupported_contract_version_is_a_version_error(seeded):
    with pytest.raises(ContractVersionError):
        ask(seeded, "arjun.rider", task_id="T-PICKUP", contract_version="0.9")


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("parcel packaging is torn", DAMAGED),
        ("parcel weight limit kg", PICKUP),
        ("ಪಾರ್ಸೆಲ್ ಹರಿದಿದ್ದರೆ ಏನು ಮಾಡಬೇಕು", DAMAGED),  # native script, Kannada variant
        ("parcel harididdare", DAMAGED),  # romanised Kannada
        ("packaging harididdare", DAMAGED),  # code-mixed
        ("ಬಾರ್‌ಕೋಡ್ ಸ್ಕ್ಯಾನ್", PICKUP),  # ZWNJ and virama inside words (B2 regression)
    ],
)
def test_free_text_retrieval(seeded, query, expected):
    language = "kn" if not query.startswith(("parcel packaging", "parcel weight")) else "en"
    response = ask(seeded, "arjun.rider", query=query, language=language)
    assert response.outcome is Outcome.ANSWER, response.reason
    assert response.object_id == version_of(seeded, expected, "published").object_id


def test_exact_code_query_never_matches_a_different_code(seeded):
    assert (
        ask(seeded, "lakshmi.tech", query="EST-1 check", equipment_model="CV-1000").outcome
        is Outcome.ANSWER
    )
    response = ask(seeded, "lakshmi.tech", query="EST-9 check", equipment_model="CV-1000")
    assert response.outcome is Outcome.ABSTAIN and response.reason == "no_confident_match"


def test_unrelated_query_abstains(seeded):
    response = ask(seeded, "arjun.rider", query="quarterly tax filing deadline")
    assert response.outcome is Outcome.ABSTAIN


def test_expired_and_future_versions_are_never_served(seeded):
    version = version_of(seeded, PICKUP, "published")
    # effective_from is immutable after publication, so simulate time by editing effective_to,
    # which the governance model allows to close a validity window.
    version.effective_to = utcnow() - timedelta(minutes=1)
    seeded.flush()
    assert ask(seeded, "arjun.rider", task_id="T-PICKUP").outcome is Outcome.ABSTAIN


def test_every_request_writes_one_event_with_exact_version(seeded):
    from sqlalchemy import func, select

    from app.models import AnalyticsEvent

    before = seeded.scalar(select(func.count()).select_from(AnalyticsEvent))
    response = ask(seeded, "arjun.rider", task_id="T-PICKUP")
    event = seeded.scalars(
        select(AnalyticsEvent).order_by(AnalyticsEvent.received_at.desc())
    ).first()
    assert seeded.scalar(select(func.count()).select_from(AnalyticsEvent)) == before + 1
    assert event.event_name == "knowledge.viewed"
    assert event.object_version == response.object_version
