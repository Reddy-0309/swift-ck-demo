"""How a question's words are compared with the words of a guide."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.knowledge import matching, search


def best(asked: str, term: str) -> tuple[float, bool]:
    (a,), (b,) = matching.terms(asked), matching.terms(term)
    return matching.likeness(a, b)


@pytest.mark.parametrize(
    ("asked", "term"),
    [
        ("parcels", "parcel"), ("tyres", "tyre"), ("batteries", "battery"),
        ("parcel", "ಪಾರ್ಸೆಲ್"), ("parcel", "பார்சல்"), ("forklift", "फोर्कलिफ्ट"),
        ("grahak", "ग्राहक"), ("déchiré", "dechire"),
    ],
)  # fmt: skip
def test_the_same_word_written_another_way(asked: str, term: str) -> None:
    score, guess = best(asked, term)
    assert score >= 0.7 and not guess


@pytest.mark.parametrize(
    ("asked", "term"), [("extingusher", "extinguisher"), ("custmer", "customer")]
)
def test_a_misspelling_is_only_a_guess(asked: str, term: str) -> None:
    score, _ = best(asked, term)
    assert 0 < score < 1


@pytest.mark.parametrize(
    ("asked", "term"), [("belt", "bolt"), ("lock", "clock"), ("open", "oven"), ("fire", "tyre")]
)
def test_different_words_stay_apart(asked: str, term: str) -> None:
    assert best(asked, term)[0] == 0


def test_codes_ignore_case_and_hyphens() -> None:
    for written in ("CV-1000", "cv-1000", "CV1000"):
        assert matching.codes(f"belt of {written} slips") == {"CV1000"}
    assert not matching.codes("wait 5 minutes, then 60 more")


def test_words_in_brackets_or_with_marks_are_found() -> None:
    assert matching.words("Stop! (wet-floor) «sol»") == ["stop", "wet", "floor", "sol"]
    assert "ಹರಿದಿದೆ" in matching.words("ಪೆಟ್ಟಿಗೆ ಹರಿದಿದೆ.")


def test_an_empty_or_strange_question_has_no_terms() -> None:
    for text in ("", "???", "the of and", "🙂"):
        assert matching.terms(text) == []


@pytest.mark.parametrize(
    "change", [{"coverage": 0}, {"margin": 1}, {"index_version": 0}, {"coverage": None}]
)
def test_a_wrong_calibration_stops_the_search(
    change: dict[str, object], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = {"index_version": matching.INDEX_VERSION, "coverage": 0.5, "margin": 0.1}
    (tmp_path / "calibration.json").write_text(json.dumps(good | change))
    monkeypatch.setattr(search, "__file__", str(tmp_path / "search.py"))
    search.calibration.cache_clear()
    try:
        with pytest.raises((RuntimeError, TypeError)):
            search.calibration()
    finally:
        search.calibration.cache_clear()
