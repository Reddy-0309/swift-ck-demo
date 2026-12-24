"""The rule table. Pure functions: the same choices always give the same score."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from app.schemas.practice import (
    Mode,
    Option,
    RuleState,
    ScenarioBody,
    ScenarioProblem,
    ScenarioScene,
)


@dataclass(frozen=True)
class Walk:
    steps: list[tuple[ScenarioScene, Option]]
    #: The scene that waits for a choice. None at the end.
    scene: ScenarioScene | None


@dataclass(frozen=True)
class Ruled:
    rule: str
    state: RuleState
    by: int | None


@dataclass(frozen=True)
class Score:
    percent: int
    passed: bool
    rules: list[Ruled]


class NotAWay(ValueError):
    """These choices do not follow each other."""


def start_of(body: ScenarioBody, mode: Mode) -> str | None:
    return (body.independent_start if mode == "independent" else None) or body.start


def walk(body: ScenarioBody, mode: Mode, choices: Sequence[str]) -> Walk:
    scenes = {x.key: x for x in body.scenes}
    here = scenes.get(start_of(body, mode) or "")
    steps = []
    for key in choices:
        chosen = next((c for c in here.choices if c.key == key), None) if here else None
        if here is None or chosen is None:
            raise NotAWay(key)
        steps.append((here, chosen))
        here = scenes.get(chosen.next) if chosen.next else None
    return Walk(steps, here)


def score(body: ScenarioBody, made: Sequence[Option]) -> Score:
    rules = []
    for r in body.rules:
        broke = next((i for i, c in enumerate(made, 1) if r.key in c.breaks), None)
        met = next((i for i, c in enumerate(made, 1) if r.key in c.meets), None)
        if broke:
            rules.append(Ruled(r.key, "broken", broke))
        else:
            rules.append(Ruled(r.key, "met" if met else "missed", met))
    kept = {r.rule for r in rules if r.state == "met"}
    percent = 100 * len(kept) // len(rules) if rules else 0
    critical = all(r.key in kept for r in body.rules if r.critical)
    return Score(percent, critical and percent >= body.pass_mark, rules)


# ---------------------------------------------------------------------------- checking a draft


def _loops(scenes: dict[str, ScenarioScene]) -> str | None:
    """A scene that leads back to itself."""
    seen: dict[str, bool] = {}  # True while still open

    def visit(key: str) -> str | None:
        seen[key] = True
        for c in scenes[key].choices:
            if c.next in scenes:
                if seen.get(c.next):
                    return c.next
                if c.next not in seen and (found := visit(c.next)):
                    return found
        seen[key] = False
        return None

    return next((f for k in scenes if k not in seen and (f := visit(k))), None)


def _reached(scenes: dict[str, ScenarioScene], starts: set[str]) -> set[str]:
    todo, out = list(starts), set(starts)
    while todo:
        for c in scenes[todo.pop()].choices:
            if c.next in scenes and c.next not in out:
                out.add(c.next)
                todo.append(c.next)
    return out


def _can_be_perfect(body: ScenarioBody, scenes: dict[str, ScenarioScene], start: str) -> bool:
    """Whether some way through meets every rule and breaks none."""
    every = frozenset(r.key for r in body.rules)
    todo: list[tuple[str, frozenset[str]]] = [(start, frozenset())]
    seen = set(todo)
    while todo:
        key, met = todo.pop()
        for c in scenes[key].choices:
            if c.breaks:
                continue
            now = met | (every & set(c.meets))
            if c.next is None and now == every:
                return True
            if c.next in scenes and (c.next, now) not in seen:
                seen.add((c.next, now))
                todo.append((c.next, now))
    return False


def problems(body: ScenarioBody) -> Iterator[ScenarioProblem]:
    """What must be mended before anybody can review it, the citations aside."""
    if not body.situation:
        yield ScenarioProblem(code="no_situation")
    if not body.rules:
        yield ScenarioProblem(code="no_rules")
    for r in body.rules:
        if not r.text:
            yield ScenarioProblem(code="no_text", at=r.key)
        if not (r.guide_id and r.block_key):
            yield ScenarioProblem(code="rule_uncited", at=r.key)
    scenes = {x.key: x for x in body.scenes}
    rules = {r.key for r in body.rules}
    broken = False
    for x in body.scenes:
        if not x.text:
            yield ScenarioProblem(code="no_text", at=x.key)
        if len(x.choices) < 2:
            yield ScenarioProblem(code="few_choices", at=x.key)
        for c in x.choices:
            at = f"{x.key}.{c.key}"
            if not c.text or not c.feedback:
                yield ScenarioProblem(code="no_text", at=at)
            if c.next is not None and c.next not in scenes:
                broken = True
                yield ScenarioProblem(code="unknown_scene", at=at)
            if {*c.meets, *c.breaks} - rules:
                yield ScenarioProblem(code="unknown_rule", at=at)
            if set(c.meets) & set(c.breaks):
                yield ScenarioProblem(code="met_and_broken", at=at)
    starts = {s for s in (body.start, body.independent_start) if s}
    if body.start is None or starts - scenes.keys():
        yield ScenarioProblem(code="no_start")
        return
    if loop := _loops(scenes):
        yield ScenarioProblem(code="loop", at=loop)
        return
    reached = _reached(scenes, starts)
    for key in scenes:
        if key not in reached:
            yield ScenarioProblem(code="unreachable", at=key)
    if body.rules and not broken:
        for s in sorted(starts):
            if not _can_be_perfect(body, scenes, s):
                yield ScenarioProblem(code="no_good_way", at=s)
