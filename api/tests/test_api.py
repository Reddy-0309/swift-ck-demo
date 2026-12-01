"""HTTP-level checks: authentication, authorisation, contracts and an end-to-end flow."""

from __future__ import annotations

import uuid

from app.core.config import CONTRACT_VERSION
from app.schemas.contracts import C2KnowledgeResponse, Outcome
from tests.conftest import login


def _c1(**extra) -> dict:
    body = {
        "contract_version": CONTRACT_VERSION,
        "tenant_id": "logistics",
        "request_id": uuid.uuid4().hex,
        "language": "en",
        "host_app_id": "api-test",
        "host_version": "1",
    }
    body.update(extra)
    return body


def test_health_and_contracts_are_public(client):
    assert client.get("/api/health").json()["status"] == "ok"
    schemas = client.get("/api/contracts").json()["schemas"]
    assert set(schemas) == {
        "C1ContextRequest",
        "C2KnowledgeResponse",
        "C3ContentVersionReference",
        "C4MediaReference",
        "C5AnalyticsEvent",
    }


def test_authentication_is_required(client):
    assert client.get("/api/sources").status_code == 401
    assert client.get("/api/sources", headers={"Authorization": "Bearer nope"}).status_code == 401
    bad = client.post(
        "/api/auth/login",
        json={"username": "arjun.rider", "password": "wrong", "tenant_id": "logistics"},
    )
    assert bad.status_code == 401


def test_capabilities_are_enforced(client):
    rider = login(client, "arjun.rider")
    assert client.get("/api/analytics/dashboard", headers=rider).status_code == 403
    assert client.post("/api/packages", headers=rider).status_code == 403
    files = {"file": ("x.md", b"# T\n1. Step", "text/markdown")}
    response = client.post(
        "/api/sources", headers=rider, files=files, data={"rights_cleared": "true"}
    )
    assert response.status_code == 403


def test_resolve_contract_outcomes_over_http(client):
    rider = login(client, "arjun.rider")
    answer = client.post("/api/knowledge/resolve", headers=rider, json=_c1(task_id="T-PICKUP"))
    assert answer.status_code == 200
    parsed = C2KnowledgeResponse.model_validate(answer.json())
    assert parsed.outcome is Outcome.ANSWER and parsed.contract_version == CONTRACT_VERSION

    refused = client.post(
        "/api/knowledge/resolve", headers=rider, json=_c1(task_id="T-COD-REVIEW")
    ).json()
    assert refused["outcome"] == "not_permitted" and refused["object_id"] is None
    assert refused["content"] is None

    bad_version = client.post(
        "/api/knowledge/resolve", headers=rider, json=_c1(task_id="T-PICKUP", contract_version="9")
    )
    assert bad_version.status_code == 400
    assert bad_version.json()["error"]["code"] == "unsupported_contract_version"

    # The role comes only from the signed token; extra body fields are rejected.
    spoof = client.post(
        "/api/knowledge/resolve",
        headers=rider,
        json=_c1(task_id="T-COD-REVIEW", role="hub_supervisor"),
    )
    assert spoof.status_code == 422


def test_end_to_end_author_review_publish_ask(client):
    author, sme = login(client, "asha.author"), login(client, "vikram.sme")
    rider = login(client, "arjun.rider")
    sop = (
        b"Document ID: SOP-E2E\nTask ID: T-E2E\nRoles: delivery_associate\n"
        b"# Locker drop-off\n1. Open locker L-12 with the one-time code.\n"
        b"2. Place the parcel inside and close the door.\n"
        b"Warning: Never force a locker door.\n"
    )
    upload = client.post(
        "/api/sources",
        headers=author,
        files={"file": ("e2e.md", sop, "text/markdown")},
        data={"rights_cleared": "true", "rights_note": "synthetic"},
    )
    assert upload.status_code == 201, upload.text
    source_id = upload.json()["id"]
    extracted = client.post(f"/api/sources/{source_id}/extract", headers=author, json={}).json()
    assert extracted["error"] is None and len(extracted["drafts"]) == 1
    version_id = extracted["drafts"][0]["id"]

    assert client.post(f"/api/versions/{version_id}/submit", headers=author).status_code == 200
    self_approve = client.post(
        f"/api/versions/{version_id}/publish",
        headers=author,
        json={"risk_class": "HIGH", "distribution_class": "general"},
    )
    assert self_approve.status_code == 403
    published = client.post(
        f"/api/versions/{version_id}/publish",
        headers=sme,
        json={"risk_class": "HIGH", "distribution_class": "general"},
    )
    assert published.status_code == 200 and published.json()["state"] == "published"

    answer = client.post("/api/knowledge/resolve", headers=rider, json=_c1(task_id="T-E2E")).json()
    assert answer["outcome"] == "answer" and answer["risk_class"] == "HIGH"
    assert answer["content"][2] == {
        "id": answer["content"][2]["id"],
        "type": "warning",
        "order": 2,
        "text": "Never force a locker door.",
    }

    audit = client.get(f"/api/versions/{version_id}/audit", headers=sme).json()
    assert [a["action"] for a in audit][:3] == [
        "version.drafted",
        "version.submitted",
        "version.published",
    ]

    withdrawn = client.post(
        f"/api/versions/{version_id}/withdraw", headers=sme, json={"reason": "test"}
    )
    assert withdrawn.status_code == 200
    after = client.post("/api/knowledge/resolve", headers=rider, json=_c1(task_id="T-E2E")).json()
    assert after["outcome"] == "abstain"


def test_package_download_and_dashboard_over_http(client):
    sme = login(client, "vikram.sme")
    created = client.post("/api/packages", headers=sme)
    assert created.status_code == 201
    download = client.get(created.json()["download_uri"], headers=sme)
    assert download.status_code == 200 and download.content[:2] == b"PK"
    board = client.get("/api/analytics/dashboard", headers=sme).json()
    assert board["reconciliation"]["all_match"] is True


def test_media_file_access(client):
    sme, rider = login(client, "vikram.sme"), login(client, "arjun.rider")
    answer = client.post(
        "/api/knowledge/resolve", headers=rider, json=_c1(task_id="T-PICKUP")
    ).json()
    uri = answer["media_refs"][0]["rendition_uri"]
    assert client.get(uri, headers=rider).status_code == 200
    versions = client.get("/api/versions?state=published", headers=sme).json()
    cod = next(
        v for v in versions if v["object_key"].endswith("cash-on-delivery-discrepancy-review")
    )
    assert cod["distribution_class"] == "restricted"


def test_unknown_api_route_is_404(client):
    assert client.get("/api/does-not-exist").status_code == 404
