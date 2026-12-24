"""Codes, numbers and units that no edit or translation may change without being noticed."""

from __future__ import annotations

import uuid

import pytest

from app.services.knowledge.wording import (
    Line,
    compare,
    content_hash,
    hazard_hash,
    protected,
    why_not_minor,
)

A, B, C = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


@pytest.mark.parametrize(
    ("text", "language", "found"),
    [
        ("Wait 5 minutes.", "en", {"5 min": 1}),
        ("Wait 5 months.", "en", {"5": 1}),
        ("Use PPE-04 at 2.5 bar.", "en", {"PPE-04": 1, "2.5 bar": 1}),
        ("Pay ₹2,00,000 now.", "en", {"200000 rupee": 1}),
        ("Maximal 2,5 bar.", "de", {"2.5 bar": 1}),
        ("५ मिनट रुकें।", "hi", {"5 min": 1}),
        ("೧೦ ನಿಮಿಷ ಕಾಯಿರಿ.", "kn", {"10 min": 1}),
        ("5 நிமிடங்கள் காத்திருக்கவும்.", "ta", {"5 min": 1}),
        ("انتظر ٥ دقائق بجانب PMP-7.", "ar", {"5 min": 1, "PMP-7": 1}),
        ("Keep below -18 °C.", "en", {"-18 °c": 1}),
        ("Keep 1 m away.", "en", {"1 m": 1}),
    ],
)
def test_values_are_read_in_any_script(text: str, language: str, found: dict[str, int]) -> None:
    assert dict(protected(text, language)) == found


@pytest.mark.parametrize(
    ("source", "target", "missing", "added"),
    [
        ("Keep 1 m away.", "1 मीटर दूर रहें।", [], []),
        ("Keep 1 m away.", "1 किमी दूर रहें।", ["1 m"], ["1 km"]),
        ("Lift 20 kg.", "20 उठाएँ।", ["20 kg"], ["20"]),
        ("Set 2.5 bar.", "25 bar पर रखें।", ["2.5 bar"], ["25 bar"]),
        ("Use valve V-12.", "वाल्व V-21 लगाएँ।", ["V-12"], ["V-21"]),
        ("Wait 5 min, then 5 min.", "5 मिनट रुकें।", ["5 min"], []),
    ],
)
def test_a_changed_value_is_found(
    source: str, target: str, missing: list[str], added: list[str]
) -> None:
    gap = compare(source, target, "en", "hi")
    assert (gap.missing, gap.added) == (missing, added)


def _lines(**text: str) -> list[Line]:
    base = {"a": "Stop pump PMP-7.", "b": "Wait 5 minutes.", "c": "Pressure can injure you."}
    base |= text
    return [
        Line(A, "step", base["a"]),
        Line(B, "step", base["b"]),
        Line(C, "warning", base["c"]),
    ]


def _why(after: list[Line], **fields: object) -> list[str]:
    before: dict[str, object] = {"title": "Pump", "risk": "HIGH", "audience": []}
    return why_not_minor(
        _lines(),
        after,
        fields_before=before,
        fields_after=before | fields,
        names=["Kirloskar KDS"],
        language="en",
    )


def test_a_spelling_fix_is_minor() -> None:
    assert _why(_lines(a="Stop the pump PMP-7.")) == []


@pytest.mark.parametrize(
    ("after", "fields", "reason"),
    [
        (_lines(b="Wait 6 minutes."), {}, "numbers_or_codes"),
        (_lines(b="Wait 5 hours."), {}, "numbers_or_codes"),
        (_lines(a="Stop pump PMP-8."), {}, "numbers_or_codes"),
        (_lines(c="Pressure can hurt you."), {}, "hazard_text"),
        (_lines(a="Stop pump PMP-7 on the Kirloskar KDS."), {}, "equipment_names"),
        (_lines()[:2], {}, "structure"),
        ([_lines()[1], _lines()[0], _lines()[2]], {}, "structure"),
        ([Line(A, "note", "Stop pump PMP-7."), *_lines()[1:]], {}, "structure"),
        (_lines(), {"risk": "MEDIUM"}, "details"),
        (_lines(), {"audience": ["supervisor"]}, "details"),
        (_lines(), {"title": "Pump 2"}, "numbers_or_codes"),
    ],
)
def test_these_changes_are_never_minor(
    after: list[Line], fields: dict[str, object], reason: str
) -> None:
    assert reason in _why(after, **fields)


def test_hashes_cover_what_they_should() -> None:
    lines = _lines()
    assert hazard_hash(lines) == hazard_hash(_lines(a="Other"))
    assert hazard_hash(lines) != hazard_hash(_lines(c="Other"))
    # Two hazards that swap places are a change.
    two = [*lines, Line(A, "prohibition", "Do not run.")]
    assert hazard_hash(two) != hazard_hash([two[3], *two[:3]])
    # A translated hazard is checked again when its source changes.
    assert hazard_hash(lines, "1") != hazard_hash(lines, "2")
    assert content_hash({"title": "a"}, lines) != content_hash({"title": "b"}, lines)
