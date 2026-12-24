"""Finding the one guide that fits a question, or deciding that none does (ARCHITECTURE §8)."""

from __future__ import annotations

import json
import math
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

from app.adapters import embedding
from app.core.db import TenantSession
from app.models import GuideVersion, SearchTerm, SearchText, Translation
from app.repositories import delivery as repo
from app.repositories import knowledge as guides_repo
from app.services.knowledge import matching, texts
from app.services.knowledge.texts import Text

K1, B = 1.2, 0.6
TITLE, KEYS, BODY = 3.0, 2.0, 1.0
#: An exact code in the question says more than a word does.
CODE = 3.0


@dataclass(frozen=True)
class Calibration:
    """Chosen with the gold set, never at run time. See benchmarks/README.md."""

    #: The smallest share of the question's meaning that a guide must cover.
    coverage: float
    #: The best guide must beat the next one by this share of its score.
    margin: float


@lru_cache
def calibration() -> Calibration:
    raw = json.loads(Path(__file__).with_name("calibration.json").read_text())
    if raw.get("index_version") != matching.INDEX_VERSION:
        raise RuntimeError("calibration.json belongs to another index version")
    values = Calibration(float(raw["coverage"]), float(raw["margin"]))
    if not (0 < values.coverage < 1 and 0 < values.margin < 1):
        raise RuntimeError("calibration.json holds an impossible threshold")
    return values


# ---------------------------------------------------------------------------- the index


def _store(db: TenantSession, version: GuideVersion, text: Text) -> None:
    text_id = text.translation.id if text.translation else version.id
    keys = [
        *version.task_ids, *version.situation_codes, *version.equipment_models, *version.asset_ids,
        *version.zone_ids, *version.workflow_states, *version.screen_ids,
    ]  # fmt: skip
    found = matching.postings(
        [(TITLE, text.title), (KEYS, "\n".join(keys)), *((BODY, x.text) for x in text.lines)]
    )
    vector = embedding.embed([_for_embedding(text)], timeout=10)
    repo.clear_search_text(db, text_id)
    db.add(
        SearchText(
            tenant_id=db.tenant_id,
            text_id=text_id,
            version_id=version.id,
            translation_id=text.translation.id if text.translation else None,
            language=text.language,
            index_version=matching.INDEX_VERSION,
            length=sum(p.weight for p in found),
            embedding_model=embedding.model() if vector else None,
            embedding=vector[0] if vector else None,
        )
    )
    db.flush()
    db.add_all(
        SearchTerm(
            tenant_id=db.tenant_id, text_id=text_id, term=p.term, sound=p.sound, weight=p.weight
        )
        for p in found
    )
    db.flush()


def _for_embedding(text: Text) -> str:
    return "\n".join([text.title, *(x.text for x in text.lines)])


def index_version(db: TenantSession, version: GuideVersion) -> None:
    """At publication: the version and every translation of it that is already approved."""
    blocks = guides_repo.blocks(db, version.id)
    _store(db, version, texts.source_text(version, blocks))
    for row in guides_repo.translations(db, [version.id], "approved"):
        _store(db, version, texts.translated_text(db, row, blocks))


def index_translation(db: TenantSession, version: GuideVersion, row: Translation) -> None:
    _store(db, version, texts.translated_text(db, row, guides_repo.blocks(db, version.id)))


def forget(db: TenantSession, text_id: uuid.UUID) -> None:
    repo.clear_search_text(db, text_id)


def index_missing(db: TenantSession) -> int:
    """After an upgrade: texts approved before the index existed, or made by an older version."""
    versions, translated = repo.not_indexed(db, matching.INDEX_VERSION)
    for v in versions:
        _store(db, v, texts.source_text(v, guides_repo.blocks(db, v.id)))
    for v, t in translated:
        index_translation(db, v, t)
    return len(versions) + len(translated)


# ---------------------------------------------------------------------------- one question


@dataclass
class Hit:
    version: GuideVersion
    #: Share of the question that the guide covers, 0 to 1.
    coverage: float
    #: BM25, scaled so that it can be compared between questions.
    score: float


@dataclass
class Found:
    """``hits`` passed the threshold, best first."""

    hits: list[Hit] = field(default_factory=list)
    unknown_code: bool = False
    #: The guide that embeddings found nearest, when they were asked.
    nearest: uuid.UUID | None = None

    @property
    def close(self) -> list[Hit]:
        """The best guide and those that the words cannot tell apart from it."""
        least = (1 - calibration().margin) * self.hits[0].score if self.hits else 0
        return [h for h in self.hits if h.score > least]

    @property
    def winner(self) -> Hit | None:
        close = self.close
        if len(close) == 1:
            return close[0]
        return next((h for h in close if h.version.id == self.nearest), None)


def find(
    db: TenantSession, versions: Sequence[GuideVersion], question: str, language: str
) -> Found:
    """``versions`` are those this person may read. Nothing else is looked at or counted."""
    by_id = {v.id: v for v in versions}
    rows = [
        r
        for r in repo.search_texts(db, by_id, matching.INDEX_VERSION)
        if r.language in (language, by_id[r.version_id].language)
    ]
    return _rank(db, by_id, rows, question)


def _asked(question: str) -> tuple[list[str], set[str], dict[str, tuple[str, str]]]:
    """Distinct words, codes, and neighbours that may be a code written apart ("cv 1000")."""
    every = matching.terms(question)
    named = {t for t in every if t.startswith("#")}
    parts = {matching.normal(w) for c in matching.code_words(question) for w in matching.words(c)}
    plain = list(dict.fromkeys(t for t in every if not t.startswith("#") and t not in parts))
    raw = [matching.normal(w) for w in matching.words(question)]
    apart = {
        "#" + (a + b).upper(): (a, b)
        for a, b in pairwise(raw)
        if a.isascii() and a.isalpha() and len(a) <= 8 and b[:1].isdigit()
    }
    return plain, named, apart


def _rank(
    db: TenantSession,
    by_id: dict[uuid.UUID, GuideVersion],
    rows: Sequence[repo.TextRow],
    question: str,
) -> Found:
    asked, named, apart = _asked(question)
    text_of = {r.text_id: r for r in rows}
    if not text_of or not (asked or named):
        return Found(unknown_code=bool(named))
    found = repo.search_terms(db, list(text_of), matching.possible_starts(asked), [*named, *apart])
    vocabulary = {term for _, term, _ in found}
    for code, pair in apart.items():
        if code in vocabulary:  # "cv 1000" is a code here, so it must match like one
            named.add(code)
            asked = [t for t in asked if t not in pair]
    like = {word: _matches(word, vocabulary) for word in asked}
    like |= {code: {code: 1.0} for code in named}

    # For each guide and asked word: the best evidence in any of the texts searched.
    average = sum(r.length for r in text_of.values()) / len(text_of)
    frequency: dict[uuid.UUID, dict[str, float]] = defaultdict(dict)
    for text_id, term, weight in found:
        frequency[text_id][term] = weight
    evidence: dict[uuid.UUID, dict[str, tuple[float, float]]] = defaultdict(dict)
    for text_id, have in frequency.items():
        r = text_of[text_id]
        norm = K1 * (1 - B + B * r.length / average)
        mine = evidence[r.version_id]
        for word, terms in like.items():
            for term, near in terms.items():
                if term in have:
                    tf = have[term] * near
                    value = (near, tf * (K1 + 1) / (tf + norm))
                    if word not in mine or value[1] > mine[word][1]:
                        mine[word] = value

    total = len({r.version_id for r in text_of.values()})
    rarity = {}
    for word in like:
        n = sum(word in e for e in evidence.values())
        rarity[word] = math.log(1 + (total - n + 0.5) / (n + 0.5)) * (CODE if word in named else 1)
    whole = sum(rarity.values())
    out = Found(unknown_code=any(not any(c in e for e in evidence.values()) for c in named))
    if out.unknown_code:
        return out
    for version_id, e in evidence.items():
        if not named <= e.keys():
            continue
        coverage = sum(rarity[w] * near for w, (near, _) in e.items()) / whole
        score = sum(rarity[w] * tf for w, (_, tf) in e.items()) / whole
        if coverage >= calibration().coverage:
            out.hits.append(Hit(by_id[version_id], coverage, score))
    out.hits.sort(key=lambda h: (-h.score, h.version.id))
    if len(out.close) > 1:
        out.nearest = _nearest(db, out, text_of, question)
    return out


def _matches(word: str, vocabulary: set[str]) -> dict[str, float]:
    sure: dict[str, float] = {}
    guesses: dict[str, float] = {}
    for term in vocabulary:
        near, guess = matching.likeness(word, term)
        if near:
            (guesses if guess else sure)[term] = near
    # A word the guides use is not a misspelling of another one.
    return sure or guesses


def _nearest(
    db: TenantSession, found: Found, text_of: dict[uuid.UUID, repo.TextRow], question: str
) -> uuid.UUID | None:
    """Only chooses between guides that the words found equally good. Off unless configured."""
    name = embedding.model()
    asked = embedding.embed([question], timeout=0.3) if name else None
    if not name or not asked:
        return None
    wanted = {h.version.id for h in found.hits}
    ids = [i for i, r in text_of.items() if r.version_id in wanted]
    near: dict[uuid.UUID, float] = {}
    for text_id, vector in repo.embeddings(db, ids, name).items():
        version_id = text_of[text_id].version_id
        near[version_id] = max(near.get(version_id, -1.0), _cosine(asked[0], vector))
    if len(near) < len(wanted):
        return None  # some guides have no embedding yet, so the comparison would be unfair
    return max(near, key=lambda v: (near[v], v))


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return -1.0
    size = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / size if size else -1.0
