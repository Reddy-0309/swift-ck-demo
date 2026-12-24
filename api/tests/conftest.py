"""Tests run on PostgreSQL 16 and an S3 service. There is no SQLite mode and nothing is skipped.

Start both with ``docker compose -f docker-compose.test.yml up -d --wait`` from the root.
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import psycopg
import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

ROOT = Path(__file__).parents[1]
SUPER = os.environ.get("SCK_TEST_ADMIN_URL", "postgresql://postgres:devroot@127.0.0.1:55432")
S3 = os.environ.get("SCK_TEST_S3_ENDPOINT", "http://127.0.0.1:58333")
#: Each parallel test process (pytest -n) has its own database and buckets.
WORKER = os.environ.get("PYTEST_XDIST_WORKER", "gw0")
DB = f"swift_test_{WORKER}"
ROLE_PASSWORDS = {
    "SWIFT_OWNER_PASSWORD": "o",
    "SWIFT_APP_PASSWORD": "a",
    "SWIFT_WORKER_PASSWORD": "w",
    "SWIFT_CONTENT_PASSWORD": "c",
    "SWIFT_PORTFOLIO_PASSWORD": "p",
}
_host = urlsplit(SUPER)
PEM = Ed25519PrivateKey.generate().private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())


def url(role: str, db: str = DB) -> str:
    password = ROLE_PASSWORDS[f"{role.upper()}_PASSWORD"]
    return f"postgresql://{role}:{password}@{_host.hostname}:{_host.port}/{db}"


ENV = {
    "SCK_ENVIRONMENT": "test",
    "SCK_DATABASE_URL": url("swift_app"),
    "SCK_WORKER_DATABASE_URL": url("swift_worker"),
    "SCK_PORTFOLIO_DATABASE_URL": url("swift_portfolio"),
    "SCK_MIGRATION_DATABASE_URL": url("swift_owner"),
    "SCK_JWT_SECRET": base64.b64encode(os.urandom(48)).decode(),
    "SCK_HOST_KEY_PEPPER": base64.b64encode(os.urandom(48)).decode(),
    "SCK_FERNET_KEY": Fernet.generate_key().decode(),
    "SCK_PACKAGE_SIGNING_PRIVATE_KEY": base64.b64encode(PEM).decode(),
    "SCK_APP_ORIGIN": "https://app.test",
    "SCK_CONTENT_DOMAIN": "content.test",
    "SCK_TRUSTED_PROXY_HOPS": "1",
    "SCK_S3_ENDPOINT": S3,
    "SCK_S3_ACCESS_KEY": os.environ.get("SCK_TEST_S3_ACCESS_KEY", "devkey"),
    "SCK_S3_SECRET_KEY": os.environ.get("SCK_TEST_S3_SECRET_KEY", "devsecret-devsecret"),
    "SCK_S3_BUCKET_PRIVATE": f"test-private-{WORKER}",
    "SCK_S3_BUCKET_AUDIT": f"test-audit-{WORKER}",
    "SCK_S3_BUCKET_CONTENT": f"test-content-{WORKER}",
    "SCK_CONTENT_DATABASE_URL": url("swift_content"),
}
for name in [n for n in os.environ if n.startswith("SCK_") and not n.startswith("SCK_TEST_")]:
    del os.environ[name]
os.environ.update(ENV)

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.adapters.storage import audit_storage, content_storage, private_storage  # noqa: E402
from app.core.db import app_engine, session_scope  # noqa: E402
from app.core.security import hash_password, new_totp_secret, seal, totp_at, utcnow  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Organisation, StaffAssignment, TotpDevice, User  # noqa: E402

PASSWORD = "correct-horse-battery-9"
HASH = hash_password(PASSWORD)
ORIGIN = {"Origin": "https://app.test"}


def prepare_database(name: str) -> None:
    with psycopg.connect(f"{SUPER}/postgres", autocommit=True) as c:
        c.execute("SELECT pg_advisory_lock(20260)")  # roles belong to the whole server
        c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        c.execute(f'CREATE DATABASE "{name}"')
        env = {
            **os.environ,
            **ROLE_PASSWORDS,
            "PGHOST": str(_host.hostname),
            "PGPORT": str(_host.port),
            "PGPASSWORD": str(_host.password),
            "POSTGRES_USER": str(_host.username),
            "POSTGRES_DB": name,
        }
        script = ROOT.parent / "infra/postgres/01-roles.sh"
        subprocess.run(["sh", str(script)], env=env, check=True, capture_output=True)


def alembic(name: str, *args: str) -> str:
    env = {**os.environ, "SCK_MIGRATION_DATABASE_URL": url("swift_owner", name)}
    done = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout + done.stderr


@pytest.fixture(scope="session", autouse=True)
def _services() -> Iterator[None]:
    prepare_database(DB)
    alembic(DB, "upgrade", "head")
    for storage in (private_storage(), audit_storage(), content_storage()):
        if not storage.ready():
            storage.client.create_bucket(Bucket=storage.bucket)
    with session_scope("swift") as db:
        db.add(Organisation(id="swift", kind="swift", name="Swift", region="ap-south-1"))
    yield
    app_engine().dispose()


@dataclass
class Client:
    """A browser: its own cookies, address and token."""

    http: TestClient
    token: str = ""
    org: str = ""
    ip: str = field(default_factory=lambda: f"10.{uuid.uuid4().int % 250}.{time.time_ns() % 9999}")

    def __call__(self, method: str, path: str, **kw: object) -> httpx.Response:
        headers = {**ORIGIN, "X-Forwarded-For": self.ip}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.org:
            headers["X-Org"] = self.org
        headers |= kw.pop("headers", {})  # type: ignore[arg-type,operator]
        return self.http.request(method, path, headers=headers, **kw)  # type: ignore[arg-type]

    def sign_in(self, user: Made, password: str = PASSWORD) -> httpx.Response:
        r = self(
            "POST",
            "/api/auth/login",
            json={"org": user.org, "login": user.login, "password": password},
        )
        if r.status_code == 200 and r.json()["step"] == "mfa":
            r2 = self(
                "POST",
                "/api/auth/mfa/verify",
                json={"challenge": r.json()["challenge"], "code": user.next_code()},
            )
            assert r2.status_code == 200, r2.text
            self.token = r2.json()["access_token"]
        elif r.status_code == 200 and r.json()["step"] == "done":
            self.token = r.json()["token"]["access_token"]
        return r


@dataclass
class Made:
    id: uuid.UUID
    org: str
    login: str
    totp: str | None = None
    used: int = 0

    def next_code(self) -> str:
        """A code that has not been used: the window accepts one step either side of now."""
        assert self.totp
        # Near the end of a step the oldest accepted code could expire before the API checks it.
        oldest = int(time.time() + 5) // 30 - 1
        step = max(oldest, self.used + 1)
        self.used = step
        return totp_at(self.totp, step)


@pytest.fixture(scope="session")
def app():  # type: ignore[no-untyped-def]
    return create_app()


@pytest.fixture
def client(app):  # type: ignore[no-untyped-def]
    def make() -> Client:
        return Client(TestClient(app, base_url="https://app.test", raise_server_exceptions=False))

    return make


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    from tests.security.threats import ids

    named = ids()
    for item in items:
        if item.nodeid.partition("[")[0] in named:
            item.add_marker("security")


def make_org(**kw: object) -> str:
    org_id = f"t-{uuid.uuid4().hex[:12]}"
    with session_scope(org_id) as db:
        db.add(
            Organisation(
                **{"id": org_id, "kind": "client", "name": org_id, "region": "ap-south-1", **kw}
            )
        )
    return org_id


def make_user(org: str, *roles: str, **kw: object) -> Made:
    login = str(kw.pop("login_id", f"u-{uuid.uuid4().hex[:10]}"))
    row = User(
        **{
            "id": uuid.uuid4(),
            "tenant_id": org,
            "login_id": login,
            "display_name": "Test Person",
            "roles": list(roles) or ["worker"],
            "status": "active",
            "password_hash": HASH,
            **kw,
        }
    )
    secret = new_totp_secret() if "admin" in roles else None
    with session_scope(org) as db:
        db.add(row)
        db.flush()
        if secret:
            db.add(
                TotpDevice(
                    tenant_id=org, user_id=row.id, sealed_secret=seal(secret), confirmed_at=utcnow()
                )
            )
    return Made(row.id, org, login, secret)


def assign(user: Made, *orgs: str) -> None:
    with session_scope("swift") as db:
        db.add_all(
            StaffAssignment(tenant_id="swift", user_id=user.id, client_id=o, created_at=utcnow())
            for o in orgs
        )


@pytest.fixture
def one_window(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Holds the clock of the request limits still.

    They slide, so when a minute ends in the middle of a test, the limit rightly allows one more.
    """
    now = time.time()
    monkeypatch.setattr("app.services.limits.time", SimpleNamespace(time=lambda: now))


@pytest.fixture
def org() -> str:
    return make_org()


@pytest.fixture
def as_role(client, org):  # type: ignore[no-untyped-def]
    """A signed-in person with these roles, in the test's own organisation (or Swift)."""

    def make(*roles: str, tenant: str = "") -> Client:
        c = client()
        user = make_user(tenant or org, *roles)
        assert c.sign_in(user).status_code == 200
        c.user = user
        return c

    return make


@pytest.fixture
def team(client):  # type: ignore[no-untyped-def]
    from tests.team import Team

    return Team(client)


@pytest.fixture
def studio(client):  # type: ignore[no-untyped-def]
    from tests.studio import Studio

    return Studio(client)


@pytest.fixture
def school(client):  # type: ignore[no-untyped-def]
    from tests.school import School

    return School(client)
