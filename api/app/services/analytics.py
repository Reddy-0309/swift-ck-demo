"""Analytics & Insight: C5 intake and governed, reproducible indicators.

Every figure on the dashboard is the result of one documented SQL statement in
``INDICATORS`` (shown to users alongside the result), with an explicit denominator.
Breakdown cells below the minimum cell size are suppressed. No number is produced
by a language model.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Forbidden, ValidationFailed
from app.core.security import Principal
from app.models import AnalyticsEvent, KnowledgeObject, ObjectVersion, ScenarioAttempt, utcnow
from app.schemas.contracts import C5AnalyticsEvent
from app.services.common import pseudonym

CLIENT_EVENTS = {"help.opened", "media.opened", "media.played"}
REQUEST_EVENTS = (
    "knowledge.viewed",
    "knowledge.abstained",
    "knowledge.need_context",
    "knowledge.not_permitted",
)
GOVERNANCE_ACTIONS = (
    "version.published",
    "version.returned",
    "version.superseded",
    "version.withdrawn",
    "version.suspended",
    "translation.approved",
    "media.approved",
)


# ============================================================================ intake


def ingest_event(db: Session, principal: Principal, event: C5AnalyticsEvent) -> str:
    """Store a client event. Returns ``accepted`` or ``duplicate``."""
    if event.tenant != principal.tenant_id:
        raise Forbidden("Event tenant does not match the signed identity")
    if event.actor != pseudonym(principal.user_id):
        raise Forbidden("Event actor must be the caller's pseudonymous id")
    if event.event_name not in CLIENT_EVENTS:
        raise ValidationFailed(
            f"'{event.event_name}' is recorded by the server and cannot be submitted",
            code="server_event",
        )
    if event.object_id is not None:
        exists = db.scalar(
            select(func.count())
            .select_from(ObjectVersion)
            .join(KnowledgeObject)
            .where(
                ObjectVersion.object_id == event.object_id,
                ObjectVersion.version == event.object_version,
                KnowledgeObject.tenant_id == principal.tenant_id,
            )
        )
        if not exists:
            raise ValidationFailed("object_id/object_version does not exist")
    duplicate = db.scalar(
        select(func.count())
        .select_from(AnalyticsEvent)
        .where(AnalyticsEvent.tenant_id == event.tenant, AnalyticsEvent.event_id == event.event_id)
    )
    if duplicate:
        return "duplicate"
    row = AnalyticsEvent(
        event_id=event.event_id,
        event_name=event.event_name,
        schema_version=event.schema_version,
        tenant_id=event.tenant,
        actor=event.actor,
        occurred_at=event.timestamp,
        context=dict(event.context),
        task_id=event.context.get("task_id"),
        media_type=event.context.get("media_type"),
        object_id=event.object_id,
        object_version=event.object_version,
        language=event.language,
        outcome=event.outcome,
        channel=event.channel,
        synthetic=get_settings().synthetic_mode,
    )
    db.add(row)
    db.flush()  # the unique (tenant_id, event_id) constraint backstops concurrent duplicates
    return "accepted"


def purge_expired(db: Session, tenant_id: str) -> int:
    cutoff = utcnow() - timedelta(days=get_settings().event_retention_days)
    result = db.execute(
        delete(AnalyticsEvent).where(
            AnalyticsEvent.tenant_id == tenant_id, AnalyticsEvent.occurred_at < cutoff
        )
    )
    return result.rowcount or 0


# ============================================================================ indicators


@dataclass(frozen=True)
class Indicator:
    id: str
    title: str
    description: str
    sql: str
    keys: tuple[str, ...]
    denominator: str
    breakdown: bool = True


_REQ = ", ".join(f"'{e}'" for e in REQUEST_EVENTS)
_GOV = ", ".join(f"'{a}'" for a in GOVERNANCE_ACTIONS)

INDICATORS: tuple[Indicator, ...] = (
    Indicator(
        "retrieval_outcomes",
        "Retrieval outcome",
        "Every knowledge request, by outcome. Denominator: all knowledge requests.",
        f"SELECT outcome AS k1, COUNT(*) AS n FROM analytics_events "
        f"WHERE tenant_id = :tenant AND event_name IN ({_REQ}) GROUP BY outcome ORDER BY n DESC",
        ("outcome",),
        "knowledge requests",
        breakdown=False,
    ),
    Indicator(
        "requests_by_task",
        "Knowledge requests by task",
        "Requests per task and outcome. Cells below the minimum size are suppressed.",
        f"SELECT COALESCE(task_id, '(free text)') AS k1, outcome AS k2, COUNT(*) AS n "
        f"FROM analytics_events WHERE tenant_id = :tenant AND event_name IN ({_REQ}) "
        f"GROUP BY task_id, outcome ORDER BY k1, k2",
        ("task", "outcome"),
        "knowledge requests",
    ),
    Indicator(
        "requests_by_language",
        "Knowledge requests by language",
        "Requests per requested language and outcome.",
        f"SELECT COALESCE(language, '-') AS k1, outcome AS k2, COUNT(*) AS n "
        f"FROM analytics_events WHERE tenant_id = :tenant AND event_name IN ({_REQ}) "
        f"GROUP BY language, outcome ORDER BY k1, k2",
        ("language", "outcome"),
        "knowledge requests",
    ),
    Indicator(
        "unresolved_gaps",
        "Unresolved knowledge gaps",
        "Requests with no applicable approved answer, by task and reason — routed to SOP "
        "owners for diagnosis (content gap, usability, ambiguity, exception or competency).",
        "SELECT COALESCE(task_id, '(free text)') AS k1, COALESCE(detail, '-') AS k2, "
        "COUNT(*) AS n FROM analytics_events WHERE tenant_id = :tenant AND event_name IN "
        "('knowledge.abstained', 'knowledge.need_context') GROUP BY task_id, detail "
        "ORDER BY n DESC",
        ("task", "reason"),
        "unanswered requests",
    ),
    Indicator(
        "object_views",
        "Published object views",
        "Answers served, by knowledge object and exact version.",
        "SELECT o.object_key AS k1, CAST(e.object_version AS VARCHAR(10)) AS k2, COUNT(*) AS n "
        "FROM analytics_events e JOIN knowledge_objects o ON o.id = e.object_id "
        "WHERE e.tenant_id = :tenant AND e.event_name = 'knowledge.viewed' "
        "GROUP BY o.object_key, e.object_version ORDER BY n DESC",
        ("object", "version"),
        "answers served",
    ),
    Indicator(
        "practice_by_mode",
        "Practice attempts: assisted vs independent",
        "Correct decisions out of attempts, recorded separately by mode.",
        "SELECT mode AS k1, SUM(CASE WHEN correct THEN 1 ELSE 0 END) AS n, COUNT(*) AS d "
        "FROM scenario_attempts WHERE tenant_id = :tenant GROUP BY mode ORDER BY mode",
        ("mode",),
        "attempts in that mode",
    ),
    Indicator(
        "rule_accuracy_independent",
        "Decision accuracy by rule (independent attempts only)",
        "Share of independent attempts meeting each rule.",
        "SELECT rule_id AS k1, SUM(CASE WHEN met THEN 1 ELSE 0 END) AS n, COUNT(*) AS d "
        "FROM scenario_rule_results WHERE tenant_id = :tenant AND mode = 'independent' "
        "GROUP BY rule_id ORDER BY rule_id",
        ("rule",),
        "rule evaluations (independent attempts x rules)",
    ),
    Indicator(
        "media_consumption",
        "Multimedia consumption",
        "Opens and plays by media type. Playback is not comprehension.",
        "SELECT COALESCE(media_type, '-') AS k1, event_name AS k2, COUNT(*) AS n "
        "FROM analytics_events WHERE tenant_id = :tenant AND event_name IN "
        "('media.opened', 'media.played') GROUP BY media_type, event_name ORDER BY k1, k2",
        ("media_type", "event"),
        "media events",
    ),
    Indicator(
        "governance_events",
        "Content revision and approval",
        "Governance actions from the audit log (no second log is kept).",
        f"SELECT action AS k1, COUNT(*) AS n FROM audit_log WHERE tenant_id = :tenant "
        f"AND action IN ({_GOV}) GROUP BY action ORDER BY action",
        ("action",),
        "governance actions",
        breakdown=False,
    ),
)

_BY_ID = {i.id: i for i in INDICATORS}


def compute(db: Session, tenant_id: str, indicator_id: str) -> dict[str, Any]:
    indicator = _BY_ID.get(indicator_id)
    if indicator is None:
        raise ValidationFailed(f"Unknown indicator '{indicator_id}'")
    min_cell = get_settings().min_cell_size
    raw = db.execute(text(indicator.sql), {"tenant": tenant_id}).mappings().all()
    rows: list[dict[str, Any]] = []
    total = 0
    denominator_total = 0
    suppressed = 0
    for r in raw:
        n = int(r["n"] or 0)
        d = int(r["d"]) if "d" in r and r["d"] is not None else None
        total += n
        denominator_total += d if d is not None else n
        hide = indicator.breakdown and (d if d is not None else n) < min_cell
        suppressed += 1 if hide else 0
        rows.append(
            {
                "keys": {name: r[f"k{i + 1}"] for i, name in enumerate(indicator.keys)},
                "value": None if hide else n,
                "denominator": None if hide else d,
                "rate": None if hide or not d else round(n / d, 4),
                "suppressed": hide,
            }
        )
    return {
        "id": indicator.id,
        "title": indicator.title,
        "description": indicator.description,
        "sql": indicator.sql,
        "denominator_label": indicator.denominator,
        "total": total,
        "denominator_total": denominator_total,
        "rows": rows,
        "suppressed_cells": suppressed,
        "min_cell_size": min_cell,
    }


def review_turnaround(db: Session, tenant_id: str) -> dict[str, Any]:
    sql = (
        "SELECT v.submitted_at, v.approved_at FROM object_versions v "
        "JOIN knowledge_objects o ON o.id = v.object_id "
        "WHERE o.tenant_id = :tenant AND v.approved_at IS NOT NULL "
        "AND v.submitted_at IS NOT NULL"
    )
    stmt = (
        select(ObjectVersion.submitted_at, ObjectVersion.approved_at)
        .join(KnowledgeObject)
        .where(
            KnowledgeObject.tenant_id == tenant_id,
            ObjectVersion.approved_at.is_not(None),
            ObjectVersion.submitted_at.is_not(None),
        )
    )
    minutes = [(a - s).total_seconds() / 60 for s, a in db.execute(stmt).all()]
    return {
        "id": "review_turnaround",
        "title": "SME review turnaround",
        "description": "Minutes from submission to approval for published versions (median).",
        "sql": sql,
        "count": len(minutes),
        "median_minutes": round(statistics.median(minutes), 1) if minutes else None,
    }


def reconcile(db: Session, tenant_id: str) -> dict[str, Any]:
    """Prove dashboard totals equal raw stored records."""

    def count(*names: str) -> int:
        return int(
            db.scalar(
                select(func.count())
                .select_from(AnalyticsEvent)
                .where(AnalyticsEvent.tenant_id == tenant_id, AnalyticsEvent.event_name.in_(names))
            )
            or 0
        )

    attempts = int(
        db.scalar(
            select(func.count())
            .select_from(ScenarioAttempt)
            .where(ScenarioAttempt.tenant_id == tenant_id)
        )
        or 0
    )
    checks = [
        (
            "retrieval_outcomes",
            compute(db, tenant_id, "retrieval_outcomes")["total"],
            count(*REQUEST_EVENTS),
        ),
        (
            "requests_by_task",
            compute(db, tenant_id, "requests_by_task")["total"],
            count(*REQUEST_EVENTS),
        ),
        (
            "object_views",
            compute(db, tenant_id, "object_views")["total"],
            count("knowledge.viewed"),
        ),
        (
            "practice_by_mode",
            compute(db, tenant_id, "practice_by_mode")["denominator_total"],
            attempts,
        ),
        ("practice_events", count("practice.attempted"), attempts),
        (
            "media_consumption",
            compute(db, tenant_id, "media_consumption")["total"],
            count("media.opened", "media.played"),
        ),
    ]
    results = [
        {"indicator": name, "dashboard_total": a, "raw_count": b, "match": a == b}
        for name, a, b in checks
    ]
    return {"all_match": all(r["match"] for r in results), "checks": results}


def dashboard(db: Session, tenant_id: str) -> dict[str, Any]:
    synthetic = (
        db.scalar(
            select(func.count())
            .select_from(AnalyticsEvent)
            .where(AnalyticsEvent.tenant_id == tenant_id, AnalyticsEvent.synthetic.is_(False))
        )
        == 0
    )
    return {
        "data_label": "SYNTHETIC DEMONSTRATION DATA" if synthetic else "AUTHORIZED EVENT DATA",
        "generated_at": utcnow().isoformat(),
        "indicators": [compute(db, tenant_id, i.id) for i in INDICATORS],
        "review_turnaround": review_turnaround(db, tenant_id),
        "reconciliation": reconcile(db, tenant_id),
        "caveats": [
            "Playback is not comprehension.",
            "Correlation is not operational improvement.",
            "Frequent help requests are not evidence of low competency; diagnose first.",
        ],
    }


# ============================================================================ review effort


def _minutes(start: Any, end: Any) -> float | None:
    if start is None or end is None:
        return None
    return round((end - start).total_seconds() / 60, 1)


def corrections(snapshot: list[dict[str, str]], final: list[dict[str, Any]]) -> dict[str, int]:
    """Blocks the reviewer added, removed or changed (type or text) versus the draft."""
    before = {b["id"]: b for b in snapshot}
    after = {b["id"]: b for b in final}
    changed = sum(
        1
        for bid in before.keys() & after.keys()
        if (before[bid]["type"], before[bid]["text"]) != (after[bid]["type"], after[bid]["text"])
    )
    return {
        "added": len(after.keys() - before.keys()),
        "removed": len(before.keys() - after.keys()),
        "changed": changed,
        "total": len(after.keys() - before.keys()) + len(before.keys() - after.keys()) + changed,
    }


def review_effort(db: Session, tenant_id: str) -> dict[str, Any]:
    """AP-07: SME and bilingual review minutes per object and language, with correction
    counts. Minutes are elapsed wall-clock time between workflow steps, not active effort."""
    from app.models import AuditEntry, LanguageVariant

    versions = db.scalars(
        select(ObjectVersion)
        .join(KnowledgeObject)
        .where(KnowledgeObject.tenant_id == tenant_id, ObjectVersion.approved_at.is_not(None))
        .order_by(KnowledgeObject.object_key, ObjectVersion.version)
    ).all()
    snapshots = {
        a.entity_id: a.details.get("snapshot")
        for a in db.scalars(
            select(AuditEntry).where(
                AuditEntry.tenant_id == tenant_id, AuditEntry.action == "version.drafted"
            )
        )
    }
    rows: list[dict[str, Any]] = []
    for v in versions:
        source = v.source_variant
        snapshot = snapshots.get(v.id)
        rows.append(
            {
                "object_key": v.knowledge_object.object_key,
                "version": v.version,
                "language": source.language if source else None,
                "kind": "source (SME)",
                "method": v.extraction_method,
                "blocks": len(source.blocks) if source else 0,
                "review_minutes": _minutes(v.submitted_at, v.approved_at),
                "hazard_minutes": None,
                "corrections": corrections(snapshot, source.blocks)
                if snapshot and source
                else None,
            }
        )
        for variant in db.scalars(
            select(LanguageVariant).where(
                LanguageVariant.version_id == v.id, LanguageVariant.is_source.is_(False)
            )
        ):
            rows.append(
                {
                    "object_key": v.knowledge_object.object_key,
                    "version": v.version,
                    "language": variant.language,
                    "kind": "translation (bilingual)",
                    "method": "human translation",
                    "blocks": len(variant.blocks),
                    "review_minutes": _minutes(variant.drafted_at, variant.reviewed_at),
                    "hazard_minutes": _minutes(variant.drafted_at, variant.hazard_checked_at),
                    "corrections": None,
                }
            )
    sme = [
        r["review_minutes"]
        for r in rows
        if r["kind"].startswith("source") and r["review_minutes"] is not None
    ]
    bil = [
        r["review_minutes"]
        for r in rows
        if r["kind"].startswith("translation") and r["review_minutes"] is not None
    ]
    total_corrections = [r["corrections"]["total"] for r in rows if r["corrections"]]
    return {
        "rows": rows,
        "summary": {
            "objects_reviewed": len(sme),
            "median_sme_minutes": round(statistics.median(sme), 1) if sme else None,
            "translations_reviewed": len(bil),
            "median_bilingual_minutes": round(statistics.median(bil), 1) if bil else None,
            "corrections_per_object": round(statistics.mean(total_corrections), 2)
            if total_corrections
            else None,
        },
        "note": "Elapsed minutes between workflow steps (submit → approve, draft → sign-off). "
        "They bound reviewer effort from above; timed SME sessions are still needed "
        "for B1's correction-versus-authoring comparison.",
    }
