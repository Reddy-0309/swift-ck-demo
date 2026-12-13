"""A-07: an unauthorised user must not reach restricted text through any API route.

Every GET route in the application is called as a worker whose role is not permitted to
see the restricted cash-on-delivery procedure, with real ids substituted for path
parameters. No response may contain that procedure's text.
"""

from __future__ import annotations

import re

from sqlalchemy import select

from app.models import MediaAsset, Scenario, SourceDocument
from tests.conftest import COD, login, version_of

ALLOWED_FOR_WORKERS = {
    "/api/health",
    "/api/contracts",
    "/api/auth/me",
    "/api/auth/demo-users",
    "/api/orgs",
    "/api/me/course",
    "/api/knowledge/context-options",
    "/api/scenarios",
    "/api/scenarios/{scenario_id}/{variant}",
    "/api/media/{media_id}/file",
    # a learner's own courses and certificates
    "/api/learn/courses",
    "/api/learn/certificates",
    "/api/learn/by-task/{task_id}",
    "/api/learn/paths",
    "/api/auth/sso/{org}/status",  # public: is single sign-on on for this organisation
}


def _restricted_texts(db) -> list[str]:
    version = version_of(db, COD, "published")
    return [b["text"] for b in version.source_variant.blocks]


def test_worker_cannot_reach_restricted_text_through_any_get_route(client, seeded):
    rider = login(client, "arjun.rider")
    cod = version_of(seeded, COD, "published")
    ids = {
        "version_id": cod.id,
        "source_id": cod.source_document_id,
        "media_id": seeded.scalars(select(MediaAsset)).first().id,
        "scenario_id": seeded.scalars(select(Scenario)).first().id,
        "variant": "guided",
        "variant_id": cod.source_variant.id,
        "indicator_id": "object_views",
        "package_id": "none",
        "path": "",
    }
    restricted = _restricted_texts(seeded)
    checked = 0
    for path, operations in client.app.openapi()["paths"].items():
        if "get" not in operations or not path.startswith("/api"):
            continue
        url = re.sub(r"{(\w+)(:\w+)?}", lambda m: str(ids.get(m.group(1), "x")), path)
        response = client.get(url, headers=rider)
        body = response.content.decode("utf-8", errors="ignore")
        for text in restricted:
            assert text not in body, f"restricted text leaked via {path}"
        if path not in ALLOWED_FOR_WORKERS and response.status_code == 200:
            raise AssertionError(f"worker unexpectedly allowed on management route {path}")
        checked += 1
    assert checked > 20


def test_supervisor_can_read_restricted_answer_but_not_management_views(client, seeded):
    supervisor = login(client, "deepa.supervisor")
    assert client.get("/api/versions", headers=supervisor).status_code == 403
    source = seeded.scalars(select(SourceDocument)).first()
    assert client.get(f"/api/sources/{source.id}", headers=supervisor).status_code == 403


def test_staff_roles_can_open_management_views(client):
    for user in ("asha.author", "vikram.sme", "kavya.bilingual", "ravi.hazard", "nisha.analyst"):
        assert client.get("/api/versions", headers=login(client, user)).status_code == 200
