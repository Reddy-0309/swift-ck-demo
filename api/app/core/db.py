"""Sessions that always know their tenant.

``after_begin`` sets the tenant for every transaction, so a commit or rollback in the middle of a
request cannot leave a connection pointing at nobody, or at somebody else.
``before_commit`` writes queued audit entries last, which keeps the chain-head lock short.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import ORG_ID, get_settings
from app.core.errors import DomainError

TENANT_ID = re.compile(rf"^{ORG_ID}$")
_SET = text("SELECT set_config('app.current_tenant', :tid, true)")


class TenantSession(Session):
    @property
    def tenant_id(self) -> str:
        return str(self.info.get("tenant_id", ""))


def driver_url(url: str) -> str:
    return re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", url)


def build_engine(url: str, **kw: Any) -> Engine:
    return create_engine(
        driver_url(url),
        pool_pre_ping=True,
        pool_size=kw.pop("pool_size", 10),
        max_overflow=10,
        connect_args={
            "options": "-c timezone=UTC -c statement_timeout=30000 -c lock_timeout=10000"
        },
        **kw,
    )


#: Requests that one API process works on together. The others wait in ``app.core.http.Gate``.
#: Measured with ``benchmarks.load``: the threads of a process take turns, and with 20 of them each
#: waits so long for its turn that the same load takes seconds instead of a tenth of one.
AT_ONCE = 6
#: As many again of those that wait for another system, such as a client's sign-in service.
SLOW_AT_ONCE = 4


@lru_cache
def app_engine() -> Engine:
    # One connection for each request. The overflow is for the short second ones (request limits),
    # which would otherwise wait for a connection that a waiting request holds.
    url = get_settings().database_url.get_secret_value()
    return build_engine(url, pool_size=AT_ONCE + SLOW_AT_ONCE)


@lru_cache
def worker_engine() -> Engine:
    s = get_settings()
    return build_engine(
        s.worker_database_url.get_secret_value() or s.database_url.get_secret_value()
    )


@lru_cache
def portfolio_engine() -> Engine | None:
    url = get_settings().portfolio_database_url.get_secret_value()
    if not url:
        return None
    return build_engine(url, pool_size=2, execution_options={"postgresql_readonly": True})


_factory = sessionmaker(class_=TenantSession, expire_on_commit=False)


@event.listens_for(TenantSession, "after_begin")
def _apply_tenant(session: Session, _tx: Any, connection: Any) -> None:
    connection.execute(_SET, {"tid": session.info.get("tenant_id", "")})


@event.listens_for(TenantSession, "before_commit")
def _flush_audit(session: Session) -> None:
    if session.info.get("audit_queue"):
        from app.core.audit import write_queued

        assert isinstance(session, TenantSession)
        write_queued(session)


@event.listens_for(TenantSession, "after_rollback")
def _drop_audit(session: Session) -> None:
    session.info.pop("audit_queue", None)


def new_session(tenant_id: str, engine: Engine | None = None) -> TenantSession:
    if tenant_id and not TENANT_ID.match(tenant_id):
        tenant_id = ""  # an impossible id behaves like an unknown one: no rows
    return _factory(bind=engine or app_engine(), info={"tenant_id": tenant_id})


@contextmanager
def session_scope(tenant_id: str, engine: Engine | None = None) -> Iterator[TenantSession]:
    db = new_session(tenant_id, engine)
    try:
        yield db
        db.commit()
    except DomainError as exc:
        if exc.persist:
            db.commit()  # the refusal itself is worth keeping, for example a failed sign-in
        else:
            db.rollback()
        raise
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def tenant_scope(db: TenantSession, tenant_id: str) -> Iterator[None]:
    """Work in another tenant inside the same transaction, after the caller has authorised it."""
    before = db.tenant_id
    db.flush()
    db.info["tenant_id"] = tenant_id
    db.execute(_SET, {"tid": tenant_id})
    try:
        yield
        db.flush()
    finally:
        db.info["tenant_id"] = before
        if db.is_active:
            db.execute(_SET, {"tid": before})
