"""The service targets of docs/PRD.md §9: 50 organisations, 50,000 learners, 2,000 at work at once.

    uv run python -m benchmarks.load [--gate] [--minutes 3] [--workers 2]

Requests start when the clock says so, whether or not earlier ones have been answered, and the time
counts from that moment. A slow service therefore cannot hide by slowing down its callers.
"""

from __future__ import annotations

import os

os.environ["PYTEST_XDIST_WORKER"] = "load"  # a database of its own

import argparse
import asyncio
import json
import logging
import random
import statistics
import subprocess
import sys
import time
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import psycopg
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.adapters.storage import audit_storage, content_storage, private_storage
from app.core.db import session_scope
from app.core.security import AccessClaims, issue_access, utcnow
from app.main import create_app
from app.models import Organisation, User, UserSession
from benchmarks.library import Library, filler, read
from tests.conftest import (
    DB,
    ENV,
    HASH,
    ORIGIN,
    PASSWORD,
    ROOT,
    SUPER,
    Client,
    alembic,
    prepare_database,
)  # fmt: skip
from tests.school import School, lesson, scorm

HERE = Path(__file__).parent
ORGS, LEARNERS, AT_WORK, EVENTS = 50, 1000, 2000, 10
TARGET_MS = 500
GUIDES = "/api/knowledge/guides?language=en"


@dataclass
class Place:
    org: str
    course: str
    step: str
    lead: str = ""


@dataclass
class Learner:
    place: Place
    token: str
    launch: str = ""


@dataclass
class Tally:
    ms: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    wrong: Counter[str] = field(default_factory=Counter)
    late: list[float] = field(default_factory=list)


# ---------------------------------------------------------------------------- the data


def place(app: Any, guides: list[dict[str, Any]]) -> Place:
    library = Library()
    library.load(guides)
    school = School(lambda: Client(TestClient(app, base_url="https://app.test")))
    school.org = library.org
    pack = school.package(scorm())
    course = school.live(
        lesson(), {"title": "Pump", "body": {"kind": "package"}, "courseware_id": pack["id"]}
    )
    step = course["published"]["steps"][1]["id"]
    return Place(library.org, course["id"], step)


def crowd(c: psycopg.Connection[Any], p: Place) -> None:
    """A thousand learners who all take the course, and what they asked in the last months."""
    c.execute(
        "INSERT INTO core.users (id, tenant_id, actor_ref, login_id, display_name, password_hash,"
        " roles, status, is_minor, language, work_role, created_at, updated_at, row_version)"
        " SELECT gen_random_uuid(), %(t)s, gen_random_uuid(), 'load-' || n, 'Load Person ' || n,"
        " %(h)s, ARRAY['worker'], 'active', false, 'en', 'operator', now(), now(), 1"
        " FROM generate_series(1, %(n)s) n",
        {"t": p.org, "h": HASH, "n": LEARNERS},
    )
    c.execute(
        "INSERT INTO core.enrolments (id, tenant_id, user_id, course_id, version_id, source,"
        " started_at, created_at, updated_at)"
        " SELECT gen_random_uuid(), u.tenant_id, u.id, v.course_id, v.id, 'staff',"
        " now() - interval '9 days', now() - interval '9 days', now() - interval '9 days'"
        " FROM core.users u JOIN core.course_versions v ON v.tenant_id = u.tenant_id"
        " AND v.course_id = %(c)s AND v.state = 'published'"
        " WHERE u.tenant_id = %(t)s AND u.login_id LIKE 'load-%%'",
        {"t": p.org, "c": p.course},
    )
    c.execute(
        "INSERT INTO core.knowledge_events (id, tenant_id, schema_version, event_name, actor, at,"
        " channel, context, object_id, object_version, language, outcome)"
        " SELECT gen_random_uuid(), u.tenant_id, '1.0', 'knowledge.viewed', u.actor_ref::text,"
        " now() - random() * interval '90 days', 'app', '{\"asked\": \"keys\"}',"
        " v.guide_id::text, v.number, 'en', 'answer'"
        " FROM core.users u CROSS JOIN generate_series(1, %(n)s)"
        " CROSS JOIN LATERAL (SELECT guide_id, number FROM core.guide_versions"
        "  WHERE tenant_id = u.tenant_id LIMIT 1) v"
        " WHERE u.tenant_id = %(t)s AND u.login_id LIKE 'load-%%'",
        {"t": p.org, "n": EVENTS},
    )


def signed_in(p: Place, whom: str, count: int) -> list[str]:
    """Sessions made without 2,000 sign-ins, which "sign in" measures at its own rate."""
    now, out = utcnow(), []
    with session_scope(p.org) as db:
        found = db.scalars(
            select(User.id)
            .where(User.tenant_id == p.org, text(whom))
            .order_by(User.id)
            .limit(count)
        )
        for user_id in list(found):
            sid = uuid.uuid4()
            db.add(
                UserSession(
                    id=sid, tenant_id=p.org, user_id=user_id, refresh_hash=uuid.uuid4().hex * 2,
                    rotated_at=now, created_at=now, last_seen_at=now, authenticated_at=now,
                    expires_at=now + timedelta(days=1),
                )
            )  # fmt: skip
            token, _ = issue_access(AccessClaims(str(user_id), p.org, str(sid)))
            out.append(token)
    return out


def earlier() -> list[Place]:
    """The data of the last run, for measuring again after a change."""
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        rows = c.execute(
            "SELECT v.tenant_id, v.course_id::text, s.id::text FROM core.course_versions v"
            " JOIN core.course_steps s ON s.tenant_id = v.tenant_id AND s.version_id = v.id"
            " WHERE v.state = 'published' AND s.courseware_id IS NOT NULL"
        ).fetchall()
    return [Place(*row) for row in rows]


def prepare() -> list[Place]:
    prepare_database(DB)
    alembic(DB, "upgrade", "head")
    for storage in (private_storage(), audit_storage(), content_storage()):
        if not storage.ready():
            storage.client.create_bucket(Bucket=storage.bucket)
    with session_scope("swift") as db:
        db.add(Organisation(id="swift", kind="swift", name="Swift", region="ap-south-1"))
    app, whole = create_app(), read()["guides"]
    with ThreadPoolExecutor(4) as pool:
        places = list(
            pool.map(
                lambda n: place(app, [*whole, *filler(300)] if n == 0 else whole[:8]), range(ORGS)
            )
        )
    with psycopg.connect(f"{SUPER}/{DB}", autocommit=True) as c:
        for p in places:
            crowd(c, p)
        c.execute("ANALYZE")
    return places


def people(places: list[Place]) -> list[Learner]:
    for p in places:
        (p.lead,) = signed_in(p, "'learning_lead' = ANY(roles)", 1)
    learners = [
        Learner(p, token)
        for p in places
        for token in signed_in(p, "login_id LIKE 'load-%'", AT_WORK // ORGS)
    ]
    random.shuffle(learners)
    return learners


# ---------------------------------------------------------------------------- the callers


@dataclass
class Answer:
    status_code: int
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body)


async def ask(port: int, method: str, path: str, headers: dict[str, str], body: Any) -> Answer:
    """One request on a connection of its own, as nginx sends them.

    The pool of httpx looks through everything that waits whenever a request ends. Under load that
    took more time than the service did, and was counted as the service's.
    """
    data = b"" if body is None else json.dumps(body).encode()
    head = [f"{method} {path} HTTP/1.1", "Host: 127.0.0.1", "Connection: close",
            "Content-Type: application/json", f"Content-Length: {len(data)}",
            *(f"{k}: {v}" for k, v in headers.items())]  # fmt: skip
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        writer.write("\r\n".join(head).encode() + b"\r\n\r\n" + data)
        top, _, rest = (await reader.read()).partition(b"\r\n\r\n")
        if not top.startswith(b"HTTP/1.1 "):
            raise ConnectionError("no answer")
        return Answer(int(top[9:12]), rest)
    finally:
        writer.close()


class Callers:
    def __init__(self, port: int, places: list[Place], learners: list[Learner]) -> None:
        self.places, self.learners, self.tally = places, learners, Tally()
        self.port = port

    async def call(
        self, name: str, method: str, path: str, token: str, due: float, json: Any = None
    ) -> Answer | None:
        # Each learner has an address of their own.
        address = f"10.{hash(token) % 250}.{hash(token) // 250 % 250}.{hash(token) // 62500 % 250}"
        headers = {**ORIGIN, "X-Forwarded-For": address}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            self.tally.late.append((time.perf_counter() - due) * 1000)
            async with asyncio.timeout(30):
                r = await ask(self.port, method, path, headers, json)
        except (OSError, TimeoutError) as exc:
            self.tally.wrong[f"{name}: {type(exc).__name__}"] += 1
            return None
        self.tally.ms[name].append((time.perf_counter() - due) * 1000)
        if r.status_code >= 400:
            self.tally.wrong[f"{name}: {r.status_code} {r.body[:120]!r}"] += 1
        return r

    async def open_package(self, x: Learner, due: float) -> None:
        path = f"/api/learn/courses/{x.place.course}/steps/{x.place.step}/launch"
        r = await self.call("open a package", "POST", path, x.token, due, json={"fresh": False})
        if r is not None and r.status_code == 201:
            x.launch = r.json()["id"]

    async def beat(self, n: int, due: float) -> None:
        x = self.learners[n % len(self.learners)]
        await self.call("heartbeat", "POST", f"/api/launches/{x.launch}/beat", x.token, due)

    async def courses(self, _: int, due: float) -> None:
        await self.call("my courses", "GET", "/api/learn", self.one().token, due)

    async def course(self, _: int, due: float) -> None:
        x = self.one()
        await self.call("a course", "GET", f"/api/learn/courses/{x.place.course}", x.token, due)

    async def me(self, _: int, due: float) -> None:
        await self.call("who am I", "GET", "/api/me", self.one().token, due)

    async def guides(self, _: int, due: float) -> None:
        await self.call("list of guides", "GET", GUIDES,
                        self.one().token, due)  # fmt: skip

    async def resolve(self, n: int, due: float) -> None:
        x = self.one()
        words = ("how do I clean a spill", "pump pressure is high", "the label is damaged")
        body = {
            "contract_version": "1.0", "host_app_id": "swift-app", "host_version": "load",
            "request_id": str(uuid.uuid4()), "tenant_id": x.place.org, "language": "en",
            "query": words[n % len(words)],
        }  # fmt: skip
        await self.call("a question", "POST", "/api/knowledge/resolve", x.token, due, json=body)

    async def sign_in(self, n: int, due: float) -> None:
        org = self.places[n % len(self.places)].org
        body = {"org": org, "login": f"load-{LEARNERS - n // len(self.places)}",
                "password": PASSWORD}  # fmt: skip
        await self.call("sign in", "POST", "/api/auth/login", "", due, json=body)

    async def report(self, n: int, due: float) -> None:
        lead = self.places[n % len(self.places)].lead
        await self.call("impact report", "GET", "/api/impact", lead, due)

    def one(self) -> Learner:
        return random.choice(self.learners)  # noqa: S311

    async def at_rate(self, action: Any, per_second: float, seconds: float) -> None:
        begin, running = time.perf_counter(), set()
        for n in range(int(per_second * seconds)):
            due = begin + n / per_second
            if (wait := due - time.perf_counter()) > 0:
                await asyncio.sleep(wait)
            task = asyncio.create_task(action(n, due))
            running.add(task)
            task.add_done_callback(running.discard)
        await asyncio.gather(*running)


async def drive(
    port: int, places: list[Place], learners: list[Learner], seconds: float, times: float
) -> Tally:
    callers = Callers(port, places, learners)

    async def opening(n: int, due: float) -> None:
        await callers.open_package(learners[n], due)

    await callers.at_rate(opening, 40, len(learners) / 40)
    ramp = callers.tally
    if ramp.wrong:
        raise SystemExit(f"packages did not open: {ramp.wrong.most_common(5)}")
    callers.tally = Tally()
    callers.tally.ms["open a package"] = ramp.ms["open a package"]
    rates = {
        callers.beat: AT_WORK / 30, callers.courses: 15, callers.course: 15, callers.me: 15,
        callers.guides: 5, callers.resolve: 20, callers.sign_in: 3.4, callers.report: 0.5,
    }  # fmt: skip
    await asyncio.gather(*(callers.at_rate(a, r * times, seconds) for a, r in rates.items()))
    return callers.tally


def share(values: list[float], part: float) -> float:
    return statistics.quantiles(values, n=100)[int(part * 100) - 1]


def main() -> int:
    p = argparse.ArgumentParser(prog="python -m benchmarks.load")
    p.add_argument("--gate", action="store_true", help="fail when the target is missed")
    p.add_argument("--minutes", type=float, default=3)
    p.add_argument("--times", type=float, default=1, help="so many times the target load")
    p.add_argument("--workers", type=int, default=4, help="processes of the API")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--again", action="store_true", help="use the data of the last run")
    args = p.parse_args()
    logging.disable(logging.INFO)
    began = time.perf_counter()
    places = earlier() if args.again else prepare()
    learners = people(places)
    print(f"prepared in {time.perf_counter() - began:.0f} s", flush=True)
    server = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "uvicorn", "--factory", "app.main:create_app", "--port",
         str(args.port), "--workers", str(args.workers), "--no-access-log",
         "--no-proxy-headers"],
        cwd=ROOT, env={**os.environ, **ENV}, stdout=subprocess.DEVNULL,
    )  # fmt: skip
    base = f"http://127.0.0.1:{args.port}"
    try:
        for _ in range(100):
            try:
                httpx.get(f"{base}/api/health/live")
                break
            except httpx.TransportError:
                time.sleep(0.2)
        seconds = args.minutes * 60
        tally = asyncio.run(drive(args.port, places, learners, seconds, args.times))
    finally:
        server.terminate()
        server.wait()
    steady = [x for name, all_ in tally.ms.items() if name != "open a package" for x in all_]
    lines = [
        "# Load", "",
        f"{ORGS} organisations, {ORGS * LEARNERS:,} learners, {AT_WORK:,} at work at once,"
        f" {ORGS * LEARNERS * EVENTS:,} earlier events. {args.workers} API processes;"
        f" the database, the API and the callers shared {os.cpu_count()} processors."
        f" {len(steady) / seconds:.0f} requests per second for {args.minutes:g} minutes.", "",
        "| Request | Count | Half within | 95% within | 99% within |",
        "|---|---|---|---|---|",
    ]  # fmt: skip
    for name, all_ in sorted(tally.ms.items(), key=lambda i: -len(i[1])):
        cells = (f"{share(all_, q):.0f} ms" for q in (0.5, 0.95, 0.99))
        lines.append(f"| {name} | {len(all_):,} | {' | '.join(cells)} |")
    total = share(steady, 0.95)
    lines += ["", f"All steady requests: 95% within {total:.0f} ms (target {TARGET_MS} ms)."
              f" Failed: {sum(tally.wrong.values())}."]  # fmt: skip
    late = share(tally.late, 0.95)
    lines += [f"The callers themselves started 95% within {late:.0f} ms of their time."]
    lines += [f"- {n} × {what}" for what, n in tally.wrong.most_common(10)]
    text = "\n".join(lines) + "\n"
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results/load.md").write_text(text, "utf-8")
    print(text)
    return 1 if args.gate and (total > TARGET_MS or tally.wrong) else 0


if __name__ == "__main__":
    sys.exit(main())
