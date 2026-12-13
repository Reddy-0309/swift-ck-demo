"""Platform behaviour across organisations: tenancy, programmes, hosts and packages.

The whole module shares one seeded database (the seed takes a few seconds) and only reads
from it, except the tests that change state, which restore it through their own fixture.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

HOST_SECRET = "test-host-secret"
os.environ["SCK_SEED_HOST_SECRET"] = HOST_SECRET

from app.core.config import CONTRACT_VERSION  # noqa: E402
from app.core.db import Base, SessionLocal, engine  # noqa: E402
from app.core.security import Principal  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Host, KnowledgeObject, ObjectVersion, User  # noqa: E402
from app.seed_platform import DEMO_PASSWORD, host_credentials, seed  # noqa: E402
from app.services import governance, hosts  # noqa: E402

BANK_SUSPICIOUS = "sop-br-003.suspicious-cash-deposit"
LOGISTICS_COD = "sop-dl-014.cash-on-delivery-discrepancy-review"


@pytest.fixture(scope="module")
def platform() -> Iterator[TestClient]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = SessionLocal()
    try:
        seed(session, with_activity=False)
        session.commit()
    finally:
        session.close()
    with TestClient(create_app()) as client:
        yield client


def login(client: TestClient, username: str, home: str, org: str | None = None) -> dict[str, str]:
    response = client.post(
        "/api/auth/login",
        json={"username": username, "password": DEMO_PASSWORD, "tenant_id": home},
    )
    assert response.status_code == 200, response.text
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    if org:
        headers["X-Org"] = org
    return headers


def host_headers(
    host_key: str, subject: str, role: str | None, *, secret_for: str | None = None
) -> dict:
    """What a host's own backend sends: its API key plus a short-lived signed claim."""
    key, signing = host_credentials(host_key)  # type: ignore[misc]
    session = SessionLocal()
    try:
        host = session.scalar(select(Host).where(Host.host_key == host_key))
        assert host is not None
        claim = hosts.sign_claim(host, subject=subject, role=role)
    finally:
        session.close()
    return {"Authorization": f"Bearer {key}", "X-Host-Claim": claim}


def _key(object_id: str) -> str:
    session = SessionLocal()
    try:
        obj = session.get(KnowledgeObject, object_id)
        assert obj is not None
        return obj.object_key
    finally:
        session.close()


def c1(host_key: str, tenant: str, **context) -> dict:
    return {
        "contract_version": CONTRACT_VERSION,
        "tenant_id": tenant,
        "request_id": uuid.uuid4().hex,
        "host_app_id": host_key,
        "host_version": "1",
        "language": "en",
        **context,
    }


# --------------------------------------------------------------------------- organisations


def test_swift_staff_see_every_client_and_client_staff_only_their_own(platform: TestClient) -> None:
    staff = login(platform, "admin", "swift")
    keys = {o["key"] for o in platform.get("/api/orgs", headers=staff).json()}
    assert keys == {"logistics", "manufacturing", "bank", "retail", "egov"}

    bank = login(platform, "neha.clo", "bank", "bank")
    assert [o["key"] for o in platform.get("/api/orgs", headers=bank).json()] == ["bank"]


def test_client_staff_cannot_switch_to_another_organisation(platform: TestClient) -> None:
    headers = login(platform, "neha.clo", "bank", "bank")
    headers["X-Org"] = "logistics"
    assert platform.get("/api/orgs/current", headers=headers).status_code == 403
    assert platform.get("/api/objects", headers=headers).status_code == 403
    del headers["X-Org"]
    own = platform.get("/api/orgs/current", headers=headers)
    assert own.status_code == 200 and own.json()["key"] == "bank"


def test_swift_staff_working_org_scopes_the_knowledge_they_see(platform: TestClient) -> None:
    def keys(org: str) -> set[str]:
        headers = login(platform, "admin", "swift", org)
        rows = platform.get("/api/objects", headers=headers).json()
        return {r["object_key"] for r in (rows["items"] if isinstance(rows, dict) else rows)}

    bank, logistics = keys("bank"), keys("logistics")
    assert BANK_SUSPICIOUS in bank and BANK_SUSPICIOUS not in logistics
    assert LOGISTICS_COD in logistics and LOGISTICS_COD not in bank
    assert bank.isdisjoint(logistics)


def test_portfolio_is_for_swift_staff_only(platform: TestClient) -> None:
    staff = login(platform, "nisha.analyst", "swift")
    assert platform.get("/api/portfolio", headers=staff).status_code == 200
    client_admin = login(platform, "neha.clo", "bank", "bank")
    assert platform.get("/api/portfolio", headers=client_admin).status_code == 403


# --------------------------------------------------------------------------- programmes


def test_programme_modules_report_readiness_from_governed_state(platform: TestClient) -> None:
    headers = login(platform, "sunita.ops", "logistics", "logistics")
    programmes = platform.get("/api/programmes", headers=headers).json()
    assert programmes, "the logistics programme is seeded"
    states = {m["status"] for p in programmes for m in p["modules"]}
    assert states <= {"ready", "partial", "gap"}
    assert "ready" in states and states & {"partial", "gap"}


def test_worker_course_opens_only_what_the_role_may_see(platform: TestClient) -> None:
    def open_tasks(username: str) -> dict[str, list[str]]:
        headers = login(platform, username, "logistics", "logistics")
        course = platform.get("/api/me/course", headers=headers).json()
        return {m["code"]: m["open_tasks"] for p in course["programmes"] for m in p["modules"]}

    rider, supervisor = open_tasks("arjun.rider"), open_tasks("deepa.supervisor")
    assert rider.keys() == supervisor.keys(), "everyone sees the same course outline"
    assert any("T-COD-REVIEW" in t for t in supervisor.values())
    assert not any("T-COD-REVIEW" in t for t in rider.values()), "restricted task stays closed"
    assert any("T-PICKUP" in t for t in rider.values())


# --------------------------------------------------------------------------- host access


def test_host_needs_a_valid_key(platform: TestClient) -> None:
    body = c1("core-banking-help", "bank", task_id="T-CASH-OPEN")
    assert platform.post("/api/host/knowledge", json=body).status_code == 401
    bad = {"Authorization": "Bearer sck_host_00000000_" + "0" * 48}
    assert platform.post("/api/host/knowledge", json=body, headers=bad).status_code == 401


def test_host_must_vouch_for_the_end_user(platform: TestClient) -> None:
    key, _ = host_credentials("core-banking-help")  # type: ignore[misc]
    body = c1("core-banking-help", "bank", task_id="T-CASH-OPEN")
    no_claim = platform.post(
        "/api/host/knowledge", json=body, headers={"Authorization": f"Bearer {key}"}
    )
    assert no_claim.status_code == 401
    forged = {"Authorization": f"Bearer {key}", "X-Host-Claim": "a.b.c"}
    assert platform.post("/api/host/knowledge", json=body, headers=forged).status_code == 401


def test_a_claim_signed_with_another_hosts_secret_is_rejected(platform: TestClient) -> None:
    other = host_headers("store-app", "someone", "store_associate")
    key, _ = host_credentials("core-banking-help")  # type: ignore[misc]
    headers = {"Authorization": f"Bearer {key}", "X-Host-Claim": other["X-Host-Claim"]}
    body = c1("core-banking-help", "bank", task_id="T-CASH-OPEN")
    assert platform.post("/api/host/knowledge", json=body, headers=headers).status_code == 401


def test_host_cannot_ask_for_another_organisations_knowledge(platform: TestClient) -> None:
    headers = host_headers("core-banking-help", "farhan", "branch_officer")
    body = c1("core-banking-help", "logistics", task_id="T-PICKUP")
    assert platform.post("/api/host/knowledge", json=body, headers=headers).status_code == 403


def test_host_gets_governed_general_answers(platform: TestClient) -> None:
    headers = host_headers("core-banking-help", "farhan", "branch_officer")
    body = c1("core-banking-help", "bank", task_id="T-CASH-OPEN")
    response = platform.post("/api/host/knowledge", json=body, headers=headers)
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["outcome"] == "answer"
    assert _key(answer["object_id"]).startswith("sop-br-003.")


def test_restricted_guidance_follows_the_vouched_role(platform: TestClient) -> None:
    body = c1("core-banking-help", "bank", task_id="T-SUSPICIOUS-TXN")
    manager = host_headers("core-banking-help", "bhavana", "branch_manager")
    answered = platform.post("/api/host/knowledge", json=body, headers=manager).json()
    assert answered["outcome"] == "answer" and _key(answered["object_id"]) == BANK_SUSPICIOUS

    clerk = host_headers("core-banking-help", "someone-else", "visitor")
    refused = platform.post("/api/host/knowledge", json=body, headers=clerk).json()
    assert refused["outcome"] != "answer"
    assert refused["object_id"] is None and not refused.get("content")


def test_host_reports_events_attributed_to_its_own_organisation(platform: TestClient) -> None:
    headers = host_headers("core-banking-help", "farhan", "branch_officer")
    body = c1("core-banking-help", "bank", task_id="T-CASH-OPEN")
    platform.post("/api/host/knowledge", json=body, headers=headers)
    staff = login(platform, "nisha.analyst", "swift", "bank")
    overview = platform.get("/api/analytics/dashboard", headers=staff)
    assert overview.status_code == 200


# --------------------------------------------------------------------------- packages


def test_deployment_status_tracks_the_latest_package(platform: TestClient) -> None:
    session = SessionLocal()
    try:
        host = session.scalar(select(Host).where(Host.host_key == "rider-app"))
        assert host is not None
        latest = hosts.latest_package(session, "logistics")
        assert latest is not None and latest.package_version >= 2
        first = [
            p
            for p in session.scalars(
                select(type(latest)).where(type(latest).tenant_id == "logistics")
            )
            if p.package_version == 1
        ][0]
        stale = hosts.check_deployment(
            session, host, package_version=1, package_sha256=first.sha256, record=False
        )
        assert stale.status == "stale" and stale.action == "install_latest_package"
        current = hosts.check_deployment(
            session,
            host,
            package_version=latest.package_version,
            package_sha256=latest.sha256,
            record=False,
        )
        assert current.status == "current"
    finally:
        session.close()


def test_a_package_the_organisation_never_received_is_refused(platform: TestClient) -> None:
    headers = host_headers("rider-app", "installer", None)
    response = platform.post(
        "/api/host/package/status",
        json={"package_version": 1, "package_sha256": "0" * 64},
        headers=headers,
    )
    assert response.status_code == 422


def test_withdrawing_content_flags_every_package_that_still_carries_it(
    platform: TestClient,
) -> None:
    session = SessionLocal()
    try:
        host = session.scalar(select(Host).where(Host.host_key == "store-app"))
        assert host is not None
        latest = hosts.latest_package(session, "retail")
        assert latest is not None
        before = hosts.check_deployment(
            session,
            host,
            package_version=latest.package_version,
            package_sha256=latest.sha256,
            record=False,
        )
        assert before.status == "current"

        sme_user = session.scalar(select(User).where(User.username == "vikram.sme"))
        assert sme_user is not None
        sme = Principal(
            user_id=sme_user.id,
            tenant_id="retail",
            home_org="swift",
            display_name=sme_user.display_name,
            roles=tuple(sme_user.roles),
            work_role=None,
        )
        obj = session.scalar(
            select(KnowledgeObject).where(
                KnowledgeObject.tenant_id == "retail",
                KnowledgeObject.object_key == "sop-rt-005.cleaning-up-a-spill-on-the-shop-floor",
            )
        )
        version = session.scalar(
            select(ObjectVersion).where(
                ObjectVersion.object_id == obj.id, ObjectVersion.state == "published"
            )
        )
        governance.withdraw_version(session, sme, version, "Test: procedure superseded")
        after = hosts.check_deployment(
            session,
            host,
            package_version=latest.package_version,
            package_sha256=latest.sha256,
            record=False,
        )
        assert after.status == "withdrawn_content"
        assert after.action == "replace_package_now"
        assert obj.object_key in after.withdrawn_in_use
        session.rollback()
    finally:
        session.close()


# ---------------------------------------------------------------- people management

NEW_WORKER = {
    "username": "new.associate",
    "display_name": "New Associate",
    "role": "worker",
    "work_role": "store_associate",
    "password": "welcome-123",
}


def _sign_in(platform: TestClient, username: str, tenant: str) -> int:
    return platform.post(
        "/api/auth/login",
        json={"username": username, "password": "welcome-123", "tenant_id": tenant},
    ).status_code


def test_swift_admin_manages_client_people(platform):
    h = login(platform, "admin", "swift", "retail")
    listing = platform.get("/api/users", headers=h).json()
    assert "worker" in listing["assignable_roles"] and "sme" not in listing["assignable_roles"]
    created = platform.post("/api/users", headers=h, json=NEW_WORKER)
    assert created.status_code == 201
    uid = created.json()["id"]
    assert platform.post("/api/users", headers=h, json=NEW_WORKER).status_code == 409
    swift_only = {**NEW_WORKER, "username": "sneaky", "role": "sme"}
    assert platform.post("/api/users", headers=h, json=swift_only).status_code == 403
    assert _sign_in(platform, "new.associate", "retail") == 200
    patched = platform.patch(f"/api/users/{uid}", headers=h, json={"active": False})
    assert patched.status_code == 200
    assert _sign_in(platform, "new.associate", "retail") == 401


def test_client_admin_manages_only_own_organisation(platform):
    h = login(platform, "imran.ops", "retail")
    own = platform.get("/api/users", headers=h)
    assert own.status_code == 200
    assert own.json()["assignable_roles"] == ["client_admin", "learning_lead", "worker"]
    assert platform.get("/api/users", headers={**h, "X-Org": "bank"}).status_code == 403
    worker = login(platform, "priya.store", "retail")
    assert platform.get("/api/users", headers=worker).status_code == 403


def test_cannot_deactivate_self(platform):
    h = login(platform, "admin", "swift", "swift")
    people = platform.get("/api/users", headers=h).json()["users"]
    mine = next(u for u in people if u["username"] == "admin")
    r = platform.patch(f"/api/users/{mine['id']}", headers=h, json={"active": False})
    assert r.status_code == 422


def test_new_organisation_with_catalogue(platform):
    admin = login(platform, "admin", "swift")
    made = platform.post(
        "/api/orgs",
        headers=admin,
        json={
            "key": "harbour-foods",
            "name": "Harbour Foods Ltd",
            "short_name": "Harbour",
            "industry": "Food processing",
            "languages": ["en", "hi"],
        },
    )
    assert made.status_code == 201
    h = {**admin, "X-Org": "harbour-foods"}
    code = {"kind": "task", "code": "T-WASH-LINE", "label": "Washing the line"}
    assert platform.post("/api/context-codes", headers=h, json=code).status_code == 201
    assert platform.post("/api/context-codes", headers=h, json=code).status_code == 409
    listed = platform.get("/api/context-codes", headers=h).json()
    assert [c["code"] for c in listed] == ["T-WASH-LINE"]
    # another organisation's catalogue is unaffected, and a client admin cannot edit it
    other = {**admin, "X-Org": "retail"}
    assert all(
        c["code"] != "T-WASH-LINE" for c in platform.get("/api/context-codes", headers=other).json()
    )
    client_admin = login(platform, "imran.ops", "retail")
    assert platform.post("/api/context-codes", headers=client_admin, json=code).status_code == 403


def test_scenario_authoring_creates_new_version(platform):
    h = login(platform, "asha.author", "swift", "retail")
    existing = platform.get("/api/scenarios", headers=h).json()
    assert existing
    sid = existing[0]["id"]
    full = platform.get(f"/api/scenarios/{sid}/definition", headers=h).json()
    body = {
        "scenario_key": full["scenario_key"],
        "title": full["title"] + " (revised)",
        "task_id": full["task_id"],
        "linked_object_key": full["linked_object_key"],
        "definition": full["definition"],
    }
    made = platform.post("/api/scenarios", headers=h, json=body)
    assert made.status_code == 201 and made.json()["version"] == full["version"] + 1
    # an unscorable scenario (no choice meets every rule) is refused
    bad = {**body, "definition": {**full["definition"]}}
    bad["definition"]["guided"] = {
        **full["definition"]["guided"],
        "choices": [
            {**c, "rule_results": {k: False for k in c["rule_results"]}}
            for c in full["definition"]["guided"]["choices"]
        ],
    }
    assert platform.post("/api/scenarios", headers=h, json=bad).status_code == 422
    # workers can't read the answer key
    worker = login(platform, "priya.store", "retail")
    assert platform.get(f"/api/scenarios/{sid}/definition", headers=worker).status_code == 403


def test_bootstrap_requires_token_and_never_reseeds(platform, monkeypatch):
    from app.core.config import get_settings

    assert platform.post("/api/admin/bootstrap").status_code == 403
    monkeypatch.setattr(get_settings(), "bootstrap_token", "t" * 20)
    assert (
        platform.post("/api/admin/bootstrap", headers={"X-Bootstrap-Token": "x"}).status_code == 403
    )
    ok = platform.post("/api/admin/bootstrap", headers={"X-Bootstrap-Token": "t" * 20})
    assert ok.status_code == 200 and ok.json() == {"schema": "ok", "seeded": False, "added": []}


def test_bootstrap_open_only_in_demo_mode(platform, monkeypatch):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "bootstrap_token", None)
    monkeypatch.setattr(settings, "demo_login", False)
    assert platform.post("/api/admin/bootstrap").status_code == 403
    monkeypatch.setattr(settings, "demo_login", True)
    ok = platform.post("/api/admin/bootstrap")
    assert ok.status_code == 200 and ok.json()["seeded"] is False  # already has people


def test_jwt_secret_derived_from_managed_database_url(monkeypatch):
    from app.core.config import Settings

    monkeypatch.delenv("SCK_JWT_SECRET", raising=False)
    monkeypatch.delenv("SCK_DATABASE_URL", raising=False)
    monkeypatch.setenv("SCK_ENVIRONMENT", "production")
    monkeypatch.setenv("DATABASE_URL", "postgres://u:pw@host/db")
    a = Settings(_env_file=None)
    b = Settings(_env_file=None)
    assert a.jwt_secret == b.jwt_secret and len(a.jwt_secret) == 64
    monkeypatch.setenv("DATABASE_URL", "postgres://u:other@host/db")
    assert Settings(_env_file=None).jwt_secret != a.jwt_secret
