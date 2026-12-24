from __future__ import annotations

import hashlib
import os
import signal
import subprocess
import sys
import time
import uuid

import httpx
import psycopg
import pytest
from sqlalchemy import text

from app.adapters.storage import private_storage
from app.core.db import session_scope, worker_engine
from app.core.security import unseal
from app.jobs import tasks
from app.jobs.queue import Backoff, enqueue
from app.models import MailMessage
from app.services import uploads
from tests.conftest import DB, ENV, ROOT, SUPER, make_org, make_user

PNG = b"\x89PNG\r\n\x1a\n" + os.urandom(500)


def jobs_for(org: str) -> list[tuple[str, str]]:
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        return c.execute(
            "SELECT task_name, status::text FROM procrastinate_jobs WHERE args->>'tenant_id' = %s",
            (org,),
        ).fetchall()


def test_a_job_commits_with_its_change_or_not_at_all() -> None:
    org = make_org()
    with pytest.raises(RuntimeError), session_scope(org) as db:
        enqueue(db, "mail.send", message_id=str(uuid.uuid4()))
        raise RuntimeError
    assert jobs_for(org) == []
    with session_scope(org) as db:
        enqueue(db, "mail.send", message_id=str(uuid.uuid4()))
    assert jobs_for(org) == [("mail.send", "todo")]


def test_one_organisation_cannot_take_every_worker() -> None:
    """Many large files of one client leave room for the single file of another."""
    busy, other = make_org(), make_org()
    with session_scope(busy) as db:
        for _ in range(20):
            enqueue(db, "source.read", source_id=str(uuid.uuid4()))
    with session_scope(other) as db:
        enqueue(db, "source.read", source_id=str(uuid.uuid4()))
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        # What the workers do: take jobs until there is nothing they may start.
        c.execute(
            "DELETE FROM procrastinate_jobs WHERE args->>'tenant_id' <> ALL(%s)", ([busy, other],)
        )
        worker = c.execute("SELECT worker_id FROM procrastinate_register_worker_v1()").fetchone()
        assert worker
        taken = []
        while True:
            row = c.execute(
                "SELECT args->>'tenant_id' FROM procrastinate_fetch_job_v2(%s, %s)",
                (["documents"], worker[0]),
            ).fetchone()
            if not row or row[0] is None:
                break
            taken.append(row[0])
        c.rollback()
    assert sorted(taken) == sorted([busy, busy, other])


def test_a_killed_workers_job_runs_again_once() -> None:
    """A worker takes a job and is killed. Another finishes it, and the effect happens once."""
    org = make_org()
    upload_id = uuid.uuid4()
    key = f"{org}/quarantine/{upload_id}"
    private_storage().put(key, PNG, "application/octet-stream")
    with session_scope(org) as db:
        db.execute(
            text(
                "INSERT INTO core.uploads (id, tenant_id, created_by_ref, kind, filename, size,"
                " sha256, status, multipart_id, quarantine_key, media_type, created_at) VALUES"
                " (:i, :t, 'r', 'image', 'a.png', :s, :h, 'checking', 'm', :k, 'image/png', now())"
            ),
            {
                "i": upload_id,
                "t": org,
                "s": len(PNG),
                "h": hashlib.sha256(PNG).hexdigest(),
                "k": key,
            },
        )
        enqueue(db, "upload.check", upload_id=str(upload_id))

    env = {**os.environ, **ENV, "SCK_WORKER_QUEUES": "documents"}
    command = [sys.executable, "-m", "app.worker"]
    # Hold the row, so the first worker is stuck in the middle of the job when it is killed.
    with psycopg.connect(f"{SUPER}/{DB}") as lock:
        lock.execute("SELECT 1 FROM core.uploads WHERE id = %s FOR UPDATE", (upload_id,))
        first = subprocess.Popen(command, cwd=ROOT, env=env)
        wait_for(lambda: jobs_for(org) == [("upload.check", "doing")])
        first.send_signal(signal.SIGKILL)
        first.wait()
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        c.execute("UPDATE procrastinate_workers SET last_heartbeat = now() - interval '1 hour'")

    second = subprocess.Popen(command, cwd=ROOT, env={**env, "SCK_WORKER_QUEUES": ""})
    try:
        with psycopg.connect(f"{SUPER}/{DB}") as c:  # what the ten-minute schedule would add
            c.execute(
                "INSERT INTO procrastinate_jobs (queue_name, task_name, args, status) "
                "VALUES ('critical', 'system.retry_stalled', '{\"timestamp\": 0}', 'todo')"
            )
        wait_for(lambda: jobs_for(org) == [])
    finally:
        second.send_signal(signal.SIGTERM)
        assert second.wait(20) == 0, "the worker stops cleanly"
    with session_scope(org) as db:
        assert db.scalar(text("SELECT status FROM core.uploads")) == "ready"
        accepted = "SELECT count(*) FROM core.audit_entries WHERE action = 'upload.accepted'"
        assert db.scalar(text(accepted)) == 1


def wait_for(check, seconds: float = 30) -> None:  # type: ignore[no-untyped-def]
    end = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.1)


def test_retries_stop() -> None:
    class Job:
        attempts = 0

    waits = []
    while (d := Backoff().get_retry_decision(exception=ValueError(), job=Job())) is not None:  # type: ignore[arg-type]
        waits.append(d)
        Job.attempts += 1
    assert len(waits) == 5


def test_mail_is_sealed_sent_once_and_cleared(as_role, org, monkeypatch) -> None:
    c = as_role("client_admin")
    body = {
        "login_id": "m1",
        "display_name": "Mail Person",
        "roles": ["worker"],
        "email": "mail@example.com",
    }
    r = c("POST", "/api/users", json=body)
    assert r.json()["one_time_code"] is None, "the code goes by mail only"
    with session_scope(org) as db:
        message = db.query(MailMessage).one()
        assert "mail@example.com" not in (message.sealed_message or "")
        assert "Mail Person" in unseal(message.sealed_message or "")
    sent = []
    monkeypatch.setattr("app.adapters.mail.send_mail", lambda *a, **k: sent.append(a))
    for _ in range(2):
        tasks.send_mail(org, str(message.id))
    assert len(sent) == 1
    with session_scope(org) as db:
        row = db.query(MailMessage).one()
        assert (row.status, row.sealed_message) == ("sent", None)


def test_periodic_jobs_run_with_the_workers_own_rights(org) -> None:
    tasks.heartbeat(0)
    tasks.checkpoint(0)
    tasks.sweep(0)
    with session_scope("", worker_engine()) as db:
        assert db.scalar(text("SELECT count(*) FROM core.worker_heartbeats")) == 1


# --------------------------------------------------------------------------- uploads


def start(c, data: bytes = PNG, **change: object):  # type: ignore[no-untyped-def]
    body = {
        "kind": "image",
        "filename": "../../site photo.png",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    return c("POST", "/api/uploads", json=body | change)


def finish(c, r, data: bytes = PNG):  # type: ignore[no-untyped-def]
    started = r.json()
    etags = []
    for i, address in enumerate(started["urls"]):
        part = data[i * started["part_size"] : (i + 1) * started["part_size"]]
        put = httpx.put(address, content=part, timeout=60)
        assert put.status_code == 200, put.text
        etags.append(put.headers["etag"])
    path = f"/api/uploads/{started['upload']['id']}"
    done = c("POST", f"{path}/complete", json={"etags": etags})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "checking"
    tasks.check_upload(c.user.org, started["upload"]["id"])
    return c("GET", path).json()


def test_an_upload_is_checked_then_accepted(as_role, org) -> None:
    c = as_role("client_admin")
    r = start(c)
    assert r.status_code == 201, r.text
    assert r.json()["upload"]["filename"] == "site photo.png"
    done = finish(c, r)
    assert done["status"] == "ready"
    key = f"{org}/image/{hashlib.sha256(PNG).hexdigest()}.png"
    assert private_storage().size(key) == len(PNG)
    assert private_storage().size(f"{org}/quarantine/{done['id']}") is None
    link = private_storage().presign_download(key, 'a"b\r\nX: y.png')
    got = httpx.get(link)
    assert got.content == PNG
    assert got.headers["content-disposition"] == 'attachment; filename="a_b__X_ y.png"'


def test_a_file_in_two_parts(as_role) -> None:
    data = b"\x89PNG\r\n\x1a\n" + os.urandom(uploads.PART + 10)
    c = as_role("client_admin")
    r = start(c, data)
    assert len(r.json()["urls"]) == 2
    assert finish(c, r, data)["status"] == "ready"


@pytest.mark.parametrize(
    ("claimed", "sent", "reason"),
    [
        (PNG, PNG + b"x", "size_mismatch"),
        (PNG, PNG[:-1] + b"!", "hash_mismatch"),
        (b"<script>alert(1)</script>", b"<script>alert(1)</script>", "type_mismatch"),
    ],
)
def test_a_false_claim_is_rejected(claimed, sent, reason, as_role, org) -> None:
    c = as_role("client_admin")
    done = finish(c, start(c, claimed), sent)
    assert (done["status"], done["reason"]) == ("rejected", reason)
    assert private_storage().size(f"{org}/quarantine/{done['id']}") is None


def test_limits_types_and_rights_are_checked_before_anything_is_stored(as_role) -> None:
    c = as_role("client_admin")
    assert start(c, size=21 * 1024 * 1024).json()["code"] == "too_large"
    assert start(c, size=0).json()["code"] == "too_large"
    assert start(c, filename="a.svg").json()["code"] == "invalid_type"
    assert start(c, sha256="zz").json()["code"] == "invalid_hash"
    assert start(c, kind="document").status_code == 403
    assert start(as_role("worker")).status_code == 403


def test_nobody_else_can_use_an_upload(as_role, client) -> None:
    c = as_role("client_admin")
    path = f"/api/uploads/{start(c).json()['upload']['id']}"
    colleague, stranger = as_role("client_admin"), client()
    stranger.sign_in(make_user(make_org(), "client_admin"))
    for other in (colleague, stranger):
        assert other("GET", path).status_code == 404
        assert other("POST", f"{path}/complete", json={"etags": ["x"]}).status_code == 404


def test_a_signed_link_only_writes_its_own_key(as_role, org) -> None:
    r = start(as_role("client_admin"))
    address, upload_id = r.json()["urls"][0], r.json()["upload"]["id"]
    moved = address.replace(f"{org}/quarantine/{upload_id}", f"other-org/image/{upload_id}.png")
    assert moved != address
    assert httpx.put(moved, content=PNG).status_code == 403


def test_abandoned_uploads_expire(as_role, org) -> None:
    c = as_role("client_admin")
    upload_id = start(c).json()["upload"]["id"]
    with session_scope(org) as db:
        db.execute(text("UPDATE core.uploads SET created_at = now() - interval '25 hours'"))
    tasks.sweep(0)
    assert c("GET", f"/api/uploads/{upload_id}").json()["status"] == "expired"
