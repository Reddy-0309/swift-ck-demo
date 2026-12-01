"""Test fixtures. Set ``TEST_DATABASE_URL`` to run the suite against PostgreSQL."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="sck-tests-"))
os.environ.setdefault("SCK_ENVIRONMENT", "test")
os.environ["SCK_DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_TMP}/test.db")
os.environ["SCK_STORAGE_DIR"] = str(_TMP / "storage")
os.environ["SCK_SEED_DEMO_DATA"] = "false"
os.environ["SCK_BCRYPT_ROUNDS"] = "4"
os.environ["SCK_MIN_CELL_SIZE"] = "5"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.db import Base, SessionLocal, engine  # noqa: E402
from app.core.security import Principal  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import KnowledgeObject, ObjectVersion, User  # noqa: E402
from app.seed import STAFF, TENANT, seed  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _cleanup() -> Iterator[None]:
    yield
    engine.dispose()
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture()
def db() -> Iterator[Session]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = SessionLocal()
    try:
        yield session
        session.commit()
    finally:
        session.close()


@pytest.fixture()
def seeded(db: Session) -> Session:
    seed(db, with_activity=False)
    db.commit()
    return db


def principal(db: Session, username: str) -> Principal:
    user = db.scalar(select(User).where(User.username == username))
    assert user is not None, username
    return Principal(
        user_id=user.id,
        tenant_id=TENANT,
        home_org=user.tenant_id,
        display_name=user.display_name,
        roles=tuple(user.roles),
        work_role=user.work_role,
    )


def version_of(db: Session, object_key: str, state: str | None = None) -> ObjectVersion:
    stmt = (
        select(ObjectVersion)
        .join(KnowledgeObject)
        .where(KnowledgeObject.object_key == object_key)
        .order_by(ObjectVersion.version.desc())
    )
    if state:
        stmt = stmt.where(ObjectVersion.state == state)
    version = db.scalar(stmt)
    assert version is not None, object_key
    return version


@pytest.fixture()
def client(seeded: Session) -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


def login(client: TestClient, username: str) -> dict[str, str]:
    home = "swift" if username in STAFF else TENANT
    response = client.post(
        "/api/auth/login", json={"username": username, "password": "demo1234", "tenant_id": home}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}", "X-Org": TENANT}


PICKUP = "sop-dl-014.standard-parcel-pickup"
DAMAGED = "sop-dl-014.damaged-packaging-at-pickup"
COD = "sop-dl-014.cash-on-delivery-discrepancy-review"
ADDRESS = "sop-dl-014.address-mismatch-at-pickup"
CONVEYOR = "sop-mt-007.daily-inspection-of-conveyor-cv-1000"
