"""P5.6: files that translators work with, and strings that follow their source."""

from __future__ import annotations

import random

import pytest

from app.core import cells
from app.services.learn import captions
from app.services.studio import xliff
from app.services.studio.strings import Found, Known, align, find, put

NASTY = [
    "=HYPERLINK(\"http://x\")", "+1", "-1", "@SUM(A1)", "'quoted", "''", "\ttab", " space ",
    "a,b;\"c\"\nline two\r\nline three\r", "<b>&amp; ]]> \"q\" 'a'</b>", "पंप V-12 बंद करें।",
    "\u200fمرحبا\u200e", "𝔘 😀", "0", "1. Close valve V-12.", "\u00a0nbsp", "--", "\n\n", "",
]  # fmt: skip


def test_a_spreadsheet_never_sees_a_formula_and_nothing_is_lost() -> None:
    text = cells.write([[x, "x"] for x in NASTY])
    assert [r[0] for r in cells.read(text)] == NASTY
    for x in NASTY:
        assert not cells.cell(x).startswith(("=", "+", "-", "@", "\t", "\r"))


def test_xliff_gives_back_every_character() -> None:
    units = [xliff.Unit(f"k/{i}", x, x[::-1], x, "approved", x) for i, x in enumerate(NASTY)]
    file = xliff.read(xliff.write("A & B", "en", "hi", units))
    assert (file.source_language, file.language) == ("en", "hi")
    assert [(u.key, u.source, u.target) for u in file.units] == [
        (u.key, u.source, u.target) for u in units
    ]


def test_xliff_from_random_text() -> None:
    rng = random.Random(7)
    pool = "ab <>&\"'\r\n\t=;कि\u200d😀\u2028"
    units = [
        xliff.Unit(str(i), *("".join(rng.choices(pool, k=rng.randrange(40))) for _ in range(2)))
        for i in range(500)
    ]
    file = xliff.read(xliff.write("x", "en", "hi", units))
    assert [(u.source, u.target) for u in file.units] == [(u.source, u.target) for u in units]


@pytest.mark.parametrize(
    "text",
    [
        "", "not xml", "<a/>", '<xliff version="2.0"/>',
        '<!DOCTYPE x [<!ENTITY a "b">]><xliff version="1.2">&a;</xliff>',
        '<!DOCTYPE x SYSTEM "file:///etc/passwd"><xliff version="1.2"/>',
    ],
)  # fmt: skip
def test_a_hostile_or_other_file_is_refused(text: str) -> None:
    with pytest.raises(xliff.XliffError):
        xliff.read(text)


def test_marks_inside_a_target_lose_only_their_tags() -> None:
    text = xliff.write("x", "en", "hi", [xliff.Unit("1", "Press OK", "OK")])
    text = text.replace(">OK</target>", '><g id="1">OK</g> <x id="2"/>दबाएँ</target>')
    assert xliff.read(text).units[0].target == "OK दबाएँ"


def test_subtitles_can_be_read_again() -> None:
    cues = [
        {"start": 0.5, "end": 2.25, "text": "Hello & <welcome>"},
        {"start": 3601.0, "end": 3602.999, "text": "Two\n\nlines"},
    ]
    vtt, srt = captions.write(cues, "vtt"), captions.write(cues, "srt")
    assert vtt.startswith("WEBVTT\n\n00:00:00.500 --> 00:00:02.250\nHello &amp; &lt;welcome>")
    assert "1\n00:00:00,500 --> 00:00:02,250\nHello" in srt
    for text in (vtt, srt):
        read, problems = captions.read(text, 4000)
        assert problems == []
        assert [(c["start"], c["end"]) for c in read] == [(0.5, 2.25), (3601.0, 3602.999)]


def test_every_text_of_a_course_is_found_and_put_back() -> None:
    doc = {
        "title": "Pumps", "description": "About pumps", "ordered": True,
        "steps": [
            {
                "key": "k1", "title": "Read", "bank_id": None,
                "body": {"kind": "lesson", "blocks": [
                    {"type": "warning", "text": "Hot.", "items": [], "upload_id": "u"},
                    {"type": "list", "text": "", "items": ["One", "Two"]},
                ]},
            },
            {
                "key": "k2", "title": "Quiz", "bank_id": "b", "body": {"kind": "quiz"},
                "questions": [{"kind": "single", "prompt": "Why?", "explanation": "",
                               "choices": [{"text": "A", "right": True}]}],
            },
        ],
    }  # fmt: skip
    found = {f.key: f for f in find(doc)}
    assert [f.text for f in found.values()] == [
        "Pumps", "About pumps", "Read", "Hot.", "One", "Two", "Quiz", "Why?", "A",
    ]  # fmt: skip
    assert found["steps/k1/body/blocks/0/text"].hazard
    out = put(doc, {k: f.text.upper() for k, f in found.items()})
    assert out["steps"][0]["body"]["blocks"][1]["items"] == ["ONE", "TWO"]
    assert out["steps"][1]["questions"][0]["choices"] == [{"text": "A", "right": True}]
    assert out["steps"][0]["body"]["blocks"][0]["upload_id"] == "u"
    assert out["steps"][0]["body"]["kind"] == "lesson"
    assert doc["title"] == "Pumps"


def test_a_new_paragraph_does_not_make_the_others_look_changed() -> None:
    old = [Known(i, f"b/{i}", t) for i, t in enumerate(["One", "Two", "Three"])]
    new = [Found(f"b/{i}", t, "", False) for i, t in enumerate(["New", "One", "2", "Three"])]
    got = [(f.text, k.text if k else None) for f, k in align(old, new)]
    assert got == [("New", None), ("One", "One"), ("2", "Two"), ("Three", "Three")]
