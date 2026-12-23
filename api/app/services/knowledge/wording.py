"""Hashes and the values that must survive editing and translation. No database access."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from uuid import UUID

from app.core.security import sha256_hex
from app.models.knowledge import HAZARD_TYPES

_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u200e\u200f"))
_DIGITS = {
    start + i: str(i)
    # Devanagari, Bengali, Tamil, Telugu, Kannada, Malayalam, Arabic, Persian
    for start in (0x0966, 0x09E6, 0x0BE6, 0x0C66, 0x0CE6, 0x0D66, 0x0660, 0x06F0)
    for i in range(10)
}
_CODE = re.compile(r"(?<![A-Za-z0-9-])(?:[A-Z]{1,8}(?:-[A-Z0-9]{1,12})+|[A-Z]{1,8}\d[A-Z0-9]*)"
                   r"(?![A-Za-z0-9])")  # fmt: skip
#: Every spelling of a unit that a translation may use. Anything else blocks approval.
UNITS: dict[str, tuple[str, ...]] = {
    "kg": ("kg", "kgs", "कि.ग्रा.", "किलो", "किग्रा", "ಕೆಜಿ", "ಕೆ.ಜಿ.", "கிலோ", "కిలో", "కేజీ",
           "കിലോ", "কেজি", "كجم", "كغ"),
    "g": ("g", "gm", "ग्राम", "ಗ್ರಾಂ", "கிராம்", "గ్రాము", "ഗ്രാം", "গ্রাম", "غ", "جم"),
    "mg": ("mg", "मिग्रा"),
    "km": ("km", "किमी", "ಕಿಮೀ", "கிமீ", "కిమీ", "കിമീ", "কিমি", "كم"),
    "m": ("m", "metre", "metres", "meter", "meters", "मीटर", "ಮೀಟರ್", "மீட்டர்", "మీటర్",
          "മീറ്റർ", "মিটার", "متر"),
    "cm": ("cm", "सेमी", "सेंमी", "ಸೆಂಮೀ", "செமீ", "సెంమీ", "സെമീ", "সেমি", "سم"),
    "mm": ("mm", "मिमी", "ಮಿಮೀ", "மிமீ", "మిమీ", "മിമീ", "মিমি", "مم"),
    "l": ("l", "litre", "litres", "liter", "liters", "लीटर", "ಲೀಟರ್", "லிட்டர்", "లీటర్",
          "ലിറ്റർ", "লিটার", "لتر"),
    "ml": ("ml", "मिली"),
    "min": ("min", "mins", "minute", "minutes", "minuten", "minutos", "मिनट", "मिनिट", "मिनिटे",
            "ನಿಮಿಷ", "நிமிட", "నిమిష", "മിനിറ്റ്", "മിനിട്ട്", "মিনিট", "دقيقة", "دقائق"),
    "h": ("h", "hr", "hrs", "hour", "hours", "heure", "heures", "stunde", "stunden", "hora",
          "horas", "घंटा", "घंटे", "तास", "ಗಂಟೆ", "மணி", "గంట", "മണിക്കൂർ", "ঘণ্টা", "ساعة",
          "ساعات"),
    "s": ("s", "sec", "secs", "second", "seconds", "secondes", "sekunden", "segundos", "सेकंड",
          "सेकेंड", "ಸೆಕೆಂಡ್", "வினாடி", "నొడి", "సెకన్", "സെക്കൻഡ്", "সেকেন্ড", "ثانية", "ثوان"),
    "°c": ("°c", "° c", "degrees celsius", "डिग्री सेल्सियस"),
    "%": ("%", "percent", "per cent", "٪", "प्रतिशत", "ಶೇಕಡಾ"),
    "rupee": ("rupee", "rupees", "₹", "रुपये", "रुपए", "रुपयांपेक्षा", "रुपयां", "ರೂಪಾಯಿ", "ರೂ",
              "ரூபாய்", "రూపాయ", "രൂപ", "টাকা", "রুপি", "روبية"),
    "v": ("v", "volt", "volts", "वोल्ट"),
    "kv": ("kv",),
    "a": ("a", "amp", "amps"),
    "w": ("w", "watt", "watts"),
    "kw": ("kw",),
    "bar": ("bar",),
    "psi": ("psi",),
    "rpm": ("rpm",),
    "nm": ("nm",),
    "ppm": ("ppm",),
    "db": ("db",),
    "km/h": ("km/h", "kmph"),
    "kpa": ("kpa",),
    "mpa": ("mpa",),
}  # fmt: skip
_UNIT_OF = {name: unit for unit, names in UNITS.items() for name in names}
_UNIT = "|".join(re.escape(n) for n in sorted(_UNIT_OF, key=len, reverse=True))
_NUMBER = r"(?:(?<![^\s(])[-−])?(?<![\d.,])\d+(?:[.,\u00a0\u202f]\d+)*"
#: A Latin unit must end there ("5 m" but not "5 months"). Other scripts add endings to the word.
_VALUE = re.compile(
    rf"(?P<before>₹\s?)?(?P<number>{_NUMBER})"
    rf"(?:[\s-]?(?P<unit>{_UNIT})(?!(?<=[A-Za-z])[A-Za-z]))?",
    re.IGNORECASE,
)
_DECIMAL_COMMA = frozenset({"de", "es", "fr"})


def plain(text: str) -> str:
    """One spelling for text that looks the same: composed, visible characters, ASCII digits."""
    return unicodedata.normalize("NFC", text).translate(_INVISIBLE).translate(_DIGITS)


def squash(text: str) -> str:
    return " ".join(plain(text).split())


def _number(raw: str, language: str) -> str:
    raw = raw.replace("−", "-").replace("\u00a0", "").replace("\u202f", "")
    group, point = (".", ",") if language in _DECIMAL_COMMA else (",", ".")
    # "0.5" written the English way stays a decimal in every language.
    if group == "." and re.fullmatch(r"-?\d+\.\d+", raw) and not re.search(r"\.\d{3}$", raw):
        group, point = ",", "."
    return raw.replace(group, "").replace(point, ".")


def protected(text: str, language: str = "en") -> Counter[str]:
    """Codes, and each number with its unit. An editor or translator must not change them."""
    text = plain(text)
    found: Counter[str] = Counter(m.group(0) for m in _CODE.finditer(text))
    rest = _CODE.sub(" ", text)
    for m in _VALUE.finditer(rest):
        unit = "rupee" if m["before"] else _UNIT_OF.get((m["unit"] or "").lower(), "")
        found[f"{_number(m['number'], language)} {unit}".strip()] += 1
    return found


@dataclass(frozen=True)
class Difference:
    missing: list[str]
    added: list[str]

    def __bool__(self) -> bool:
        return bool(self.missing or self.added)


def compare(
    source: str, target: str, source_lang: str = "en", target_lang: str = "en"
) -> Difference:
    a, b = protected(source, source_lang), protected(target, target_lang)
    return Difference(sorted((a - b).elements()), sorted((b - a).elements()))


# ---------------------------------------------------------------------------- hashes


@dataclass(frozen=True)
class Line:
    key: UUID
    type: str
    text: str


def digest(value: object) -> str:
    return sha256_hex(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    )


def hazard_hash(lines: Iterable[Line], source_hash: str = "") -> str:
    """Covers the text, number and order of the hazard blocks and nothing else."""
    return digest([source_hash, [[x.type, x.text] for x in lines if x.type in HAZARD_TYPES]])


def content_hash(fields: Mapping[str, object], lines: Iterable[Line]) -> str:
    return digest([dict(fields), [[x.key, x.type, x.text] for x in lines]])


# ---------------------------------------------------------------------------- minor revisions


def why_not_minor(
    before: list[Line],
    after: list[Line],
    *,
    fields_before: Mapping[str, object],
    fields_after: Mapping[str, object],
    names: Iterable[str],
    language: str,
) -> list[str]:
    """Reasons a change cannot be called minor (PRD §5). Empty when it can."""
    why = []
    if [(x.key, x.type) for x in before] != [(x.key, x.type) for x in after]:
        why.append("structure")
    if hazard_hash(before) != hazard_hash(after):
        why.append("hazard_text")
    pairs = list(zip(before, after, strict=False))
    texts = [(a.text, b.text) for a, b in pairs]
    texts.append((str(fields_before.get("title", "")), str(fields_after.get("title", ""))))
    if any(compare(a, b, language, language) for a, b in texts):
        why.append("numbers_or_codes")
    wanted = [squash(n).casefold() for n in names if n.strip()]
    for a, b in texts:
        x, y = squash(a).casefold(), squash(b).casefold()
        if any(x.count(n) != y.count(n) for n in wanted):
            why.append("equipment_names")
            break
    rest = {k: v for k, v in fields_before.items() if k != "title"}
    if rest != {k: v for k, v in fields_after.items() if k != "title"}:
        why.append("details")
    return why
