"""Many requests at once: nobody waits for ever, and a full process says so."""

from __future__ import annotations

import asyncio
import time

import httpx
from fastapi import FastAPI

from app.core.db import AT_ONCE, SLOW_AT_ONCE, app_engine
from app.core.http import Gate, install
from tests.conftest import ORIGIN, make_org, make_user


def test_there_are_more_connections_than_requests_inside() -> None:
    pool = app_engine().pool
    assert pool.size() == AT_ONCE + SLOW_AT_ONCE  # type: ignore[attr-defined]
    assert pool._max_overflow > 0  # type: ignore[attr-defined]


def test_a_crowd_does_not_block_the_service(client, app) -> None:
    """Every request holds a connection while its answer waits for a thread. See ``Gate``."""
    org = make_org()
    one = client()
    assert one.sign_in(make_user(org)).status_code == 200

    async def crowd() -> list[int]:
        headers = {**ORIGIN, "Authorization": f"Bearer {one.token}"}
        transport = httpx.ASGITransport(app)
        async with httpx.AsyncClient(
            transport=transport, base_url="https://app.test", headers=headers, timeout=60
        ) as http:
            got = await asyncio.gather(*(http.get("/api/learn") for _ in range(400)))
        return [r.status_code for r in got]

    began = time.monotonic()
    codes = asyncio.run(crowd())
    assert set(codes) == {200}
    # The pool gives up after 30 seconds, so this is where a blocked service shows.
    assert time.monotonic() - began < 25


def test_a_full_process_says_so_and_still_answers_health_checks() -> None:
    app = FastAPI()
    held = asyncio.Event()

    @app.get("/slow")
    async def slow() -> str:
        await held.wait()
        return "done"

    @app.get("/api/health/live")
    async def live() -> str:
        return "ok"

    @app.get("/other/system")
    async def other() -> str:
        return "ok"

    app.add_middleware(Gate, at_once=1, slow=("/other",), patience=0.1)
    install(app, {})

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="https://app.test"
        ) as http:
            first = asyncio.create_task(http.get("/slow"))
            await asyncio.sleep(0.05)
            refused = await http.get("/slow")
            assert refused.status_code == 503
            assert refused.json()["code"] == "unavailable"
            assert refused.headers["Retry-After"] == "5"
            assert (await http.get("/api/health/live")).status_code == 200
            assert (await http.get("/other/system")).status_code == 200, "a place of its own"
            held.set()
            assert (await first).status_code == 200
            assert (await http.get("/slow")).status_code == 200, "its place is free again"

    asyncio.run(run())
