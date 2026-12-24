from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from app.core import audit
from app.core.db import session_scope
from app.services import checkpoints
from tests.conftest import DB, SUPER, make_org


def write(org: str, n: int = 1) -> None:
    with session_scope(org) as db:
        for i in range(n):
            audit.record(
                db,
                "org.updated",
                entity_type="organisation",
                entity_id=org,
                actor_ref=None,
                fields=[f"f{i}"],
            )


def tamper(sql: str, org: str) -> None:
    """As a database superuser, the strongest attacker the chain has to show up."""
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        c.execute(sql, {"org": org})


def test_concurrent_writers_make_one_unbroken_chain() -> None:
    org = make_org()
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: write(org, 3), range(20)))
    with session_scope(org) as db:
        result = audit.verify(db)
    assert result.ok, result.problem
    assert result.entries == 60


@pytest.mark.parametrize(
    ("sql", "problem"),
    [
        (
            """UPDATE core.audit_entries SET details = '{"fields": ["x"]}'
               WHERE tenant_id = %(org)s AND seq = 2""",
            "entry 2 was changed",
        ),
        (
            "UPDATE core.audit_entries SET at = at + interval '1 day' "
            "WHERE tenant_id = %(org)s AND seq = 3",
            "entry 3 was changed",
        ),
        ("DELETE FROM core.audit_entries WHERE tenant_id = %(org)s AND seq = 2", "2 is missing"),
        (
            "UPDATE core.audit_entries SET seq = CASE seq WHEN 2 THEN 103 WHEN 3 THEN 2 END "
            "WHERE tenant_id = %(org)s AND seq IN (2, 3)",
            "entry 2 was changed",
        ),
        ("DELETE FROM core.audit_entries WHERE tenant_id = %(org)s AND seq = 4", "newest entries"),
    ],
    ids=["edited", "backdated", "removed", "reordered", "truncated"],
)
def test_tampering_is_found(sql: str, problem: str) -> None:
    org = make_org()
    write(org, 4)
    tamper(sql, org)
    with session_scope(org) as db:
        result = audit.verify(db)
    assert not result.ok
    assert problem in (result.problem or "")


def test_a_checkpoint_finds_a_chain_that_was_cut_and_whose_head_was_rewound() -> None:
    org = make_org()
    write(org, 4)
    with session_scope(org) as db:
        assert checkpoints.write(db)
        assert checkpoints.verify(db).ok
    tamper("DELETE FROM core.audit_entries WHERE tenant_id = %(org)s AND seq > 2", org)
    tamper(
        "UPDATE core.audit_heads h SET seq = 2, entry_hash = (SELECT entry_hash FROM "
        "core.audit_entries e WHERE e.tenant_id = h.tenant_id AND e.seq = 2) "
        "WHERE tenant_id = %(org)s",
        org,
    )
    with session_scope(org) as db:
        assert audit.verify(db).ok, "the database alone cannot show this"
        assert "before the checkpoint" in (checkpoints.verify(db).problem or "")


def rewind(org: str, seq: int) -> None:
    """What restoring yesterday's backup does to one organisation."""
    tamper(f"DELETE FROM core.audit_entries WHERE tenant_id = %(org)s AND seq > {seq}", org)
    tamper(
        f"UPDATE core.audit_heads h SET seq = {seq}, entry_hash = (SELECT entry_hash FROM "
        f"core.audit_entries e WHERE e.tenant_id = h.tenant_id AND e.seq = {seq}) "
        "WHERE tenant_id = %(org)s",
        org,
    )


def test_a_restore_is_recorded_and_the_chain_can_be_checked_again() -> None:
    org = make_org()
    write(org, 2)
    with session_scope(org) as db:
        checkpoints.write(db)
    write(org, 3)
    with session_scope(org) as db:
        checkpoints.write(db)
        assert checkpoints.restored(db) == 0, "nothing is lost, so nothing is recorded"
    rewind(org, 3)
    with session_scope(org) as db:
        assert not checkpoints.verify(db).ok
        assert checkpoints.restored(db) == 5
    with session_scope(org) as db:
        assert checkpoints.restored(db) == 0
        assert checkpoints.verify(db).ok
    write(org, 4)
    with session_scope(org) as db:
        checkpoints.write(db)
        assert checkpoints.verify(db) == audit.verify(db)
    # The marker does not cover anything that is cut later.
    rewind(org, 6)
    with session_scope(org) as db:
        assert "before the checkpoint" in (checkpoints.verify(db).problem or "")


def test_a_restore_that_is_not_in_the_trail_is_a_problem() -> None:
    org = make_org()
    write(org, 4)
    with session_scope(org) as db:
        checkpoints.write(db)
    rewind(org, 2)
    with pytest.raises(RuntimeError), session_scope(org) as db:
        checkpoints.restored(db)
        raise RuntimeError
    with session_scope(org) as db:
        assert "not in the audit trail" in (checkpoints.verify(db).problem or "")
        assert checkpoints.restored(db) == 4, "running it again finishes it"
    with session_scope(org) as db:
        assert checkpoints.verify(db).ok


def test_a_rebuilt_history_differs_from_the_checkpoint() -> None:
    org = make_org()
    write(org, 2)
    with session_scope(org) as db:
        checkpoints.write(db)
    tamper("DELETE FROM core.audit_entries WHERE tenant_id = %(org)s", org)
    tamper("DELETE FROM core.audit_heads WHERE tenant_id = %(org)s", org)
    write(org, 3)
    with session_scope(org) as db:
        assert "differs from the checkpoint" in (checkpoints.verify(db).problem or "")


def test_a_rolled_back_change_leaves_no_entry() -> None:
    org = make_org()
    with pytest.raises(RuntimeError), session_scope(org) as db:
        audit.record(
            db, "org.updated", entity_type="x", entity_id="y", actor_ref=None, fields=["a"]
        )
        raise RuntimeError
    with session_scope(org) as db:
        assert audit.verify(db).entries == 0


@pytest.mark.parametrize(
    ("action", "details"),
    [
        ("made.up", {}),
        ("org.updated", {"email": "a@b.in"}),
        ("org.updated", {"fields": "x" * 200}),
        ("org.updated", {"fields": {"nested": 1}}),
    ],
)
def test_undeclared_details_are_refused(action: str, details: dict[str, object]) -> None:
    with pytest.raises(ValueError), session_scope(make_org()) as db:
        audit.record(db, action, entity_type="x", entity_id="y", actor_ref=None, **details)


def test_the_api_pages_and_verifies(as_role, org) -> None:
    write(org, 5)
    c = as_role("client_admin")
    first = c("GET", "/api/audit", params={"limit": 3}).json()
    second = c("GET", "/api/audit", params={"limit": 3, "before": first["next_before"]}).json()
    seqs = [e["seq"] for e in first["items"] + second["items"]]
    assert seqs == sorted(seqs, reverse=True)
    assert len(set(seqs)) == 6
    assert c("GET", "/api/audit/verify").json()["ok"] is True
