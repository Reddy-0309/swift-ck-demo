"""P3.5 to P3.7: host keys and claims, signed packages, and the code that hosts copy."""

from __future__ import annotations

import base64
import io
import json
import sys
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app import cli
from app.schemas.contracts import C2KnowledgeResponse
from tests.conftest import DB, SUPER, Client, assign, make_user
from tests.integration.test_resolve import guide
from tests.team import SIMPLE, Team, audit_of, code, ok

sys.path.insert(0, str(Path(__file__).parents[3] / "hosts" / "shared"))
import swift_client
from swift_package import LISTS, Package, PackageError, open_package


def admin(team: Team) -> Client:
    return team.staff(("admin",))


class Host:
    """What a client application's server holds."""

    def __init__(self, team: Team, made: dict[str, Any]) -> None:
        self.team, self.id = team, made["host"]["id"]
        self.key, self.secret = made["api_key"], made["claim_secret"]

    def claim(self, secret: str | None = None, alg: str = "HS256", **change: Any) -> str:
        now = int(time.time())
        body = {
            "iss": self.id, "aud": "swift-knowledge", "sub": "emp-1", "roles": [], "iat": now,
            "exp": now + 60, "jti": uuid.uuid4().hex, **change,
        }  # fmt: skip
        body = {k: v for k, v in body.items() if v is not None}
        return jwt.encode(body, self.secret if secret is None else secret, algorithm=alg)

    def ask(
        self, claim: str | None = None, key: str | None = None, **context: Any
    ) -> httpx.Response:
        body = {
            "contract_version": "1.0", "tenant_id": self.team.org, "request_id": uuid.uuid4().hex,
            "language": "en", "host_app_id": self.id, "host_version": "9",
            **(context or {"task_id": "T-1"}),
        }  # fmt: skip
        headers = {"X-Swift-Key": key or self.key, "X-Swift-User": claim or self.claim()}
        return self.team.client()("POST", "/api/host/knowledge", json=body, headers=headers)

    def report(self, package_id: str, version: str = "9") -> httpx.Response:
        return self.team.client()(
            "POST",
            "/api/host/deployments",
            json={"package_id": package_id, "host_version": version},
            headers={"X-Swift-Key": self.key},
        )


def host(team: Team, *roles: str, name: str = "") -> Host:
    body = {"name": name or f"Host {uuid.uuid4().hex[:6]}", "work_roles": list(roles)}
    return Host(team, ok(admin(team)("POST", "/api/hosts", json=body), 201))


# ---------------------------------------------------------------------------- keys


def test_a_host_gets_an_answer_and_becomes_a_dependent(client) -> None:
    team = Team(client)
    v = guide(team, "Pump restart", "Close valve V-12.", task_ids=["T-1"])
    h = host(team)
    reply = ok(h.ask())
    C2KnowledgeResponse.model_validate(reply)
    assert (reply["outcome"], reply["object_id"]) == ("answer", v["guide_id"])
    ok(h.ask())
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        rows = c.execute(
            "SELECT kind, ref FROM core.guide_dependents WHERE tenant_id = %s", (team.org,)
        ).fetchall()
        events = c.execute(
            "SELECT DISTINCT channel, actor FROM core.knowledge_events WHERE tenant_id = %s",
            (team.org,),
        ).fetchall()
    assert rows == [("host", h.id)]
    assert len(events) == 1 and events[0][0] == "host"
    assert "emp-1" not in events[0][1]


def test_secrets_are_shown_once_and_stored_only_hashed_or_sealed(client) -> None:
    team = Team(client)
    h = host(team, "operator")
    listed = admin(team)("GET", "/api/hosts").text
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        stored = str(
            c.execute("SELECT * FROM core.host_keys WHERE tenant_id = %s", (team.org,)).fetchall()
        )
    for secret in (h.key, h.key.rsplit(".", 1)[1], h.secret):
        assert secret not in listed and secret not in stored
    assert h.key.startswith(f"sck_host_{team.org}.")


def test_wrong_revoked_and_disabled_keys_are_refused_at_once(client) -> None:
    team, other = Team(client), Team(client)
    guide(team, "Pump restart", "Close valve V-12.", task_ids=["T-1"])
    h, boss = host(team), admin(team)
    bad = (401, "invalid_host_key")
    prefix, secret = h.key.rsplit(".", 1)
    flipped = ("A" if secret[0] != "A" else "B") + secret[1:]
    for key in (f"{prefix}.{flipped}", h.key.replace(team.org, other.org), "nonsense", h.key + "x"):
        assert code(h.ask(key=key)) == bad

    old = h.key
    new = ok(boss("POST", f"/api/hosts/{h.id}/key"))
    assert code(h.ask()) == bad
    h = Host(team, new)
    assert ok(h.ask())["outcome"] == "answer" and h.key != old

    row = ok(boss("GET", "/api/hosts"))[0]
    body = {k: row[k] for k in ("name", "work_roles", "row_version")}
    ok(boss("PUT", f"/api/hosts/{h.id}", json={**body, "active": False}))
    assert code(h.ask()) == bad
    assert code(boss("PUT", f"/api/hosts/{h.id}", json={**body, "active": True})) == (409, "stale")


def test_only_someone_who_manages_hosts_in_this_organisation(client) -> None:
    team, other = Team(client), Team(client)
    h = host(team)
    assert ok(admin(other)("GET", "/api/hosts")) == []
    assert admin(other)("POST", f"/api/hosts/{h.id}/key").status_code == 404
    taken = {"name": ok(admin(team)("GET", "/api/hosts"))[0]["name"].upper()}
    assert code(admin(team)("POST", "/api/hosts", json=taken)) == (409, "name_taken")


# ---------------------------------------------------------------------------- claims


def test_bad_claims_are_refused_with_a_reason_and_recorded(client) -> None:
    team = Team(client)
    h, stranger = host(team), host(team)
    now = int(time.time())
    cases = [
        (h.claim(exp=now + 301), "claim_too_long"),
        (h.claim(iat=now - 400, exp=now - 60), "claim_expired"),
        (h.claim(iss=stranger.id), "claim_invalid"),
        (h.claim(aud="other"), "claim_invalid"),
        (h.claim(secret=stranger.secret), "claim_invalid"),
        (h.claim(secret="", alg="none"), "claim_invalid"),
        (h.claim(alg="HS512"), "claim_invalid"),
        (h.claim(jti=None), "claim_invalid"),
        (h.claim(jti="a b"), "claim_invalid"),
        (h.claim(sub=""), "claim_invalid"),
        (h.claim(exp=None), "claim_invalid"),
        (h.claim(iat=str(now)), "claim_invalid"),
        (h.claim(iat=now + 600, exp=now + 660), "claim_invalid"),
        ("not-a-token", "claim_invalid"),
    ]
    for claim, reason in cases:
        assert code(h.ask(claim)) == (401, reason), reason
    recorded = audit_of(team.org, "host.claim_refused")
    assert [r["reason"] for r in recorded] == [reason for _, reason in cases]


def test_one_claim_works_once_even_at_the_same_moment(client) -> None:
    team = Team(client)
    guide(team, "Pump restart", "Close valve V-12.", task_ids=["T-1"])
    h = host(team)
    claim = h.claim()
    with ThreadPoolExecutor(6) as pool:
        replies = list(pool.map(lambda _: h.ask(claim), range(6)))
    assert sorted(r.status_code for r in replies) == [200] + [401] * 5
    assert {r.json()["code"] for r in replies if r.status_code == 401} == {"claim_replayed"}


def test_a_claimed_role_counts_only_when_an_administrator_allowed_it(client) -> None:
    team = Team(client)
    guide(team, "Pump restart", "Close valve V-12.", task_ids=["T-1"], audience=["operator"])
    allowed, not_allowed = host(team, "operator"), host(team, "cleaner")
    assert ok(allowed.ask(allowed.claim(roles=["Operator"])))["outcome"] == "answer"
    for h, roles in ((allowed, []), (allowed, "operator"), (not_allowed, ["operator"])):
        assert ok(h.ask(h.claim(roles=roles)))["reason"] == "RESTRICTED_ROLE"


def test_a_host_cannot_speak_for_another_host_or_tenant(client) -> None:
    team, other = Team(client), Team(client)
    guide(other, "Pump restart", "Close valve V-12.", task_ids=["T-1"])
    h = host(team)
    assert code(h.ask(host_app_id=host(team).id)) == (403, "host_mismatch")
    reply = ok(h.ask(tenant_id=other.org, task_id="T-1"))
    assert (reply["outcome"], reply["reason"]) == ("not_permitted", "RESTRICTED_ROLE")
    assert ok(h.ask())["reason"] == "NO_APPROVED_MATCH"


# ---------------------------------------------------------------------------- packages


def pack(team: Team, *versions: dict[str, Any], who: Client | None = None, **more: Any) -> Any:
    body = {
        "name": "Basics",
        "guide_ids": [v["guide_id"] for v in versions],
        "languages": ["en"],
        **more,
    }
    return (who or team.sme)("POST", "/api/packages", json=body)


def fetch(team: Team, package: dict[str, Any]) -> bytes:
    link = ok(team.sme("POST", f"/api/packages/{package['package_id']}/download"))
    return httpx.get(link["url"]).content


def trusted(client: Any) -> dict[str, str]:
    return {k["key_id"]: k["public_key"] for k in ok(client()("GET", "/api/package-keys"))}


def why(data: bytes, keys: dict[str, str], tenant: str, now: datetime | None = None) -> str:
    with pytest.raises(PackageError) as caught:
        open_package(data, keys, tenant, now)
    return caught.value.code


def changed(data: bytes, change: Any) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = {n: z.read(n) for n in z.namelist()}
    change(files)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return out.getvalue()


def test_a_package_opens_and_every_change_to_it_is_noticed(client) -> None:
    team = Team(client)
    v = guide(team, "Pump restart", "Close valve V-12.", task_ids=["T-1"])
    package = ok(pack(team, v, languages=["en", "hi"]), 201)
    data, keys = fetch(team, package), trusted(client)
    opened = open_package(data, keys, team.org)
    assert opened.manifest["not_approved"] == [
        {"guide": opened.guides[0]["guide"], "language": "hi"}
    ]
    answer = opened.find("en", task_id="t-1")
    C2KnowledgeResponse.model_validate(answer)
    assert answer["title"] == "Pump restart" and answer["media_refs"] == []
    assert opened.find("hi", task_id="T-1")["reason"] == "LANGUAGE_NOT_APPROVED"

    path = next(f["path"] for f in opened.manifest["files"])
    stranger = Ed25519PrivateKey.generate()
    own = stranger.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)

    def swap(name: str, old: bytes, new: bytes) -> Any:
        return lambda f: f.update({name: f[name].replace(old, new)})

    def resign(files: dict[str, bytes]) -> None:
        files["manifest.sig"] = stranger.sign(files["manifest.json"])

    assert why(changed(data, swap(path, b"V-12", b"V-13")), keys, team.org) == "files_changed"
    assert why(changed(data, lambda f: f.pop(path)), keys, team.org) == "files_changed"
    assert why(changed(data, lambda f: f.update(x=b"")), keys, team.org) == "files_changed"
    later = swap("manifest.json", b'"name": "Basics"', b'"name": "Basix"')
    assert why(changed(data, later), keys, team.org) == "bad_signature"
    assert why(changed(data, resign), keys, team.org) == "bad_signature"
    assert why(changed(data, lambda f: f.pop("manifest.sig")), keys, team.org) == "bad_signature"
    assert why(data, {"0" * 16: base64.b64encode(own).decode()}, team.org) == "unknown_key"
    assert why(data, keys, "another") == "other_organisation"
    assert why(b"PK not a zip", keys, team.org) == "damaged"
    assert why(data[:-30], keys, team.org) == "damaged"
    now = datetime.now(UTC)
    assert why(data, keys, team.org, now + timedelta(days=30, minutes=1)) == "expired"
    assert why(data, keys, team.org, now - timedelta(days=1)) == "clock_wrong"


def test_what_may_not_leave_in_a_package(client) -> None:
    team, other = Team(client), Team(client)
    secret = guide(team, "Safe codes", "Close valve V-12.", audience=["operator"])
    draft = team.draft(SIMPLE, "SOP-9")
    open_ = guide(team, "Pump restart", "Close valve V-12.")
    assert code(pack(team, open_, secret)) == (422, "restricted_content")
    assert code(pack(team, open_, draft)) == (409, "not_published")
    assert code(pack(other, open_)) == (409, "not_published")
    assert code(pack(team, open_, languages=["hi"])) == (422, "language_not_approved")
    assert pack(team, open_, days=91).status_code == 422
    assert pack(team, open_, who=team.author).status_code == 403
    offered = [o["title"] for o in ok(team.sme("GET", "/api/packages/options"))]
    assert offered == ["Pump restart"]


def test_status_follows_the_guides_and_reaches_the_host(client) -> None:
    team = Team(client)
    v = guide(team, "Pump restart", "Close valve V-12.", task_ids=["T-1"])
    package = ok(pack(team, v), 201)
    h = host(team)

    def state(expected: str, usable: bool) -> None:
        reply = ok(h.report(package["package_id"]))
        assert (reply["status"], reply["usable"]) == (expected, usable)
        assert ok(team.sme("GET", "/api/packages"))[0]["status"] == expected

    state("current", True)
    newer = team.publish(team.next_version(v, lambda b: b.update(title="Pump restart, new")))
    state("stale", True)
    fresh = ok(pack(team, newer), 201)
    path = f"/api/packages/{fresh['package_id']}/download"
    ok(team.post(team.sme, newer, "suspend", reason="Checking a report"))
    assert ok(h.report(fresh["package_id"]))["status"] == "withdrawn_content"
    ok(team.sme("POST", f"/api/versions/{newer['id']}/resume"))
    assert ok(h.report(fresh["package_id"]))["usable"] is True
    ok(team.post(team.sme, newer, "withdraw", reason="Wrong valve"))
    reply = ok(h.report(fresh["package_id"]))
    assert (reply["status"], reply["usable"]) == ("withdrawn_content", False)
    assert code(team.sme("POST", path)) == (409, "package_not_usable")
    shown = ok(admin(team)("GET", "/api/hosts"))[0]["deployments"]
    assert {d["content"] for d in shown} >= {"withdrawn_content"}
    # Asking often leaves one entry for each package, not one for each question.
    assert len(audit_of(team.org, "host.package_reported")) == 2


def test_packages_of_another_organisation_do_not_exist(client) -> None:
    team, other = Team(client), Team(client)
    package = ok(pack(team, guide(team, "Pump restart", "Close valve V-12.")), 201)
    assert ok(other.sme("GET", "/api/packages")) == []
    path = f"/api/packages/{package['package_id']}/download"
    assert other.sme("POST", path).status_code == 404
    assert host(other).report(package["package_id"]).status_code == 404


def test_a_new_signing_key_keeps_old_packages_valid_and_a_revoked_one_does_not(
    client, monkeypatch, capsys
) -> None:
    from app.core.config import Settings

    team = Team(client)
    v = guide(team, "Pump restart", "Close valve V-12.")
    monkeypatch.setattr(Settings, "signing_key", property(lambda _: first))
    first, second = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    old = ok(pack(team, v), 201)
    data = fetch(team, old)
    monkeypatch.setattr(Settings, "signing_key", property(lambda _: second))
    new = ok(pack(team, v), 201)
    assert old["key_id"] != new["key_id"]
    for package, content in ((old, data), (new, fetch(team, new))):
        assert open_package(content, trusted(client), team.org).id == package["package_id"]

    assert cli.main(["revoke-package-key", old["key_id"]]) == 0
    assert cli.main(["revoke-package-key", "unknown"]) == 1
    capsys.readouterr()
    status = {p["package_id"]: p for p in ok(team.sme("GET", "/api/packages"))}
    assert status[old["package_id"]]["key_revoked"] and not status[old["package_id"]]["usable"]
    assert status[new["package_id"]]["usable"]
    monkeypatch.setattr(Settings, "signing_key", property(lambda _: first))
    assert code(pack(team, v)) == (409, "key_revoked")


# ---------------------------------------------------------------------------- code for hosts


def test_a_package_finds_the_same_guide_as_swift_does(client) -> None:
    team = Team(client)
    everyone = [
        guide(team, "Start pump", "Close valve V-1.", task_ids=["T-1"]),
        guide(team, "Leak", "Close valve V-2.", task_ids=["T-1"], situation_codes=["LEAK"]),
        guide(team, "Model A", "Close valve V-3.", task_ids=["T-2"], equipment_models=["A"]),
        guide(team, "Model B", "Close valve V-4.", task_ids=["T-2"], equipment_models=["B"]),
        guide(team, "Twin 1", "Close valve V-5.", task_ids=["T-3"]),
        guide(team, "Twin 2", "Close valve V-6.", task_ids=["T-3"], zone_ids=["Z"]),
    ]
    package = open_package(fetch(team, ok(pack(team, *everyone), 201)), trusted(client), team.org)
    h = host(team)
    for keys in (
        {"task_id": "T-1"}, {"task_id": "T-1", "situation_code": "LEAK"},
        {"situation_code": "LEAK"}, {"task_id": "T-1", "situation_code": "FIRE"},
        {"task_id": "T-2"}, {"task_id": "T-2", "equipment_model": "a"},
        {"task_id": "T-2", "equipment_model": "C"}, {"equipment_model": "B"},
        {"task_id": "T-1", "equipment_model": "B"}, {"task_id": "T-3"},
        {"task_id": "T-3", "zone_id": "Z"}, {"task_id": "T-3", "zone_id": "Y"},
        {"zone_id": "Z"}, {"task_id": "T-9"}, {"task_id": "T-2", "asset_id": "X"},
    ):  # fmt: skip
        live, offline = ok(h.ask(**keys)), package.find("en", **keys)
        assert [live[k] for k in ("outcome", "reason", "title")] == [
            offline[k] for k in ("outcome", "reason", "title")
        ], keys


def test_the_reference_client_signs_what_swift_accepts(client, monkeypatch) -> None:
    team = Team(client)
    guide(team, "Pump restart", "Close valve V-12.", task_ids=["T-1"], audience=["operator"])
    h = host(team, "operator")

    def send(self: Any, path: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
        r = client()("POST", path, json=body, headers={"X-Swift-Key": self.api_key, **headers})
        if r.status_code != 200:
            raise swift_client.SwiftError(r.json()["code"])
        return r.json()

    monkeypatch.setattr(swift_client.SwiftClient, "_post", send)
    c = swift_client.SwiftClient("https://x", team.org, h.id, h.key, h.secret, "1")
    assert c.ask("emp-7", ["operator"], "en", task_id="T-1")["title"] == "Pump restart"
    assert h.key not in repr(c) and h.secret not in repr(c)


def test_the_verifier_and_swift_use_the_same_keys() -> None:
    from app.services.knowledge import resolve

    assert LISTS == resolve.LISTS
    assert Package({"package_id": "x"}, []).find("en", task_id="T")["outcome"] == "abstain"
    assert json.dumps(Package({"package_id": "x"}, []).find("en"))


def test_hosts_keep_working_after_the_vault_key_changes(client) -> None:
    team = Team(client)
    guide(team, "Pump restart", "Close valve V-12.", task_ids=["T-1"])
    h = host(team)
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        query = "SELECT sealed_secret FROM core.host_keys WHERE tenant_id = %s"
        before = c.execute(query, (team.org,)).fetchone()
        c.commit()
        assert cli.main(["reseal"]) == 0
        assert c.execute(query, (team.org,)).fetchone() != before
    assert ok(h.ask())["outcome"] == "answer"


def test_a_step_up_is_needed_to_make_a_key(client) -> None:
    team = Team(client)
    boss_user = make_user("swift", "admin")
    assign(boss_user, team.org)
    boss = client()
    boss.sign_in(boss_user)
    with psycopg.connect(f"{SUPER}/{DB}", autocommit=True) as c:
        c.execute(
            "UPDATE core.user_sessions SET authenticated_at = now() - interval '1 day'"
            " WHERE user_id = %s",
            (boss_user.id,),
        )
    r = boss("POST", "/api/hosts", json={"name": "X"})
    assert code(r) == (403, "reauthentication_required")


def test_every_lasting_sealed_value_moves_to_a_new_key() -> None:
    from app.models import Base
    from app.repositories import sealed

    lasting = {
        (t.name, c.name)
        for t in Base.metadata.tables.values()
        for c in t.columns
        if c.name.startswith("sealed_") and t.name not in sealed.SHORT_LIVED
    }
    assert lasting == {(m.__tablename__, c) for m, c in sealed.COLUMNS}
