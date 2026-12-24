"""P6.1: the rule table of a scenario."""

from __future__ import annotations

from itertools import product
from typing import Any

import pytest

from app.schemas.practice import ScenarioBody
from app.services.practice.readiness import course_status, path_status
from app.services.practice.scoring import NotAWay, problems, score, walk

G = "00000000-0000-0000-0000-000000000001"


def choice(key: str, to: str | None = None, meets: str = "", breaks: str = "") -> dict[str, Any]:
    return {
        "key": key, "text": key, "feedback": "Because", "next": to,
        "meets": meets.split(), "breaks": breaks.split(),
    }  # fmt: skip


def body(**more: Any) -> ScenarioBody:
    doc: dict[str, Any] = {
        "situation": "S", "pass_mark": 60, "start": "one", "independent_start": "alt",
        "rules": [
            {"key": "r1", "text": "Stop", "critical": True, "guide_id": G, "block_key": G},
            {"key": "r2", "text": "Record", "guide_id": G, "block_key": G},
        ],
        "scenes": [
            {"key": "one", "text": "1", "hint": "h",
             "choices": [choice("a", "two", "r1"), choice("b", "two", "", "r1"), choice("c")]},
            {"key": "two", "text": "2", "choices": [choice("a", None, "r2"), choice("b")]},
            {"key": "alt", "text": "3", "choices": [choice("x", None, "r1 r2"), choice("y")]},
        ],
    }  # fmt: skip
    return ScenarioBody.model_validate({**doc, **more})


def codes(doc: ScenarioBody) -> set[tuple[str, str | None]]:
    return {(p.code, p.at) for p in problems(doc)}


def made(doc: ScenarioBody, *keys: str) -> Any:
    return score(doc, [c for _, c in walk(doc, "assisted", keys).steps])


def test_the_same_choices_always_give_the_same_score() -> None:
    doc = body()
    for keys in [*product("ab", "ab"), ("c",)]:
        first = made(doc, *keys)
        assert all(made(body(), *keys) == first for _ in range(20))


def test_each_rule_says_what_decided_it() -> None:
    doc = body()
    got = made(doc, "a", "b")
    assert [(r.rule, r.state, r.by) for r in got.rules] == [
        ("r1", "met", 1),
        ("r2", "missed", None),
    ]
    assert (got.percent, got.passed) == (50, False)
    got = made(doc, "b", "a")
    assert [(r.rule, r.state, r.by) for r in got.rules] == [("r1", "broken", 1), ("r2", "met", 2)]
    assert made(doc, "a", "a").passed


def test_a_critical_rule_decides_whatever_the_score() -> None:
    assert not made(body(pass_mark=0), "b", "a").passed
    assert made(body(pass_mark=50), "a", "b").passed


def test_a_broken_rule_is_not_mended_later() -> None:
    scenes = [
        {"key": "one", "text": "1", "choices": [choice("a", "two", "", "r1"), choice("b", "two")]},
        {"key": "two", "text": "2", "choices": [choice("a", None, "r1 r2"), choice("b")]},
    ]
    doc = body(scenes=scenes, independent_start=None)
    assert [r.state for r in made(doc, "a", "a").rules] == ["broken", "met"]


def test_only_offered_choices_can_be_made() -> None:
    for keys in (("z",), ("c", "a"), ("a", "a", "a")):
        with pytest.raises(NotAWay):
            walk(body(), "assisted", keys)
    assert walk(body(), "independent", ["x"]).scene is None


def test_a_good_draft_has_no_problems() -> None:
    assert codes(body()) == set()


@pytest.mark.parametrize(
    ("change", "found"),
    [
        ({"scenes": []}, ("no_start", None)),
        ({"rules": []}, ("no_rules", None)),
        ({"situation": ""}, ("no_situation", None)),
        ({"start": "nope"}, ("no_start", None)),
        ({"rules": [{"key": "r1", "text": "x"}]}, ("rule_uncited", "r1")),
        ({"independent_start": None}, ("unreachable", "alt")),
    ],
)
def test_what_is_missing_is_named(change: dict[str, Any], found: tuple[str, str | None]) -> None:
    assert found in codes(body(**change))


def test_loops_lost_scenes_and_hopeless_ways_are_found() -> None:
    def two(*choices: dict[str, Any]) -> ScenarioBody:
        first = {"key": "one", "text": "1", "choices": [choice("a", "two", "r1"), choice("b")]}
        second = {"key": "two", "text": "2", "choices": list(choices)}
        return body(scenes=[first, second], independent_start=None)

    assert codes(two(choice("a", "one"), choice("b"))) == {("loop", "one")}
    assert ("unknown_scene", "two.a") in codes(two(choice("a", "nope"), choice("b")))
    assert codes(two(choice("a"), choice("b"))) == {("no_good_way", "one")}
    assert ("met_and_broken", "two.a") in codes(two(choice("a", None, "r2", "r2"), choice("b")))
    assert ("unknown_rule", "two.a") in codes(two(choice("a", None, "r2 r9"), choice("b")))
    assert ("few_choices", "two") in codes(two(choice("a", None, "r2")))


def test_the_largest_scenario_is_checked_quickly() -> None:
    rules = [{"key": f"r{i}", "text": "x", "guide_id": G, "block_key": G} for i in range(12)]
    scenes = [
        {"key": f"s{i}", "text": "x", "choices": [
            choice(f"c{j}", f"s{i + 1}" if i < 39 else None, f"r{(i + j) % 12}") for j in range(6)
        ]}
        for i in range(40)
    ]  # fmt: skip
    assert codes(body(rules=rules, scenes=scenes, start="s0", independent_start=None)) == set()


def test_readiness_states() -> None:
    assert course_status(True, [True, True], paused=False) == "ready"
    assert course_status(True, [True, False], paused=False) == "partial"
    assert course_status(True, [True], paused=True) == "partial"
    assert course_status(True, [False], paused=False) == "gap"
    assert course_status(True, [], paused=False) == "gap"
    assert course_status(False, [True], paused=False) == "gap"
    assert path_status(["ready", "ready"]) == "ready"
    assert path_status(["ready", "gap"]) == "partial"
    assert path_status(["gap"]) == path_status([]) == "gap"
