"""AP-04 event capture and analytics; A-06/AP-05 package format and change cycle."""

from __future__ import annotations

import io
import json
import uuid
import zipfile

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import CONTRACT_VERSION
from app.core.errors import Forbidden, ValidationFailed
from app.models import KnowledgePackage, utcnow
from app.schemas.contracts import C5AnalyticsEvent
from app.seed import TENANT, generate_activity
from app.services import analytics, governance, packaging, storage
from app.services.common import pseudonym
from tests.conftest import COD, DAMAGED, PICKUP, principal, version_of


def _event(db, username="arjun.rider", **overrides) -> C5AnalyticsEvent:
    user = principal(db, username)
    version = version_of(db, PICKUP, "published")
    fields = {
        "event_name": "media.opened",
        "schema_version": CONTRACT_VERSION,
        "event_id": uuid.uuid4().hex,
        "tenant": TENANT,
        "actor": pseudonym(user.user_id),
        "timestamp": utcnow(),
        "context": {"task_id": "T-PICKUP", "media_type": "slide"},
        "object_id": version.object_id,
        "object_version": version.version,
        "language": "en",
        "outcome": "ok",
        "channel": "tests",
    }
    fields.update(overrides)
    return C5AnalyticsEvent(**fields)


def test_event_without_version_value_is_rejected(seeded):
    with pytest.raises(ValidationError):
        _event(seeded, schema_version=None)
    with pytest.raises(ValidationError, match="object_version"):
        _event(seeded, object_version=None)


def test_duplicate_events_are_ignored(seeded):
    rider = principal(seeded, "arjun.rider")
    event = _event(seeded)
    assert analytics.ingest_event(seeded, rider, event) == "accepted"
    assert analytics.ingest_event(seeded, rider, event) == "duplicate"


def test_actor_and_server_events_cannot_be_spoofed(seeded):
    rider = principal(seeded, "arjun.rider")
    with pytest.raises(Forbidden):
        analytics.ingest_event(seeded, rider, _event(seeded, actor="p_someone_else"))
    with pytest.raises(ValidationFailed):
        analytics.ingest_event(seeded, rider, _event(seeded, event_name="knowledge.viewed"))


def test_dashboard_reconciles_to_raw_events_and_suppresses_small_cells(seeded):
    generate_activity(
        seeded,
        {u: principal(seeded, u) for u in ("arjun.rider", "lakshmi.tech", "deepa.supervisor")},
    )
    board = analytics.dashboard(seeded, TENANT)
    assert board["reconciliation"]["all_match"] is True
    assert board["data_label"] == "SYNTHETIC DEMONSTRATION DATA"
    by_task = next(i for i in board["indicators"] if i["id"] == "requests_by_task")
    raw = next(c for c in board["reconciliation"]["checks"] if c["indicator"] == "requests_by_task")
    assert by_task["total"] == raw["raw_count"] > 0
    for indicator in board["indicators"]:
        for row in indicator["rows"]:
            if row["suppressed"]:
                assert row["value"] is None
            elif indicator["id"] not in ("retrieval_outcomes", "governance_events"):
                assert (row["denominator"] or row["value"]) >= 5
        assert indicator["sql"].startswith("SELECT")
    practice_modes = next(i for i in board["indicators"] if i["id"] == "practice_by_mode")
    assert {r["keys"]["mode"] for r in practice_modes["rows"]} == {"assisted", "independent"}


# ---------------------------------------------------------------------------- packages


def _zip(row: KnowledgePackage) -> bytes:
    return storage.read_bytes(row.storage_path)


def test_package_is_schema_valid_general_only_and_model_free(seeded):
    row = packaging.export_package(seeded, principal(seeded, "vikram.sme"))
    data = _zip(row)
    package = packaging.validate_package_bytes(data)
    keys = {o.object_key for o in package.objects}
    assert PICKUP in keys and DAMAGED in keys and COD not in keys
    assert package.manifest.runtime_requirements == {
        "generative_ai": False,
        "network_service": False,
        "telemetry": False,
    }
    restricted = version_of(seeded, COD, "published")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        everything = b"".join(zf.read(n) for n in zf.namelist())
    for block in restricted.source_variant.blocks:
        assert block["text"].encode() not in everything
    pickup = next(o for o in package.objects if o.object_key == PICKUP)
    assert {v.language for v in pickup.variants} == {"en", "kn"}
    assert pickup.help_mappings[0].task_id == "T-PICKUP"
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for media in pickup.media:
            assert media.rendition_uri in zf.namelist()


def test_next_package_lists_withdrawn_object(seeded):
    sme = principal(seeded, "vikram.sme")
    first = packaging.export_package(seeded, sme)
    governance.withdraw_version(seeded, sme, version_of(seeded, DAMAGED, "published"), "recall")
    second = packaging.export_package(seeded, sme)
    assert second.package_version == first.package_version + 1
    package = packaging.validate_package_bytes(_zip(second))
    assert DAMAGED not in {o.object_key for o in package.objects}
    withdrawn = {w.object_key: w for w in package.manifest.withdrawn}
    assert withdrawn[DAMAGED].status == "withdrawn"
    assert withdrawn[DAMAGED].last_packaged_version == 1


def test_package_export_requires_capability(seeded):
    with pytest.raises(Forbidden):
        packaging.export_package(seeded, principal(seeded, "arjun.rider"))


def test_package_manifest_is_stored(seeded):
    row = packaging.export_package(seeded, principal(seeded, "vikram.sme"))
    stored = seeded.scalar(select(KnowledgePackage).where(KnowledgePackage.id == row.id))
    assert stored.manifest["object_count"] == row.object_count
    assert json.loads(json.dumps(stored.manifest))["distribution"] == "general"


def test_review_effort_reports_minutes_and_corrections(seeded):
    report = analytics.review_effort(seeded, TENANT)
    rows = {(r["object_key"], r["language"]): r for r in report["rows"]}
    damaged = rows[(DAMAGED, "en")]
    assert damaged["kind"] == "source (SME)" and damaged["review_minutes"] is not None
    assert damaged["corrections"] == {"added": 0, "removed": 0, "changed": 0, "total": 0}
    kn = rows[(DAMAGED, "kn")]
    assert kn["kind"].startswith("translation") and kn["hazard_minutes"] is not None
    assert report["summary"]["objects_reviewed"] == 4
    assert report["summary"]["translations_reviewed"] == 2


def test_corrections_count_reviewer_changes():
    before = [{"id": "b1", "type": "step", "text": "A"}, {"id": "b2", "type": "step", "text": "B"}]
    after = [
        {"id": "b1", "type": "warning", "text": "A"},
        {"id": "b3", "type": "step", "text": "C"},
    ]
    assert analytics.corrections(before, after) == {
        "added": 1,
        "removed": 1,
        "changed": 1,
        "total": 3,
    }
