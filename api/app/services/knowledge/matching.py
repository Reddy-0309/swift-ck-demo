"""How words are compared across spellings and scripts. No database access, no model.

A term has three forms: the word itself, a Latin spelling of its sound, and a sound key without
vowels. "parcel", "parsal" and "ಪಾರ್ಸೆಲ್" share the key "prsl".
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache

from app.services.knowledge.wording import plain

#: Raise this when terms are made differently. The worker then rebuilds the index.
INDEX_VERSION = 1
MAX_TERM = 60

# The Indian blocks share one layout, so one table covers Devanagari to Malayalam.
_BLOCKS = (0x0900, 0x0980, 0x0B80, 0x0C00, 0x0C80, 0x0D00)
_VOWELS = {
    0x05: "a", 0x06: "a", 0x07: "i", 0x08: "i", 0x09: "u", 0x0A: "u", 0x0B: "ri", 0x0D: "e",
    0x0E: "e", 0x0F: "e", 0x10: "ai", 0x11: "o", 0x12: "o", 0x13: "o", 0x14: "au",
}  # fmt: skip
_CONSONANTS = dict(
    zip(
        range(0x15, 0x3A),
        "k kh g gh n ch ch j jh n t th d dh n t th d dh n n p ph b bh m y r r l l l v sh sh s h"
        .split(),
        strict=True,
    )
)  # fmt: skip
_SIGNS = {
    0x3E: "a", 0x3F: "i", 0x40: "i", 0x41: "u", 0x42: "u", 0x43: "ri", 0x45: "e", 0x46: "e",
    0x47: "e", 0x48: "ai", 0x49: "o", 0x4A: "o", 0x4B: "o", 0x4C: "au",
}  # fmt: skip
_VIRAMA, _NUKTA, _ANUSVARA, _CHANDRABINDU = 0x4D, 0x3C, 0x02, 0x01
_CHILLU = dict(zip(range(0x0D7A, 0x0D80), "nnrllk", strict=True))
_ARABIC = {
    "ا": "a", "ب": "b", "ت": "t", "ث": "th", "ج": "j", "ح": "h", "خ": "kh", "د": "d", "ذ": "d",
    "ر": "r", "ز": "z", "س": "s", "ش": "sh", "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a",
    "غ": "g", "ف": "f", "ق": "q", "ك": "k", "ل": "l", "م": "m", "ن": "n", "ه": "h", "و": "w",
    "ي": "y", "ء": "",
}  # fmt: skip
_ARABIC_FORMS = str.maketrans("أإآٱىئؤةگپچ", "ااااييوهكبج")

#: Words that say nothing about the subject, in every script and in common Latin spellings.
STOP = frozenset(
    """
    a an the and or of to in on at by for from with without is are was be been do does did done i me
    my we our you your it its this that these those there here what when where which who
    whom why how
    if then than as so not no can could should would will shall may must have has had any some about
    into out up down over before after during while please tell show need want get got make keep
    happen happens happened something someone thing things procedure guide steps step way right
    le la les un une des du de et ou en au aux que qui quoi comment quand si est sont je il elle on
    mon ma mes dans pour par sur avec dois faut faire fait ce cette ces se ne pas plus
    el los las una uno unos y o del al como cuando es son mi mis hay que con por para se lo su hacer
    hago debo si no
    der die das den dem ein eine einen einem einer und oder von zu im am ist sind ich wie was wann
    wenn muss soll mit auf für nicht man mache tun bei zum zur wird werden
    kya kaise kaisa kab kahan hai hain ho ka ki ke ko se mein me par aur ya agar to kare karen karna
    karein karu hota hoti raha rahi gaya gayi hua wala
    enu yenu hege yavaga elli madabeku maadabeku maduvudu beku idre idare mattu
    enna eppadi epdi eppo enge seiya seyya vendum venum irundhal pannanum panna matrum
    emi ela eppudu ekkada cheyali cheyyali undi unte mariyu
    entha engane eppol evide cheyyanam venam
    kay kase kashi kadhi kuthe karave karayche aahe aani
    ki kore kivabe kokhon kothay korbo korte hobe ebong
    क्या कैसे कैसा कब कहाँ कहां है हैं हो का की के को से में पर और या अगर तो करें करना करूँ करूं करे होता
    होती गया गई हुआ हुई मैं मुझे यह वह इस उस न ना नहीं पहले बाद लिए
    काय कसे कशी कधी कुठे करावे करायचे आहे आहेत आणि किंवा जर तर मी हे ते चा ची चे च्या ला
    ಏನು ಹೇಗೆ ಯಾವಾಗ ಎಲ್ಲಿ ಮಾಡಬೇಕು ಮಾಡುವುದು ಬೇಕು ಇದ್ದರೆ ಇದೆ ಮತ್ತು ಅಥವಾ ನಾನು ಈ ಆ
    என்ன எப்படி எப்போது எங்கே செய்ய வேண்டும் இருந்தால் மற்றும் அல்லது நான் இந்த அந்த ஒரு
    ఏమి ఎలా ఎప్పుడు ఎక్కడ చేయాలి ఉంది ఉంటే మరియు లేదా నేను ఈ ఆ ఒక
    എന്ത് എങ്ങനെ എപ്പോൾ എവിടെ ചെയ്യണം വേണം ഉണ്ട് ഉണ്ടെങ്കിൽ ഒരു ഞാൻ ഈ ആ
    কি কী কিভাবে কীভাবে কখন কোথায় করব করবো করতে হবে হয় এবং বা যদি তাহলে আমি এই সেই একটি
    ما ماذا كيف متى أين هل في من على إلى الى عن مع إذا اذا أو و ثم
    يجب أن ان هذا هذه لا هو هي عند أفعل افعل
    """.split()
)  # fmt: skip

_CODE = re.compile(
    r"(?<![^\W_])([A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,12})*-?\d[A-Za-z0-9-]*[A-Za-z0-9]"
    r"|[A-Za-z]{1,8}-?\d)"
    r"(?![^\W_])"
)
_UPPER_CODE = re.compile(r"(?<![A-Za-z0-9-])[A-Z]{2,8}(?:-[A-Z0-9]{1,12})+(?![A-Za-z0-9])")
_LATIN_ENDINGS = ("ings", "ing", "edly", "ed", "es", "ly", "s")


def _is_word(ch: str) -> bool:
    return unicodedata.category(ch)[0] in "LMN"


def words(text: str) -> list[str]:
    """Runs of letters with their vowel signs. ``\\w`` would cut Indian words apart."""
    out, word = [], ""
    for ch in plain(text).casefold():
        if _is_word(ch):
            word += ch
        elif word:
            out.append(word)
            word = ""
    return [*out, word] if word else out


def _strip_accents(word: str) -> str:
    """For Latin and Arabic only. In Indian scripts the marks are vowels."""
    if word.isascii():
        return word
    first = next((c for c in word if c.isalpha()), "")
    if "ARABIC" in unicodedata.name(first, ""):
        bare = "".join(c for c in word if unicodedata.category(c) != "Mn").translate(_ARABIC_FORMS)
        for start in ("وال", "بال", "كال", "فال", "لل", "ال"):
            if bare.startswith(start) and len(bare) - len(start) >= 3:
                return bare[len(start) :]
        return bare
    if "LATIN" in unicodedata.name(first, ""):
        return "".join(
            c for c in unicodedata.normalize("NFD", word) if not unicodedata.combining(c)
        )
    return word


@lru_cache(maxsize=20_000)
def normal(word: str) -> str:
    return _strip_accents(unicodedata.normalize("NFC", word))[:MAX_TERM]


_STOP = frozenset(normal(w) for w in STOP)


def code_words(text: str) -> set[str]:
    text = plain(text)
    return {m.group(0) for p in (_CODE, _UPPER_CODE) for m in p.finditer(text)}


def codes(text: str) -> set[str]:
    """Codes such as "CV-1000", whatever their case or hyphens. "5 min" and "60" are not codes."""
    return {squeeze(c) for c in code_words(text)}


def squeeze(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


@lru_cache(maxsize=20_000)
def latin(word: str) -> str:
    """The sound of a word in Latin letters, near enough to compare with what people type."""
    out: list[str] = []
    pending = False  # a consonant that still carries its own "a"
    for ch in word:
        point = ord(ch)
        base = next((b for b in _BLOCKS if b <= point < b + 0x80), None)
        if point in _CHILLU:
            out.append(("a" if pending else "") + _CHILLU[point])
            pending = False
            continue
        if base is None:
            out.append(("a" if pending else "") + _ARABIC.get(ch, ch))
            pending = False
            continue
        offset = point - base
        if offset in _CONSONANTS:
            out.append(("a" if pending else "") + _CONSONANTS[offset])
            pending = True
        elif offset in _SIGNS:
            out.append(_SIGNS[offset])
            pending = False
        elif offset == _VIRAMA:
            pending = False
        elif offset in (_ANUSVARA, _CHANDRABINDU):
            out.append(("a" if pending else "") + "n")
            pending = False
        elif offset in _VOWELS:
            out.append(("a" if pending else "") + _VOWELS[offset])
            pending = False
        elif offset == _NUKTA:
            continue
        # The last "a" of a word is silent in most of these languages, so it is left out.
    return "".join(out)


_FOLD = (
    (re.compile(r"tion"), "san"),
    (re.compile(r"c(?=[eiy])"), "s"),
    (re.compile(r"g(?=[eiy])"), "j"),
    (re.compile(r"ck|qu|q"), "k"),
    (re.compile(r"x"), "ks"),
    (re.compile(r"ph|f"), "p"),
    (re.compile(r"sch|sh|ch|z|j|c(?=h)"), "s"),
    (re.compile(r"c"), "k"),
    (re.compile(r"zh"), "l"),
    (re.compile(r"(?<=[^aeiou])h"), ""),
    (re.compile(r"(?<=[^aeiou])y"), ""),
    (re.compile(r"[gk]"), "k"),
    (re.compile(r"[dt]"), "t"),
    (re.compile(r"[bp]"), "p"),
    (re.compile(r"w"), "v"),
    (re.compile(r"ee|ii|y"), "i"),
    (re.compile(r"oo|uu"), "u"),
    (re.compile(r"aa"), "a"),
    (re.compile(r"m(?=[pt])"), "n"),
    (re.compile(r"(.)\1+"), r"\1"),
)


@lru_cache(maxsize=20_000)
def folded(word: str) -> str:
    """One spelling for sounds that people write in several ways."""
    out = latin(word)
    if not out.isascii():
        out = "".join(c for c in out if c.isascii())
    for pattern, to in _FOLD:
        out = pattern.sub(to, out)
    return out.rstrip("aeiou") or out


@lru_cache(maxsize=20_000)
def sound(word: str) -> str:
    """Consonants only, with one mark for a vowel at the start. Digits stay as they are."""
    if word.startswith("#") or word.isdigit():
        return word
    f = folded(word)
    if not f:
        return word[:MAX_TERM]
    return ("a" if f[0] in "aeiou" else "") + re.sub("[aeiou]", "", f)


def stem(word: str) -> str:
    """Light English endings. Other languages rely on the shared beginning of a word."""
    if not word.isascii() or len(word) < 4:
        return word
    for end in _LATIN_ENDINGS:
        if (
            len(word) > 4
            and word.endswith(end)
            and len(word) - len(end) >= 3
            and not word.endswith("ss")
        ):
            word = word[: -len(end)]
            break
    if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "ls":
        word = word[:-1]
    return word.removesuffix("e")


def terms(text: str) -> list[str]:
    """Words that mean something, then codes with a "#"."""
    found = [n for w in words(text) if (n := normal(w)) and n not in _STOP and not _single(n)]
    return found + ["#" + c for c in sorted(codes(text))]


def _single(word: str) -> bool:
    return len(word) == 1 and not word.isdigit()


@dataclass(frozen=True)
class Posting:
    term: str
    sound: str
    weight: float


def postings(parts: Iterable[tuple[float, str]]) -> list[Posting]:
    """What the index stores for one text: ``parts`` are weighted pieces such as the title."""
    counts: Counter[str] = Counter()
    for weight, text in parts:
        for term in terms(text):
            counts[term] += weight  # type: ignore[assignment]
    return [Posting(t, sound(t)[:MAX_TERM], float(w)) for t, w in sorted(counts.items())]


# ---------------------------------------------------------------------------- comparing


def distance(a: str, b: str, limit: int) -> int:
    """Edits between two words, counting two swapped letters as one. Stops above ``limit``."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before: list[int] = []
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        older, before, row = before, row, [i]
        for j, y in enumerate(b, 1):
            best = min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                best = min(best, older[j - 2] + 1)
            row.append(best)
        if min(row) > limit:
            return limit + 1
    return row[-1]


def _same_script(a: str, b: str) -> bool:
    return a.isascii() == b.isascii()


def _shared_start(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        n += 1
    return n


@lru_cache(maxsize=100_000)
def likeness(asked: str, term: str) -> tuple[float, bool]:
    """How far ``term`` answers the word ``asked``, and whether that is only a spelling guess."""
    if asked == term:
        return 1.0, False
    if asked[0] == "#" or term[0] == "#" or asked.isdigit() or term.isdigit():
        return 0.0, False
    longest = max(len(asked), len(term))
    if _same_script(asked, term):
        if asked.isascii() and stem(asked) == stem(term):
            return 0.95, False
        start = _shared_start(asked, term)
        need = 5 if asked.isascii() else 4
        if start >= need and start >= 0.6 * longest:
            return 0.8, False
        shortest = min(len(asked), len(term))
        allowed = 0 if shortest < 5 else 1 if longest < 8 else 2
        if allowed and distance(asked, term, allowed) <= allowed:
            return 0.75, True
        return 0.0, False
    # Two scripts: compare the sounds.
    a, b = folded(asked), folded(term)
    if len(a) < 3 or len(b) < 3:
        return 0.0, False
    if a == b:
        return 0.95, False
    longest = max(len(a), len(b))
    start = _shared_start(a, b)
    if start >= 4 and start >= 0.6 * longest:
        return 0.8, False
    if sound(asked) == sound(term) and len(sound(term)) >= 3:
        return 0.8, False
    if longest >= 5 and distance(a, b, 1) <= 1:
        return 0.75, False
    return 0.0, False


def possible_starts(asked: Sequence[str]) -> set[str]:
    """First letters of the sound keys that could match, so the index reads few rows."""
    return {sound(t)[:1] for t in asked}
