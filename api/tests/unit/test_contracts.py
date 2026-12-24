"""The frozen v1.0 contracts and every outcome rule in docs/PRD.md §6."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.schemas.contracts import (
    CONTRACTS,
    OUTCOME_OF,
    C1ContextRequest,
    C2KnowledgeResponse,
    C5AnalyticsEvent,
    Outcome,
    Reason,
)

FROZEN = Path(__file__).parents[2] / "contracts/v1.0"
ANSWER: dict[str, Any] = {
    "request_id": "r",
    "outcome": "answer",
    "object_id": "g",
    "object_version": 1,
    "language_version_id": "l",
    "risk_class": "HIGH",
    "title": "Title",
    "content": [{"id": "b", "type": "step", "order": 0, "text": "Stop."}],
    "source_citation": {
        "source_document_id": "s",
        "document_key": "SOP-1",
        "title": "Manual",
        "revision": 1,
        "section": None,
        "span_start": 0,
        "span_end": 5,
    },
    "effective_from": "2026-01-01T00:00:00Z",
}


@pytest.mark.parametrize("name", CONTRACTS)
def test_the_frozen_schema_has_not_changed(name: str) -> None:
    """If this fails, a contract changed. That needs a new version, not a new snapshot."""
    frozen = json.loads((FROZEN / f"{name}.json").read_text())
    assert CONTRACTS[name].model_json_schema() == frozen


def test_nothing_else_is_published_as_v1() -> None:
    assert {p.stem for p in FROZEN.glob("*.json")} == set(CONTRACTS)


def test_an_answer_carries_its_version_content_and_citation() -> None:
    assert C2KnowledgeResponse(**ANSWER).outcome is Outcome.ANSWER
    for field in set(ANSWER) - {"request_id", "outcome"}:
        with pytest.raises(ValidationError):
            C2KnowledgeResponse(**{**ANSWER, field: None})
    for extra in ({"reason": "WITHDRAWN"}, {"required_context": ["task_id"]}, {"content": []}):
        with pytest.raises(ValidationError):
            C2KnowledgeResponse(**{**ANSWER, **extra})


def _refusal(reason: Reason, **more: object) -> dict[str, Any]:
    body: dict[str, Any] = {"request_id": "r", "outcome": OUTCOME_OF[reason], "reason": reason}
    if reason is Reason.AMBIGUOUS_CONTEXT:
        body["required_context"] = ["task_id"]
    return body | more


@pytest.mark.parametrize("reason", Reason)
def test_each_reason_belongs_to_one_outcome(reason: Reason) -> None:
    C2KnowledgeResponse(**_refusal(reason))
    for other in set(Outcome) - {OUTCOME_OF[reason]}:
        with pytest.raises(ValidationError):
            C2KnowledgeResponse(**_refusal(reason, outcome=other))


@pytest.mark.parametrize("reason", Reason)
@pytest.mark.parametrize(
    "field", [*sorted(set(ANSWER) - {"request_id", "outcome"}), "escalation_route", "media_refs"]
)
def test_only_an_answer_carries_object_fields(reason: Reason, field: str) -> None:
    value = {"escalation_route": "Call the hub", "media_refs": []}.get(field, ANSWER.get(field))
    with pytest.raises(ValidationError, match="object fields"):
        C2KnowledgeResponse(**_refusal(reason, **{field: value}))


def test_need_context_says_what_it_needs_and_nothing_else_does() -> None:
    with pytest.raises(ValidationError):
        C2KnowledgeResponse(**_refusal(Reason.AMBIGUOUS_CONTEXT, required_context=[]))
    with pytest.raises(ValidationError):
        C2KnowledgeResponse(**_refusal(Reason.WITHDRAWN, required_context=["task_id"]))


def test_other_languages_are_offered_only_when_the_language_is_the_problem() -> None:
    C2KnowledgeResponse(**_refusal(Reason.LANGUAGE_NOT_APPROVED, available_languages=["en"]))
    with pytest.raises(ValidationError):
        C2KnowledgeResponse(**_refusal(Reason.RESTRICTED_ROLE, available_languages=["en"]))


def test_requests_reject_unknown_fields_and_old_versions() -> None:
    body = {
        "contract_version": "1.0",
        "tenant_id": "acme",
        "request_id": "r",
        "language": "kn",
        "host_app_id": "driver",
        "host_version": "3.1",
    }
    C1ContextRequest(**body)  # type: ignore[arg-type]
    for change in ({"role": "supervisor"}, {"contract_version": "0.1-demo"}):
        with pytest.raises(ValidationError):
            C1ContextRequest(**{**body, **change})  # type: ignore[arg-type]


def test_an_event_about_a_guide_names_the_exact_version() -> None:
    body: dict[str, Any] = {
        "schema_version": "1.0",
        "event_name": "knowledge.viewed",
        "event_id": "12345678",
        "tenant": "acme",
        "actor": "a",
        "timestamp": "2026-01-01T00:00:00Z",
        "channel": "field",
    }
    with pytest.raises(ValidationError, match="object_version"):
        C5AnalyticsEvent(**body, object_id="g")
    C5AnalyticsEvent(**body, object_id="g", object_version=2)
    with pytest.raises(ValidationError):
        C5AnalyticsEvent(**{**body, "timestamp": "2026-01-01T00:00:00"}, object_id="g")
