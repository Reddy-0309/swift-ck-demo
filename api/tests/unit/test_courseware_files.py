"""Packages and videos that clients might send, good and hostile, read by the real child process."""

from __future__ import annotations

import io
import stat
import zipfile
from pathlib import Path

import pytest

from app import parsing
from app.parsing import courseware, video
from app.services.learn import captions
from tests.school import archive, cmi5, movie, scorm, tincan

PAGE = {"p.html": "x"}
MANIFEST = (
    '<manifest identifier="m"><resources>'
    '<resource identifier="r" adlcp:scormtype="sco" href="{}" xmlns:adlcp="a"/>'
    "</resources></manifest>"
)


def read(data: bytes) -> dict:  # type: ignore[type-arg]
    with parsing.run("package", data, timeout=60) as out:
        for f in out.reply["files"]:
            assert len(out.file(f["name"])) == f["size"]
        return out.reply


def refused(data: bytes) -> str:
    with pytest.raises(parsing.ParseError) as caught:
        read(data)
    return caught.value.code


def named(name: str, mode: int = 0) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        info = zipfile.ZipInfo(name)
        info.external_attr = mode << 16
        z.writestr(info, "/etc/passwd")
        z.writestr("imsmanifest.xml", MANIFEST.format("p.html"))
    return out.getvalue()


def test_scorm_12_with_several_items_and_what_is_not_supported() -> None:
    extra = (
        "<adlcp:masteryscore>80</adlcp:masteryscore><adlcp:prerequisites>i0</adlcp:prerequisites>"
    )
    reply = read(scorm("Start", "Valves", extra=extra))
    assert (reply["standard"], reply["title"]) == ("scorm12", "Pump safety")
    assert [(i["title"], i["path"], i["query"], i["mastery"]) for i in reply["items"]] == [
        ("Start", "p0.html", "?n=0", 80.0),
        ("Valves", "p1.html", "?n=1", 80.0),
    ]
    assert reply["warnings"] == ["prerequisites_not_supported"]


def test_scorm_2004_and_its_sequencing_warning() -> None:
    rules = "<imsss:sequencing><imsss:controlMode flow='true'/></imsss:sequencing>"
    reply = read(scorm("One", version="2004 4th Edition", more=rules))
    assert (reply["standard"], reply["warnings"]) == ("scorm2004", ["sequencing_not_supported"])
    assert read(scorm("One", version="2004 3rd Edition"))["warnings"] == []


def test_cmi5_and_xapi() -> None:
    [au] = read(cmi5())["items"]
    assert (au["id"], au["mastery"], au["move_on"], au["data"]) == (
        "https://x.test/au1", 0.8, "Passed", "mode=1",
    )  # fmt: skip
    reply = read(tincan())
    assert (reply["standard"], reply["items"][0]["title"]) == ("xapi", "Ladders")


def test_a_folder_around_the_package_is_accepted() -> None:
    inside = zipfile.ZipFile(io.BytesIO(scorm("A")))
    wrapped = archive({f"export/{n}": inside.read(n) for n in inside.namelist()})
    assert read(wrapped)["items"][0]["path"] == "p0.html"


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"not a zip at all", "not_a_zip"),
        (named("../evil.html"), "unsafe_path"),
        (named("/etc/evil"), "unsafe_path"),
        (named("C:evil"), "unsafe_path"),
        (named("link", stat.S_IFLNK | 0o777), "unsafe_file"),
        (archive({"a.html": "x", "A.html": "y", "imsmanifest.xml": "<m/>"}), "duplicate_name"),
        (archive({"inner.zip": "x", "imsmanifest.xml": "<m/>"}), "nested_archive"),
        (archive(PAGE), "manifest_missing"),
        (archive({"imsmanifest.xml": "<manifest>", **PAGE}), "manifest_unreadable"),
        (archive({"imsmanifest.xml": "<manifest/>", **PAGE}), "nothing_to_launch"),
        (archive({"imsmanifest.xml": MANIFEST.format("no.html"), **PAGE}), "launch_file_missing"),
        (archive({"imsmanifest.xml": MANIFEST.format("../p.html"), **PAGE}), "unsafe_path"),
        (
            archive({"imsmanifest.xml": MANIFEST.format("https://evil.test/"), **PAGE}),
            "content_elsewhere",
        ),
        (archive({"imsmanifest.xml": "<m/>", "big.txt": b"0" * 30_000_000}), "too_compressed"),
    ],
)
def test_hostile_and_broken_packages(data: bytes, code: str) -> None:
    assert refused(data) == code


def test_an_xml_attack_in_the_manifest() -> None:
    bomb = (
        '<!DOCTYPE m [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
        "<manifest><title>&b;</title></manifest>"
    )
    outside = '<!DOCTYPE m [<!ENTITY x SYSTEM "file:///etc/passwd">]><manifest>&x;</manifest>'
    for manifest in (bomb, outside):
        assert refused(archive({"imsmanifest.xml": manifest, **PAGE})) == "manifest_unreadable"


def test_a_size_that_lies_does_not_help(tmp_path: Path, monkeypatch) -> None:
    """The limit counts real bytes, not the sizes the archive claims."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(courseware, "MAX_BYTES", 5)
    (tmp_path / "input").write_bytes(archive({"imsmanifest.xml": "<m/>", "a.txt": "0123456789"}))
    with pytest.raises(parsing.ParseError) as caught:
        courseware.unpack(tmp_path / "input")
    assert caught.value.code == "too_large"


# ---------------------------------------------------------------------------- video


def build(data: bytes, kind: str = "video/mp4") -> dict:  # type: ignore[type-arg]
    with parsing.run("video", data, timeout=120, kind=kind) as out:
        assert out.file("thumbnail.jpg").startswith(b"\xff\xd8\xff")
        for r in out.reply["renditions"]:
            for i in range(len(r["segments"])):
                assert out.path(f"{r['name']}_{i:05d}.ts").stat().st_size > 0
        return out.reply


def test_a_landscape_video_gets_every_step_up_to_its_own_size() -> None:
    reply = build(movie("1280x720", 7))
    assert [(r["name"], r["width"], r["height"]) for r in reply["renditions"]] == [
        ("360p", 640, 360), ("480p", 854, 480), ("720p", 1280, 720),
    ]  # fmt: skip
    assert reply["sound"] is True
    assert [round(x) for x in reply["renditions"][0]["segments"]] == [6, 1]


def test_a_portrait_video_keeps_its_shape() -> None:
    reply = build(movie("480x854", 2))
    assert (reply["width"], reply["height"]) == (480, 854)
    assert [(r["name"], r["width"], r["height"]) for r in reply["renditions"]] == [
        ("360p", 360, 640), ("480p", 480, 854),
    ]  # fmt: skip


def test_a_very_small_video_without_sound_is_not_enlarged() -> None:
    reply = build(movie("176x144", 2, False))
    assert [(r["name"], r["height"]) for r in reply["renditions"]] == [("144p", 144)]
    assert reply["sound"] is False


def test_a_file_that_is_not_a_video() -> None:
    with pytest.raises(parsing.ParseError) as caught:
        build(b"#EXTM3U\nfile:///etc/passwd\n")
    assert caught.value.code == "video_unreadable"
    assert video.size_of(1920, 804, 360) == (860, 360)


# ---------------------------------------------------------------------------- captions


def test_captions_in_both_formats() -> None:
    vtt = (
        "\ufeffWEBVTT\n\nNOTE by hand\n\n1\n"
        "00:01.000 --> 00:03.000 align:start\n<v Asha>Close <b>V-12</b>\n"
    )
    srt = "1\r\n00:00:01,000 --> 00:00:03,500\r\nClose V-12\r\nslowly\r\n"
    assert captions.read(vtt, 10) == ([{"start": 1.0, "end": 3.0, "text": "Close V-12"}], [])
    cues, problems = captions.read(srt, 10)
    assert (cues[0]["text"], problems) == ("Close V-12\nslowly", [])


def test_each_mistake_in_captions_names_its_line() -> None:
    text = (
        "WEBVTT\n\n00:01.000 --> 00:00.500\nA\n\n00:05.000 --> 00:06.000\nB\n\n"
        "00:02.000 --> 00:03.000\nC\n\n00:99.000 --> 00:07.000\nD\n\n00:20.000 --> 00:21.000\nE\n\n"
        "00:08.000 --> 00:09.000\n\nloose words\n"
    )
    _, problems = captions.read(text, 10)
    assert [(p.line, p.code) for p in problems] == [
        (3, "ends_before_start"), (9, "out_of_order"), (12, "bad_time"), (15, "after_the_end"),
        (18, "no_words"), (20, "no_time"),
    ]  # fmt: skip
    assert captions.read("", 10)[1][0].code == "no_captions"
