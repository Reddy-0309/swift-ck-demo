"""Indic text handling: normalisation, loose romanisation for transliterated queries,
and protected-term checks for translations.

Romanised matching is a baseline for code-mixed and transliterated queries; per-language
quality must be measured in benchmark B2 before any claim is made.
"""

from __future__ import annotations

import re
import unicodedata

from indic_transliteration import sanscript

SCRIPTS = {
    "kn": sanscript.KANNADA,
    "hi": sanscript.DEVANAGARI,
    "mr": sanscript.DEVANAGARI,
    "ta": sanscript.TAMIL,
    "te": sanscript.TELUGU,
    "ml": sanscript.MALAYALAM,
    "bn": sanscript.BENGALI,
}

LANGUAGE_NAMES = {
    "en": "English",
    "kn": "Kannada",
    "hi": "Hindi",
    "mr": "Marathi",
    "ta": "Tamil",
    "te": "Telugu",
    "ml": "Malayalam",
    "bn": "Bengali",
}

_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍﻿"))
_CODE = re.compile(r"\b[A-Z]{1,8}(?:-[A-Z0-9]{1,12})+\b")
_UNIT = (
    r"(?:kg|g|mg|km|m|cm|mm|l|ml|min|mins|minutes|h|hr|hrs|hours|s|sec|seconds|°c|%|v|a|w|kw|"
    r"bar|psi|rpm|nm)"
)
_MEASURE = re.compile(rf"\b\d+(?:[.,]\d+)?\s?{_UNIT}\b", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")

_NATIVE_DIGITS = {}
for _start in (0x0966, 0x09E6, 0x0BE6, 0x0C66, 0x0CE6, 0x0D66):
    for _i in range(10):
        _NATIVE_DIGITS[_start + _i] = str(_i)


def normalise(text: str) -> str:
    return unicodedata.normalize("NFC", text).translate(_ZERO_WIDTH).translate(_NATIVE_DIGITS)


def _fold_roman(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_only = "".join(c for c in decomposed if not unicodedata.combining(c)).lower()
    for src, dst in (
        ("aa", "a"),
        ("ee", "i"),
        ("ii", "i"),
        ("oo", "u"),
        ("uu", "u"),
        ("w", "v"),
        ("sh", "s"),
        ("ph", "f"),
        ("th", "t"),
        ("dh", "d"),
        ("kh", "k"),
        ("gh", "g"),
        ("ch", "c"),
        ("bh", "b"),
        ("z", "j"),
    ):
        ascii_only = ascii_only.replace(src, dst)
    return ascii_only


def romanise(text: str, language: str) -> str:
    """Loose Latin form of Indic text, used to match transliterated queries."""
    script = SCRIPTS.get(language)
    text = normalise(text)
    if script:
        text = sanscript.transliterate(text, script, sanscript.IAST)
    return _fold_roman(text)


def tokens(text: str) -> list[str]:
    """Word tokens. Combining marks (Indic vowel signs, virama) stay inside the word, and
    hyphenated identifiers such as ``EST-1`` stay whole."""
    out: list[str] = []
    current: list[str] = []

    def flush() -> None:
        word = "".join(current).strip("-")
        if word:
            out.append(word.lower())
        current.clear()

    for ch in normalise(text):
        if ch.isalnum() or unicodedata.category(ch).startswith("M") or (ch == "-" and current):
            current.append(ch)
        else:
            flush()
    flush()
    return out


def roman_tokens(text: str, language: str) -> list[str]:
    return [t for t in (_fold_roman(tok) for tok in tokens(romanise(text, language))) if t]


def is_latin(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and all(ord(c) < 0x250 for c in letters)


def protected_terms(text: str) -> set[str]:
    """Codes, measurements and numbers that translation and TTS must not alter."""
    text = normalise(text)
    terms = set(_CODE.findall(text))
    terms |= {re.sub(r"\s+", " ", m.group(0)).lower() for m in _MEASURE.finditer(text)}
    terms |= set(_NUMBER.findall(text))
    return terms


def missing_protected_terms(source: str, translation: str) -> list[str]:
    target = normalise(translation)
    target_lower = re.sub(r"\s+", " ", target.lower())
    missing: list[str] = []
    for term in sorted(protected_terms(source)):
        haystack = target if _CODE.fullmatch(term) else target_lower
        if term not in haystack:
            missing.append(term)
    return missing
