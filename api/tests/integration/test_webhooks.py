"""P4.11: signed webhooks. Sent again when they fail, and never into a private network."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Mapping
from typing import Any

import pytest

from app.adapters import outbound
from app.adapters.outbound import Answer, OutboundError
from app.core.db import session_scope, worker_engine
from app.core.security import utcnow
from app.jobs import tasks
from app.jobs.queue import Backoff
from app.models import User, WebhookDelivery
from app.services import webhooks
from tests.school import School
from tests.team import audit_of, code, ok, run_jobs

URL = "https://hooks.example.com/swift"
EVENTS = ["course.completed", "certificate.issued", "certificate.revoked"]


class Listener:
    def __init__(self) -> None:
        self.status: list[int | str] = []
        self.heard: list[tuple[dict[str, str], bytes]] = []

    def fetch(
        self, method: str, url: str, *, headers: Mapping[str, str], content: bytes, **_: Any
    ) -> Answer:
        assert (method, url) == ("POST", URL)
        self.heard.append((dict(headers), content))
        answer = self.status.pop(0) if self.status else 204
        if isinstance(answer, str):
            raise OutboundError(answer)
        return Answer(answer, {}, b"a secret page")


@pytest.fixture
def listener(monkeypatch):  # type: ignore[no-untyped-def]
    made = Listener()
    monkeypatch.setattr(outbound, "fetch", made.fetch)
    monkeypatch.setattr(outbound, "resolve", outbound.check_url)
    return made


@pytest.fixture
def school(client, listener) -> School:  # type: ignore[no-untyped-def]
    made = School(client)
    made.admin = made.reader(None, "client_admin")  # type: ignore[attr-defined]
    return made


def hook(school: School, **change: Any) -> dict[str, Any]:
    body = {"name": "HR system", "url": URL, "events": EVENTS, **change}
    made: dict[str, Any] = ok(school.admin("POST", "/api/webhooks", json=body), 201)
    return made


def shown(school: School) -> dict[str, Any]:
    out: dict[str, Any] = ok(school.admin("GET", "/api/webhooks"))[0]
    return out


def finish_a_course(school: School) -> tuple[Any, str]:
    course = school.live()
    rule = {"certificate": {"months": 12, "renew_days": 30}, "skills": []}
    ok(school.lead("PUT", f"/api/courses/{course['id']}/outcomes", json=rule), 204)
    learner = school.learner(display_name="Asha Rani")
    school.enrol(course, learner)
    ok(learner("POST", school.step(learner, course) + "/done", json={"seconds": 30}), 204)
    return learner, course["id"]


def test_events_are_signed_and_name_nobody(school, listener) -> None:
    secret = hook(school)["secret"]
    learner, course = finish_a_course(school)
    with session_scope(school.org) as db:
        ref = str(db.query(User).filter_by(id=learner.user.id).one().actor_ref)
    assert listener.heard == []  # nothing is sent inside the request
    run_jobs(school.org)
    said = [json.loads(body) for _, body in listener.heard]
    assert {x["type"] for x in said} == {"certificate.issued", "course.completed"}
    assert all(x["organisation"] == school.org and x["data"]["course_id"] == course for x in said)
    assert {x["data"]["person"] for x in said} == {ref}
    assert not any(b"Asha" in body for _, body in listener.heard)
    for headers, body in listener.heard:
        when = headers["webhook-timestamp"]
        assert abs(int(when) - time.time()) < 60
        signed = f"{headers['webhook-id']}.{when}.".encode() + body
        key = base64.b64decode(secret.removeprefix("whsec_"))
        good = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
        assert headers["webhook-signature"] == f"v1,{good}"
    assert len({h["webhook-id"] for h, _ in listener.heard}) == 2
    assert all(d["delivered_at"] for d in shown(school)["recent"])


def test_only_the_chosen_events_and_only_when_on(school, listener) -> None:
    hook(school, events=["certificate.revoked"])
    hook(school, enabled=False)
    finish_a_course(school)
    run_jobs(school.org)
    assert listener.heard == []
    row = ok(school.admin("GET", "/api/certificates"))["items"][0]
    ok(school.admin("POST", f"/api/certificates/{row['id']}/revoke", json={"reason": "error"}), 204)  # fmt: skip # noqa: E501
    run_jobs(school.org)
    assert [json.loads(b)["type"] for _, b in listener.heard] == ["certificate.revoked"]


def test_it_tries_again_and_then_gives_up(school, listener) -> None:
    made = hook(school)
    ok(school.admin("POST", f"/api/webhooks/{made['id']}/test"), 202)
    listener.status = [500, "too_slow"] + [500] * Backoff.max_attempts
    with session_scope(school.org) as db:
        delivery = db.query(WebhookDelivery).one().id
    for n in range(1, Backoff.max_attempts):
        with pytest.raises(tasks.NotSent):
            tasks.send_webhook.func(tenant_id=school.org, delivery_id=str(delivery))
        got = shown(school)["recent"][0]
        assert got["attempts"] == n and got["gave_up_at"] is None
    r = school.admin("POST", f"/api/webhook-deliveries/{delivery}/again")
    assert code(r) == (409, "not_failed")
    tasks.send_webhook.func(tenant_id=school.org, delivery_id=str(delivery))
    got = shown(school)["recent"][0]
    assert got["gave_up_at"] and (got["status"], got["problem"]) == (500, "refused")
    assert "secret page" not in json.dumps(got)
    assert len({h["webhook-id"] for h, _ in listener.heard}) == 1  # the listener can tell
    listener.status = []
    ok(school.admin("POST", f"/api/webhook-deliveries/{delivery}/again"), 202)
    run_jobs(school.org)
    assert shown(school)["recent"][0]["delivered_at"]
    count = len(listener.heard)
    tasks.send_webhook.func(tenant_id=school.org, delivery_id=str(delivery))
    assert len(listener.heard) == count  # a repeated job sends nothing


def test_a_listener_that_is_gone(school, listener) -> None:
    made = hook(school)
    ok(school.admin("POST", f"/api/webhooks/{made['id']}/test"), 202)
    listener.status = [410]
    run_jobs(school.org)
    assert shown(school)["recent"][0]["gave_up_at"]


@pytest.mark.parametrize(
    ("url", "why"),
    [
        ("http://hooks.example.com/", "address_https_only"),
        ("https://127.0.0.1/", "address_private_address"),
        ("https://10.1.2.3/x", "address_private_address"),
        ("https://169.254.169.254/latest/meta-data", "address_private_address"),
        ("https://[::1]/", "address_private_address"),
        ("https://localhost/", "address_private_address"),
    ],
)
def test_a_private_address_is_refused(client, url, why) -> None:
    school = School(client)
    admin = school.reader(None, "client_admin")
    body = {"name": "x", "url": url, "events": EVENTS}
    assert code(admin("POST", "/api/webhooks", json=body)) == (422, why)


def test_an_address_that_became_private_is_refused_when_sending(client, listener, monkeypatch):  # type: ignore[no-untyped-def]
    school = School(client)
    school.admin = school.reader(None, "client_admin")  # type: ignore[attr-defined]
    made = hook(school, url="https://localhost/")
    ok(school.admin("POST", f"/api/webhooks/{made['id']}/test"), 202)
    monkeypatch.undo()  # from here on the real address check runs
    with pytest.raises(tasks.NotSent, match="private_address"):
        run_jobs(school.org)


def test_settings(school, listener) -> None:
    made = hook(school)
    row = shown(school)
    assert "secret" not in row
    body = {"name": "HR", "url": URL, "events": EVENTS[:1], "row_version": row["row_version"]}
    ok(school.admin("PUT", f"/api/webhooks/{made['id']}", json=body), 204)
    assert code(school.admin("PUT", f"/api/webhooks/{made['id']}", json=body)) == (409, "stale")
    fresh = ok(school.admin("POST", f"/api/webhooks/{made['id']}/secret"))
    assert fresh["secret"] != made["secret"]
    ok(school.admin("DELETE", f"/api/webhooks/{made['id']}"), 204)
    assert ok(school.admin("GET", "/api/webhooks")) == []
    for action in ("webhook.changed", "webhook.key_rotated", "webhook.deleted"):
        assert audit_of(school.org, action)
    assert code(school.lead("GET", "/api/webhooks"))[0] == 403


def test_another_client_cannot_reach_it(school, listener, client) -> None:
    made = hook(school)
    ok(school.admin("POST", f"/api/webhooks/{made['id']}/test"), 202)
    delivery = shown(school)["recent"][0]["id"]
    admin = School(client).reader(None, "client_admin")
    path = f"/api/webhooks/{made['id']}"
    body = {"name": "x", "url": URL, "events": EVENTS, "row_version": 1}
    assert ok(admin("GET", "/api/webhooks")) == []
    assert admin("PUT", path, json=body).status_code == 404
    assert admin("DELETE", path).status_code == 404
    assert admin("POST", f"{path}/secret").status_code == 404
    assert admin("POST", f"{path}/test").status_code == 404
    assert admin("POST", f"/api/webhook-deliveries/{delivery}/again").status_code == 404


def test_the_log_is_short(school, listener) -> None:
    made = hook(school)
    ok(school.admin("POST", f"/api/webhooks/{made['id']}/test"), 202)
    with session_scope(school.org, worker_engine()) as db:
        webhooks.forget_old(db, utcnow() + webhooks.KEEP * 2)
    assert shown(school)["recent"] == []
