"""The gate itself: it must fail when it should."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

_worker = os.environ.get("PYTEST_XDIST_WORKER")
from benchmarks import run  # noqa: E402

if _worker is None:
    del os.environ["PYTEST_XDIST_WORKER"]
else:
    os.environ["PYTEST_XDIST_WORKER"] = _worker

GOOD = {m: {"min": 0.9} for m in run.METRICS}


def load(tmp_path: Path, content: object) -> dict[str, tuple[str, float]]:
    path = tmp_path / "thresholds.json"
    path.write_text(json.dumps(content))
    return run.thresholds(path)


def test_the_gates_are_those_of_the_specification() -> None:
    assert run.thresholds() == {
        "extraction.step_recall": ("min", 0.95),
        "extraction.hazard_recall": ("min", 1),
        "extraction.invented_blocks": ("max", 0),
        "retrieval.precision": ("min", 0.97),
        "retrieval.recall_at_1": ("min", 0.9),
        "retrieval.hazard_recall": ("min", 1),
        "retrieval.false_abstention": ("max", 0.1),
        "retrieval.correct_abstention": ("min", 0.95),
        "retrieval.leaks": ("max", 0),
        "runtime.without_model": ("min", 1),
        "runtime.p95_ms": ("max", 300),
    }


@pytest.mark.parametrize(
    "bad", [None, {}, {"min": None}, {"min": True}, {"min": "1"}, {"about": 1}]
)
def test_a_threshold_without_a_number_is_an_error(tmp_path: Path, bad: object) -> None:
    load(tmp_path, GOOD)
    with pytest.raises(run.GateError):
        load(tmp_path, {**GOOD, "retrieval.leaks": bad})


def test_a_missing_or_unknown_threshold_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(run.GateError):
        load(tmp_path, {k: v for k, v in GOOD.items() if k != "retrieval.leaks"})
    with pytest.raises(run.GateError):
        load(tmp_path, {**GOOD, "retrieval.vibes": {"min": 1}})


def test_a_regression_and_a_leak_are_missed_gates() -> None:
    gates = run.thresholds()
    assert not run.missed({"retrieval.precision": 0.97, "retrieval.leaks": 0}, gates, "x")
    assert len(run.missed({"retrieval.precision": 0.96, "retrieval.leaks": 1}, gates, "x")) == 2
    assert run.missed({"retrieval.precision": None}, gates, "x") == [
        "x: retrieval.precision was not measured"
    ]


def test_the_gold_set_is_large_enough_and_points_at_real_guides() -> None:
    rows, library = run.questions(), run.read()
    run.enough(rows)
    with pytest.raises(run.GateError):
        run.enough([r for r in rows if r.language != "ta"])
    texts = {g["key"]: g["texts"] for g in library["guides"]}
    assert all(q.language in texts[q.guide] for q in rows if q.guide)
    assert {q.kind for q in rows} == {*run.KINDS, "none", *run.HIDDEN}


def answer(library: dict, key: str, **change: object) -> run.Asked:  # type: ignore[type-arg]
    guide = next(g for g in library["guides"] if g["key"] == key)
    title, *texts = guide["texts"]["en"]
    reply = {
        "outcome": "answer", "reason": None, "object_id": f"id-{key}", "title": title,
        "content": [{"text": t} for t in texts], **change,
    }  # fmt: skip
    return run.Asked(run.Question("en", "native", "floor-spill", "?", False), reply, 1)


def test_the_judge_sees_wrong_answers_changed_words_and_leaks() -> None:
    library = run.read()
    ids = {g["key"]: f"id-{g['key']}" for g in library["guides"]}
    right = answer(library, "floor-spill")
    wrong = answer(library, "forklift-check")
    changed = answer(library, "floor-spill", title="Other words")
    restricted = answer(library, "cod-review")
    told = answer(library, "floor-spill", outcome="not_permitted", reason="RESTRICTED_ROLE")
    asked = [right, wrong, changed, restricted, told]
    run.judge(asked, library, ids)
    assert [a.right for a in asked] == [True, False, False, False, False]
    assert [a.leak for a in asked] == [False, False, True, True, True]
    assert right.hazards == (1, 1)
    got = run.retrieval(asked)
    assert got["retrieval.leaks"] == 3 and got["retrieval.precision"] == 0.25


def test_drafting_finds_every_step_and_hazard_of_the_sample_documents() -> None:
    got = run.extraction()
    assert got == {
        "extraction.step_recall": 1,
        "extraction.hazard_recall": 1,
        "extraction.invented_blocks": 0,
    }
