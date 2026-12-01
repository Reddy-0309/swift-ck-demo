"""Contract tests for the provisional v0.1-demo contracts (design order C3 → C1/C2 → C5 → C4)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.models import DistributionClass, RiskClass
from app.schemas.contracts import (
    C2KnowledgeResponse,
    C3ContentVersionReference,
    C4MediaReference,
    Outcome,
)
from app.services import governance, packaging
from tests.conftest import PICKUP, login, principal, version_of


def test_c3_reference_reflects_lifecycle(client, seeded):
    sme = login(client, "vikram.sme")
    v1 = version_of(seeded, PICKUP, "published")
    ref = C3ContentVersionReference.model_validate(
        client.get(f"/api/versions/{v1.id}/c3", headers=sme).json()
    )
    assert ref.object_id == v1.object_id and ref.version == 1
    assert ref.approval_state == "published" and ref.approver == v1.approver_id
    assert ref.source_hash == v1.source_document.sha256
    assert ref.span and all({"start", "end", "quote"} <= set(s) for s in ref.span)
    assert ref.superseded_by is None and ref.withdrawn_at is None

    author, meera = principal(seeded, "asha.author"), principal(seeded, "meera.sme")
    v2 = governance.new_version_from(seeded, author, v1)
    governance.submit_for_review(seeded, author, v2)
    governance.approve_and_publish(
        seeded, meera, v2, risk_class=RiskClass.LOW, distribution_class=DistributionClass.GENERAL
    )
    seeded.commit()
    old = C3ContentVersionReference.model_validate(
        client.get(f"/api/versions/{v1.id}/c3", headers=sme).json()
    )
    assert old.approval_state == "superseded" and old.superseded_by == v2.id

    governance.withdraw_version(seeded, meera, v2, "test")
    seeded.commit()
    new = C3ContentVersionReference.model_validate(
        client.get(f"/api/versions/{v2.id}/c3", headers=sme).json()
    )
    assert new.approval_state == "withdrawn" and new.withdrawn_at is not None


@pytest.mark.parametrize(
    ("fields", "valid"),
    [
        ({"outcome": Outcome.ABSTAIN, "reason": "no_match"}, True),
        ({"outcome": Outcome.NOT_PERMITTED}, True),
        ({"outcome": Outcome.NEED_CONTEXT, "required_context": ["asset_id"]}, True),
        ({"outcome": Outcome.NEED_CONTEXT}, False),  # must say what is missing
        ({"outcome": Outcome.NOT_PERMITTED, "object_id": "x"}, False),  # leaks existence
        ({"outcome": Outcome.ABSTAIN, "required_context": ["asset_id"]}, False),
        ({"outcome": Outcome.ANSWER}, False),  # answer without content
    ],
)
def test_c2_field_rules_by_outcome(fields, valid):
    if valid:
        C2KnowledgeResponse(request_id="r", **fields)
    else:
        with pytest.raises(ValidationError):
            C2KnowledgeResponse(request_id="r", **fields)


def test_c4_media_references_in_package_match_versions(seeded):
    row = packaging.export_package(seeded, principal(seeded, "vikram.sme"))
    package = packaging.validate_package_bytes(packaging.storage.read_bytes(row.storage_path))
    refs = [m for o in package.objects for m in o.media]
    assert refs
    for obj in package.objects:
        for ref in obj.media:
            C4MediaReference.model_validate(ref.model_dump())
            assert ref.object_version_hash == obj.content_hash
            assert ref.approval_state == "approved" and ref.rights_license_id


def test_contract_version_is_recorded_on_every_response(client):
    rider = login(client, "arjun.rider")
    body = {
        "contract_version": "0.1-demo",
        "tenant_id": "logistics",
        "request_id": "c",
        "language": "en",
        "host_app_id": "t",
        "host_version": "1",
        "task_id": "T-RETURNS",
    }
    assert (
        client.post("/api/knowledge/resolve", headers=rider, json=body).json()["contract_version"]
        == "0.1-demo"
    )
