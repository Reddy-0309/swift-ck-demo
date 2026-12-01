"""Decision practice: guided scenarios with hints (recorded as assisted attempts) and an
unseen independent variant without hints (recorded separately). Scoring is a fixed,
versioned rule table — deterministic, with no speed score and no certification claim."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import CONTRACT_VERSION, get_settings
from app.core.errors import NotFound, ValidationFailed
from app.core.security import Capability, Principal
from app.models import (
    AnalyticsEvent,
    AttemptMode,
    KnowledgeObject,
    ObjectVersion,
    Scenario,
    ScenarioAttempt,
    ScenarioRuleResult,
    VariantState,
    VersionState,
    utcnow,
)
from app.services.common import audit, pseudonym
from app.services.governance import require


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1)


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1)
    consequence: str = Field(min_length=1)
    feedback: str = Field(min_length=1)
    rule_results: dict[str, bool]


class Variant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1)
    choices: list[Choice] = Field(min_length=2)
    hints: list[str] = Field(default_factory=list)


class ChoiceText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1)
    consequence: str = Field(min_length=1)
    feedback: str = Field(min_length=1)


class VariantText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1)
    hints: list[str] = Field(default_factory=list)
    choices: dict[str, ChoiceText]


class ScenarioText(BaseModel):
    """The scenario wording in one language. Scoring stays in the base definition, so a
    translation can never change which choices meet which rules."""

    model_config = ConfigDict(extra="forbid")
    situation: str = Field(min_length=1)
    rules: dict[str, str]
    guided: VariantText
    independent: VariantText


class ScenarioDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    situation: str = Field(min_length=1)
    rules: list[Rule] = Field(min_length=1)
    guided: Variant
    independent: Variant
    translations: dict[str, ScenarioText] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _consistent(self) -> ScenarioDefinition:
        rule_ids = {r.id for r in self.rules}
        if len(rule_ids) != len(self.rules):
            raise ValueError("rule ids must be unique")
        for name, variant in (("guided", self.guided), ("independent", self.independent)):
            ids = [c.id for c in variant.choices]
            if len(set(ids)) != len(ids):
                raise ValueError(f"{name}: choice ids must be unique")
            for choice in variant.choices:
                if set(choice.rule_results) != rule_ids:
                    raise ValueError(f"{name}/{choice.id}: rule_results must cover every rule")
            if not any(all(c.rule_results.values()) for c in variant.choices):
                raise ValueError(f"{name}: at least one choice must meet every rule")
        for lang, text in self.translations.items():
            if set(text.rules) != rule_ids:
                raise ValueError(f"{lang}: translation must cover every rule")
            for name, variant in (("guided", self.guided), ("independent", self.independent)):
                t = getattr(text, name)
                if set(t.choices) != {c.id for c in variant.choices}:
                    raise ValueError(f"{lang}/{name}: translation must cover every choice")
                if len(t.hints) != len(variant.hints):
                    raise ValueError(f"{lang}/{name}: translation must keep the same hints")
        if self.independent.hints:
            raise ValueError("the independent variant must not offer hints")
        if self.independent.prompt.strip() == self.guided.prompt.strip():
            raise ValueError("the independent variant must be an unseen variation")
        return self


def create_scenario(
    db: Session,
    principal: Principal,
    *,
    scenario_key: str,
    title: str,
    task_id: str | None,
    linked_object_key: str | None,
    definition: dict,
) -> Scenario:
    require(principal, Capability.SCENARIO_MANAGE)
    parsed = ScenarioDefinition.model_validate(definition)
    latest = db.scalar(
        select(Scenario)
        .where(Scenario.tenant_id == principal.tenant_id, Scenario.scenario_key == scenario_key)
        .order_by(Scenario.version.desc())
    )
    if latest:
        latest.active = False
    scenario = Scenario(
        tenant_id=principal.tenant_id,
        scenario_key=scenario_key,
        version=(latest.version + 1) if latest else 1,
        title=title,
        task_id=task_id,
        linked_object_key=linked_object_key,
        definition=parsed.model_dump(),
        created_by=principal.user_id,
        synthetic=get_settings().synthetic_mode,
    )
    db.add(scenario)
    db.flush()
    audit(
        db,
        actor=principal,
        tenant_id=principal.tenant_id,
        action="scenario.created",
        entity_type="scenario",
        entity_id=scenario.id,
        version=scenario.version,
    )
    return scenario


def get_scenario(db: Session, tenant_id: str, scenario_id: str) -> Scenario:
    scenario = db.get(Scenario, scenario_id)
    if scenario is None or scenario.tenant_id != tenant_id:
        raise NotFound("Scenario not found")
    return scenario


def localized(definition: ScenarioDefinition, language: str) -> ScenarioDefinition:
    """Overlay one language's wording on the base definition (English when not translated)."""
    text = definition.translations.get(language)
    if text is None:
        return definition
    data = definition.model_dump()
    data["situation"] = text.situation
    for rule in data["rules"]:
        rule["description"] = text.rules[rule["id"]]
    for name in ("guided", "independent"):
        part = getattr(text, name)
        data[name]["prompt"] = part.prompt
        data[name]["hints"] = list(part.hints)
        for choice in data[name]["choices"]:
            t = part.choices[choice["id"]]
            choice.update(label=t.label, consequence=t.consequence, feedback=t.feedback)
    return ScenarioDefinition.model_validate(data)


def languages_of(scenario: Scenario) -> list[str]:
    return ["en", *sorted(scenario.definition.get("translations", {}))]


def public_view(
    scenario: Scenario, variant: Literal["guided", "independent"], language: str = "en"
) -> dict:
    """What a learner sees: no consequences, feedback or rule results before choosing."""
    definition = localized(ScenarioDefinition.model_validate(scenario.definition), language)
    v = definition.guided if variant == "guided" else definition.independent
    return {
        "scenario_id": scenario.id,
        "scenario_key": scenario.scenario_key,
        "version": scenario.version,
        "title": scenario.title,
        "variant": variant,
        "mode": "assisted" if variant == "guided" else "independent",
        "situation": definition.situation,
        "prompt": v.prompt,
        "choices": [{"id": c.id, "label": c.label} for c in v.choices],
        "hints": v.hints,
        "synthetic": scenario.synthetic,
    }


def _linked_guidance(db: Session, scenario: Scenario) -> tuple[ObjectVersion | None, dict | None]:
    if not scenario.linked_object_key:
        return None, None
    version = db.scalar(
        select(ObjectVersion)
        .join(KnowledgeObject)
        .where(
            KnowledgeObject.tenant_id == scenario.tenant_id,
            KnowledgeObject.object_key == scenario.linked_object_key,
            ObjectVersion.state == VersionState.PUBLISHED,
        )
    )
    if (
        version is None
        or version.source_variant is None
        or version.source_variant.state != VariantState.APPROVED
    ):
        return None, None
    src = version.source_variant
    return version, {
        "object_id": version.object_id,
        "object_version": version.version,
        "title": src.title,
        "content": sorted(src.blocks, key=lambda b: b["order"]),
    }


def attempt(
    db: Session,
    principal: Principal,
    scenario: Scenario,
    variant: Literal["guided", "independent"],
    choice_id: str,
    hints_used: int = 0,
    language: str = "en",
) -> dict:
    require(principal, Capability.PRACTICE)
    if not scenario.active:
        raise ValidationFailed("This scenario version is no longer active")
    definition = localized(ScenarioDefinition.model_validate(scenario.definition), language)
    v = definition.guided if variant == "guided" else definition.independent
    choice = next((c for c in v.choices if c.id == choice_id), None)
    if choice is None:
        raise ValidationFailed(f"Unknown choice '{choice_id}'")
    if variant == "independent" and hints_used:
        raise ValidationFailed("Hints are not available in the independent assessment")
    if hints_used < 0 or hints_used > len(v.hints):
        raise ValidationFailed("Invalid hint count")

    mode = AttemptMode.ASSISTED if variant == "guided" else AttemptMode.INDEPENDENT
    results = [
        {"rule_id": r.id, "description": r.description, "met": choice.rule_results[r.id]}
        for r in definition.rules
    ]
    correct = all(r["met"] for r in results)
    version, guidance = _linked_guidance(db, scenario)
    actor = pseudonym(principal.user_id)
    row = ScenarioAttempt(
        tenant_id=principal.tenant_id,
        scenario_id=scenario.id,
        scenario_version=scenario.version,
        variant=variant,
        mode=mode,
        actor=actor,
        choice_id=choice.id,
        rule_results=results,
        correct=correct,
        hints_used=hints_used,
        knowledge_object_version=version.version if version else None,
    )
    row.rule_rows = [
        ScenarioRuleResult(
            tenant_id=principal.tenant_id,
            scenario_key=scenario.scenario_key,
            scenario_version=scenario.version,
            mode=mode,
            rule_id=r["rule_id"],
            met=r["met"],
        )
        for r in results
    ]
    db.add(row)
    db.add(
        AnalyticsEvent(
            event_id=f"srv-{uuid.uuid4().hex}",
            event_name="practice.attempted",
            schema_version=CONTRACT_VERSION,
            tenant_id=principal.tenant_id,
            actor=actor,
            occurred_at=utcnow(),
            context={
                "scenario_key": scenario.scenario_key,
                "scenario_version": str(scenario.version),
                "mode": mode.value,
                "choice": choice.id,
            },
            task_id=scenario.task_id,
            object_id=version.object_id if version else None,
            object_version=version.version if version else None,
            outcome="correct" if correct else "incorrect",
            channel="practice",
            synthetic=get_settings().synthetic_mode,
        )
    )
    db.flush()
    return {
        "attempt_id": row.id,
        "mode": mode.value,
        "choice_id": choice.id,
        "consequence": choice.consequence,
        "feedback": choice.feedback,
        "rule_results": results,
        "correct": correct,
        "approved_guidance": guidance,
        "scenario_version": scenario.version,
    }
