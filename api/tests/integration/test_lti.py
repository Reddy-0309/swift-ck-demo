"""P4.11: LTI 1.3. A forged, replayed or misdirected launch opens nothing."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from html import unescape
from typing import Any
from urllib.parse import urlsplit

import jwt
import pytest
from jwt.algorithms import RSAAlgorithm

from app.adapters import outbound
from app.adapters.outbound import Answer, OutboundError
from app.core.db import session_scope
from app.jobs import tasks
from app.models import ExternalIdentity, SignInAttempt
from app.services import lti, oidc
from tests.conftest import Client, make_org
from tests.provider import OTHER, Provider
from tests.school import School
from tests.team import audit_of, code, ok, run_jobs

ROLE = "http://purl.imsglobal.org/vocab/lis/v2/membership"
LEARNER, TEACHER = f"{ROLE}#Learner", f"{ROLE}#Instructor"
SITE = "https://lms.example.com"
FRAME = {"Sec-Fetch-Dest": "iframe"}


@dataclass
class Lms(Provider):
    issuer: str = SITE
    client_id: str = "tool-1"
    course: str = ""
    roles: list[str] = field(default_factory=lambda: [LEARNER])
    sent: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    members: list[dict[str, Any]] = field(default_factory=list)
    refuses: int = 0
    tool_keys: list[dict[str, Any]] = field(default_factory=list)
    next_page: str = f"{SITE}/people?page=2"

    def token(self, **claims: Any) -> str:
        said = {
            f"{lti.LTI}version": "1.3.0",
            f"{lti.LTI}message_type": "LtiResourceLinkRequest",
            f"{lti.LTI}deployment_id": "d1",
            f"{lti.LTI}roles": self.roles,
            f"{lti.LTI}custom": {"course": self.course},
            f"{lti.LTI}context": {"id": "ctx", "title": "Batch 7"},
            lti.GRADES: {"scope": [lti.SCORE], "lineitem": f"{SITE}/items/1?type=2"},
            lti.PEOPLE: {"context_memberships_url": f"{SITE}/people"},
        }
        return super().token(**{**said, **claims})

    def fetch(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | None = None,
        form: Mapping[str, str] | None = None,
        transport: object = None,
    ) -> Answer:
        path = urlsplit(url).path
        if path == "/token":
            sent = dict(form or {})
            key = RSAAlgorithm.from_jwk(self.tool_keys[0])
            said = jwt.decode(
                sent["client_assertion"],
                key,  # type: ignore[arg-type]
                ["RS256"],
                audience=f"{SITE}/token",
            )
            assert said["sub"] == said["iss"] == self.client_id and said["jti"]
            return Answer(200, {}, b'{"access_token": "t-1"}')
        if path == "/items/1/scores":
            assert (headers or {})["Authorization"] == "Bearer t-1"
            if self.refuses:
                self.refuses -= 1
                return Answer(503, {}, b"")
            self.sent.append((url, json.loads(content or b"")))
            return Answer(200, {}, b"")
        if path == "/people":
            first = "page=2" not in url
            more = {"link": f'<{self.next_page}>; rel="next"'} if first else {}
            half = self.members[:1] if first else self.members[1:]
            return Answer(200, more, json.dumps({"members": half}).encode())
        return super().fetch(method, url, headers=headers, content=content, form=form)


def settings(**change: Any) -> dict[str, Any]:
    return {
        "name": "Moodle", "issuer": SITE, "client_id": "tool-1", "auth_url": f"{SITE}/auth",
        "token_url": f"{SITE}/token", "keys_url": f"{SITE}/keys", "deployments": ["d1"], **change,
    }  # fmt: skip


@pytest.fixture
def lms(monkeypatch):  # type: ignore[no-untyped-def]
    fake = Lms()
    monkeypatch.setattr(outbound, "fetch", fake.fetch)
    monkeypatch.setattr(outbound, "resolve", lambda url: outbound.check_url(url))
    oidc.forget()
    yield fake
    oidc.forget()


@pytest.fixture
def school(client, lms) -> School:  # type: ignore[no-untyped-def]
    made = School(client)
    made.admin = made.reader(None, "client_admin")  # type: ignore[attr-defined]
    ok(made.admin("POST", "/api/lti", json=settings()), 201)
    lms.course = made.live()["id"]
    lms.tool_keys = ok(client()("GET", f"/api/lti/{made.org}/keys"))["keys"]
    return made


def begin(c: Client, lms: Lms, org: str, **more: str) -> str:
    form = {"iss": SITE, "client_id": lms.client_id, "login_hint": "7", "lti_message_hint": "m"}
    r = c("POST", f"/api/lti/{org}/login", data=form | more, follow_redirects=False)
    assert r.status_code == 303, r.text
    cookie = r.headers["set-cookie"]
    assert all(x in cookie for x in ("__Host-", "HttpOnly", "Secure", "SameSite=None"))
    sent = lms.visit(r.headers["location"])
    assert (sent["response_mode"], sent["prompt"], sent["login_hint"]) == ("form_post", "none", "7")
    assert sent["redirect_uri"] == f"https://app.test/api/lti/{org}/launch"
    return sent["state"]


def land(c: Client, org: str, state: str, token: str) -> str:
    form = {"state": state, "id_token": token}
    r = c("POST", f"/api/lti/{org}/launch", data=form, follow_redirects=False)
    assert r.status_code == 303, r.text
    return str(r.headers["location"]).removeprefix("https://app.test")


def launch(c: Client, lms: Lms, org: str, **claims: Any) -> str:
    return land(c, org, begin(c, lms, org), lms.token(**claims))


def enter(c: Client, lms: Lms, org: str, **claims: Any) -> dict[str, Any]:
    assert launch(c, lms, org, **claims) == "/lti"
    out: dict[str, Any] = ok(c("POST", "/api/lti/finish"))
    c.token = out["sign_in"]["token"]["access_token"]
    return out


def test_a_launch_signs_in_and_opens_the_course(school, lms, client) -> None:
    c = client()
    assert enter(c, lms, school.org)["course_id"] == lms.course
    me = ok(c("GET", "/api/me"))
    assert (me["roles"], me["has_password"]) == (["worker"], False)
    assert me["display_name"] == "Asha Rani" and me["login_id"].startswith("lti-")
    assert "asha@example.com" not in json.dumps(me)  # the address is not kept
    assert ok(c("GET", f"/api/learn/courses/{lms.course}"))["title"]
    # The same person comes back to the same account.
    again = client()
    enter(again, lms, school.org)
    assert ok(again("GET", "/api/me"))["id"] == me["id"]
    # And with nothing but the cookie of a used launch, nobody gets in.
    assert code(again("POST", "/api/lti/finish"))[0] == 401


FORGED: list[tuple[dict[str, Any], str]] = [
    ({"iss": "https://evil.example.com"}, "wrong_issuer"),
    ({"aud": "tool-2"}, "wrong_audience"),
    ({"nonce": "n"}, "wrong_nonce"),
    ({"exp": 1}, "out_of_date"),
    ({f"{lti.LTI}deployment_id": "d2"}, "wrong_deployment"),
    ({f"{lti.LTI}deployment_id": None}, "wrong_deployment"),
    ({f"{lti.LTI}version": "1.1"}, "wrong_version"),
    ({f"{lti.LTI}message_type": "Other"}, "wrong_message"),
    ({f"{lti.LTI}custom": None}, "no_course"),
    ({f"{lti.LTI}custom": {"course": str(uuid.UUID(int=7))}}, "no_course"),
]


@pytest.mark.parametrize(("claims", "why"), FORGED, ids=str)
def test_a_wrong_statement_opens_nothing(school, lms, client, claims, why) -> None:
    c = client()
    assert launch(c, lms, school.org, **claims) == f"/lti?problem={why}"
    assert c("POST", "/api/lti/finish").status_code == 401


def test_a_forged_or_replayed_launch_opens_nothing(school, lms, client) -> None:
    c = client()
    lms.key = OTHER
    assert launch(c, lms, school.org) == "/lti?problem=bad_signature"
    lms.key = Provider().key
    state = begin(c, lms, school.org)
    token = lms.token()
    assert land(c, school.org, state, token) == "/lti"
    assert "problem" in land(c, school.org, state, token)  # the state works once
    # The same statement in a new launch, or in somebody else's browser.
    assert land(c, school.org, begin(c, lms, school.org), token) == "/lti?problem=wrong_nonce"
    state = begin(c, lms, school.org)
    assert "problem" in land(client(), school.org, state, lms.token())
    # The state of one organisation does nothing in another.
    state = begin(c, lms, school.org)
    assert "problem" in land(c, make_org(), state, lms.token())
    # The sign-on state of the other kind is refused too.
    assert "problem" in land(c, school.org, "x.y.z", token)


def test_an_unknown_or_paused_system(school, lms, client) -> None:
    form = {"iss": SITE, "client_id": "other", "login_hint": "7"}
    r = client()("POST", f"/api/lti/{school.org}/login", data=form)
    assert code(r) == (404, "platform_unknown")
    r = client()("POST", f"/api/lti/{make_org()}/login", data=form | {"client_id": "tool-1"})
    assert code(r) == (404, "platform_unknown")
    c = client()
    state = begin(c, lms, school.org)
    row = ok(school.admin("GET", "/api/lti"))["platforms"][0]
    body = settings(enabled=False, row_version=row["row_version"])
    ok(school.admin("PUT", f"/api/lti/{row['id']}", json=body))
    assert land(c, school.org, state, lms.token()) == "/lti?problem=platform_unknown"


def test_roles_stop_at_the_setting(school, lms, client) -> None:
    teacher = client()
    enter(teacher, lms, school.org, sub="t-1", **{f"{lti.LTI}roles": [TEACHER]})
    assert ok(teacher("GET", "/api/me"))["roles"] == ["worker"]
    row = ok(school.admin("GET", "/api/lti"))["platforms"][0]
    bad = settings(staff_role="client_admin", row_version=row["row_version"])
    assert school.admin("PUT", f"/api/lti/{row['id']}", json=bad).status_code == 422
    good = settings(staff_role="instructor", row_version=row["row_version"])
    ok(school.admin("PUT", f"/api/lti/{row['id']}", json=good))
    enter(teacher, lms, school.org, sub="t-2", **{f"{lti.LTI}roles": [TEACHER]})
    me = ok(teacher("GET", "/api/me"))
    assert me["roles"] == ["instructor"]
    learner = client()
    enter(learner, lms, school.org, sub="l-1")
    assert ok(learner("GET", "/api/me"))["roles"] == ["worker"]
    # Whoever got more here is not signed in by the learning system any more.
    found = ok(school.admin("GET", f"/api/users/{me['id']}"))
    body = {"roles": ["client_admin"], "row_version": found["row_version"]}
    ok(school.admin("PATCH", f"/api/users/{me['id']}", json=body))
    claims = {"sub": "t-2", f"{lti.LTI}roles": [TEACHER]}
    assert launch(client(), lms, school.org, **claims) == "/lti?problem=role_above_lti"


def test_in_a_frame_the_course_opens_in_its_own_window(school, lms, client) -> None:
    form = {"iss": SITE, "login_hint": '"><script>', "client_id": "tool-1"}
    r = client()("POST", f"/api/lti/{school.org}/login", data=form, headers=FRAME)
    assert r.status_code == 200 and 'target="_blank"' in r.text and "<script>" not in r.text
    policy = r.headers["content-security-policy"]
    assert f"frame-ancestors {SITE}" in policy and "set-cookie" not in r.headers
    form["iss"] = "https://a.example;script-src *"
    r = client()("POST", f"/api/lti/{school.org}/login", data=form, headers=FRAME)
    assert "script-src" not in r.headers["content-security-policy"]


ASK = {
    f"{lti.LTI}message_type": "LtiDeepLinkingRequest",
    f"{lti.LTI}roles": [TEACHER],
    f"{lti.DEEP}deep_linking_settings": {
        "deep_link_return_url": f"{SITE}/return?a=1",
        "accept_types": ["ltiResourceLink"],
        "data": "opaque",
    },
}


def test_a_teacher_chooses_a_course(school, lms, client) -> None:
    c = client()
    target = f"https://app.test/api/lti/{school.org}/select"
    form = {"iss": SITE, "client_id": "tool-1", "login_hint": "7", "target_link_uri": target}
    r = c("POST", f"/api/lti/{school.org}/login", data=form, headers=FRAME, follow_redirects=False)
    assert "Partitioned" in r.headers["set-cookie"]
    state = lms.visit(r.headers["location"])["state"]
    assert land(c, school.org, state, lms.token(**ASK)) == f"/api/lti/{school.org}/select"
    page = c("GET", f"/api/lti/{school.org}/select")
    # With no-referrer, browsers would send the form of this page with "Origin: null".
    assert page.headers["referrer-policy"] == "same-origin"
    assert lms.course in page.text
    assert f"frame-ancestors {SITE}" in page.headers["content-security-policy"]
    r = c("POST", f"/api/lti/{school.org}/select", data={"course": lms.course})
    assert r.status_code == 200, r.text
    assert f"form-action {SITE}" in r.headers["content-security-policy"]
    assert f'action="{SITE}/return?a=1"' in r.text
    found = re.search(r'name="JWT" value="([^"]+)"', r.text)
    assert found
    key = RSAAlgorithm.from_jwk(lms.tool_keys[0])
    said = jwt.decode(unescape(found[1]), key, ["RS256"], audience=SITE)  # type: ignore[arg-type]
    item = said[f"{lti.DEEP}content_items"][0]
    assert item["custom"] == {"course": lms.course} and said[f"{lti.DEEP}data"] == "opaque"
    assert said[f"{lti.LTI}deployment_id"] == "d1" and said["iss"] == "tool-1"
    assert c("GET", f"/api/lti/{school.org}/select").status_code == 401  # once


def test_choosing_is_for_teachers_and_signs_nobody_in(school, lms, client) -> None:
    c = client()
    asked = {**ASK, f"{lti.LTI}roles": [LEARNER]}
    assert launch(c, lms, school.org, **asked) == "/lti?problem=staff_only"
    where = {f"{lti.DEEP}deep_linking_settings": {"deep_link_return_url": "http://10.0.0.1/"}}
    assert launch(c, lms, school.org, **{**ASK, **where}) == "/lti?problem=wrong_message"
    assert launch(c, lms, school.org, **ASK).endswith("/select")
    assert c("POST", "/api/lti/finish").status_code == 401
    r = c("POST", f"/api/lti/{school.org}/select", data={"course": lms.course},
          headers={"Origin": "https://evil.example.com"})  # fmt: skip
    assert r.status_code == 403
    assert c("GET", f"/api/lti/{make_org()}/select").status_code == 401
    # A cookie from an ordinary launch does not open the choice.
    enter(c, lms, school.org)
    assert c("GET", f"/api/lti/{school.org}/select").status_code == 401


def complete(c: Client, course: str) -> None:
    ok(c("POST", f"/api/learn/courses/{course}/start"), 204)
    step = ok(c("GET", f"/api/learn/courses/{course}"))["content"][0]["id"]
    r = c("POST", f"/api/learn/courses/{course}/steps/{step}/done", json={"seconds": 30})
    assert r.status_code < 300, r.text


def test_the_result_goes_back(school, lms, client) -> None:
    c = client()
    enter(c, lms, school.org, sub="s-9")
    run_jobs(school.org)
    assert lms.sent == []
    complete(c, lms.course)
    lms.refuses = 1
    with pytest.raises(tasks.NotSent):
        run_jobs(school.org)
    assert lms.sent == []
    enter(client(), lms, school.org, sub="s-9")  # opening it again asks for the result again
    run_jobs(school.org)
    url, score = lms.sent[0]
    assert url == f"{SITE}/items/1/scores?type=2" and len(lms.sent) == 1
    assert (score["userId"], score["scoreGiven"], score["scoreMaximum"]) == ("s-9", 100, 100)
    assert (score["activityProgress"], score["gradingProgress"]) == ("Completed", "FullyGraded")
    enter(client(), lms, school.org, sub="s-9")
    run_jobs(school.org)
    assert len(lms.sent) == 1


def person(n: str, role: str = "Learner", status: str = "Active") -> dict[str, Any]:
    return {"user_id": n, "name": f"P {n}", "roles": [role], "status": status, "email": "x@y.z"}


def test_the_people_of_a_class(school, lms, client) -> None:
    lms.members = [person("a"), person("b"), person("c", "Instructor"), person("d", status="Inactive")]  # fmt: skip # noqa: E501
    enter(client(), lms, school.org, sub="a")
    roster = ok(school.admin("GET", "/api/lti"))["rosters"][0]
    assert (roster["title"], roster["synced_at"]) == ("Batch 7", None)
    ok(school.admin("POST", f"/api/lti-classes/{roster['id']}/people"), 202)
    run_jobs(school.org)
    after = ok(school.admin("GET", "/api/lti"))["rosters"][0]
    assert (after["found"], after["added"], after["problem"]) == (2, 1, None)
    with session_scope(school.org) as db:
        known = {x.subject for x in db.query(ExternalIdentity).all()}
    assert known == {"a", "b"}
    assert audit_of(school.org, "lti.people_read")[-1]["added"] == 1
    # The access token follows no page to another site.
    lms.next_page = "https://evil.example.com/people?page=2"
    ok(school.admin("POST", f"/api/lti-classes/{roster['id']}/people"), 202)
    run_jobs(school.org)
    assert ok(school.admin("GET", "/api/lti"))["rosters"][0]["problem"] == "other_host"


def test_settings(school, lms, client, monkeypatch) -> None:
    shown = ok(school.admin("GET", "/api/lti"))
    assert shown["login_url"] == f"https://app.test/api/lti/{school.org}/login"
    assert "sealed" not in json.dumps(shown) and "PRIVATE" not in json.dumps(shown)
    assert set(lms.tool_keys[0]) == {"kty", "n", "e", "kid", "alg", "use", "key_ops"} - (
        set() if "key_ops" in lms.tool_keys[0] else {"key_ops"}
    )
    r = school.admin("POST", "/api/lti", json=settings())
    assert code(r) == (409, "platform_exists")
    row = shown["platforms"][0]
    r = school.admin("PUT", f"/api/lti/{row['id']}", json=settings(row_version=99))
    assert code(r) == (409, "stale")
    assert code(school.lead("GET", "/api/lti"))[0] == 403

    def no(_: str) -> None:
        raise OutboundError("private_address")

    monkeypatch.setattr(outbound, "resolve", no)
    r = school.admin("POST", "/api/lti", json=settings(client_id="x"))
    assert code(r) == (422, "address_private_address")


def test_one_client_cannot_reach_anothers_systems(school, lms, client) -> None:
    other = School(client)
    admin = other.reader(None, "client_admin")
    enter(client(), lms, school.org)
    setup = ok(school.admin("GET", "/api/lti"))
    assert ok(admin("GET", "/api/lti"))["platforms"] == []
    platform, roster = setup["platforms"][0]["id"], setup["rosters"][0]["id"]
    r = admin("PUT", f"/api/lti/{platform}", json=settings(row_version=1))
    assert r.status_code == 404
    assert admin("POST", f"/api/lti-classes/{roster}/people").status_code == 404
    assert ok(client()("GET", f"/api/lti/{other.org}/keys")) == {"keys": []}
    with session_scope(other.org) as db:
        assert db.query(SignInAttempt).count() == 0
