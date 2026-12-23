"""Measures drafting, search and speed, and compares them with the gates in docs/PRD.md §9."""

from __future__ import annotations

import os

os.environ["PYTEST_XDIST_WORKER"] = "bench"  # a database of its own

import argparse
import json
import logging
import statistics
import sys
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from fastapi.testclient import TestClient

from app.adapters import llm
from app.core.db import session_scope
from app.core.security import utcnow
from app.main import create_app
from app.models import Organisation
from app.models.knowledge import HAZARD_TYPES
from app.repositories import knowledge
from app.schemas.contracts import Outcome, Reason
from app.services.knowledge import rules, search
from app.services.knowledge.delivery import Reader
from app.services.knowledge.rules import PageText
from benchmarks.library import DATA, LANGUAGES, Library, filler, read
from tests.conftest import DB, SUPER, Client, alembic, make_user, prepare_database

HERE = Path(__file__).parent
KINDS = ("native", "code", "mixed", "romanised", "misspelt")
HIDDEN = ("restricted", "stopped", "withdrawn", "tenant")
MINIMUM = {"questions": 200, "per_language": 20}
LETTERS = {
    "C": "condition", "S": "step", "W": "warning", "P": "prohibition", "X": "exception",
    "E": "escalation", "N": "note",
}  # fmt: skip


class GateError(Exception):
    pass


# ---------------------------------------------------------------------------- gates


def thresholds(path: Path = HERE / "thresholds.json") -> dict[str, tuple[str, float]]:
    """Every metric must have exactly one number. Anything else is an error, not a pass."""
    raw = json.loads(path.read_text())
    if set(raw) != set(METRICS):
        raise GateError(f"thresholds do not match the metrics: {set(raw) ^ set(METRICS)}")
    out = {}
    for name, rule in raw.items():
        if not isinstance(rule, dict) or len(rule) != 1 or next(iter(rule)) not in ("min", "max"):
            raise GateError(f"{name} needs one min or max")
        ((side, value),) = rule.items()
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise GateError(f"{name} has no threshold")
        out[name] = (side, float(value))
    return out


def missed(
    values: dict[str, float | None], gates: dict[str, tuple[str, float]], label: str
) -> list[str]:
    out = []
    for name, value in values.items():
        side, limit = gates[name]
        if value is None:
            out.append(f"{label}: {name} was not measured")
        elif value < limit if side == "min" else value > limit:
            out.append(f"{label}: {name} is {value:.3f}, and the gate is {side} {limit:g}")
    return out


METRICS = (
    "extraction.step_recall", "extraction.hazard_recall", "extraction.invented_blocks",
    "retrieval.precision", "retrieval.recall_at_1", "retrieval.hazard_recall",
    "retrieval.false_abstention", "retrieval.correct_abstention", "retrieval.leaks",
    "runtime.without_model", "runtime.p95_ms",
)  # fmt: skip


def share(part: float, whole: float) -> float | None:
    return part / whole if whole else None


# ---------------------------------------------------------------------------- B1


def extraction() -> dict[str, float | None]:
    gold = json.loads((DATA / "extraction.json").read_text())["documents"]
    found = {"step": 0, "hazard": 0}
    wanted = {"step": 0, "hazard": 0}
    invented = 0
    for name, sections in gold.items():
        data = (HERE.parent / name).read_text("utf-8")
        split, _ = rules.split([PageText(1, data)], name)
        titles = {s.title: s for s in split}
        flat = " ".join(data.split())
        invented += sum(" ".join(b.excerpt.split()) not in flat for s in split for b in s.blocks)
        for title, letters in sections.items():
            have = [b.type for b in titles[title].blocks] if title in titles else []
            for group, kinds in (("step", {"step"}), ("hazard", HAZARD_TYPES)):
                for kind in kinds:
                    want = sum(LETTERS[x] == kind for x in letters)
                    wanted[group] += want
                    found[group] += min(want, have.count(kind))
            invented += max(0, len(have) - len(letters))
    return {
        "extraction.step_recall": share(found["step"], wanted["step"]),
        "extraction.hazard_recall": share(found["hazard"], wanted["hazard"]),
        "extraction.invented_blocks": invented,
    }


# ---------------------------------------------------------------------------- B2 and B4


@dataclass(frozen=True)
class Question:
    language: str
    kind: str
    guide: str | None
    text: str
    held_out: bool


@dataclass
class Asked:
    question: Question
    reply: dict[str, Any]
    ms: float
    right: bool = False
    leak: bool = False
    hazards: tuple[int, int] = (0, 0)

    @property
    def answered(self) -> bool:
        return bool(self.reply["outcome"] == Outcome.ANSWER)


def questions() -> list[Question]:
    seen: dict[tuple[str, str], int] = defaultdict(int)
    out = []
    for line in (DATA / "gold.tsv").read_text("utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        language, kind, guide, text = line.split("\t")
        seen[language, kind] += 1
        held = seen[language, kind] % 2 == 0
        out.append(Question(language, kind, None if guide == "-" else guide, text, held))
    return out


def enough(rows: list[Question]) -> None:
    by_language = {x: sum(q.language == x for q in rows) for x in LANGUAGES}
    if len(rows) < MINIMUM["questions"] or min(by_language.values()) < MINIMUM["per_language"]:
        raise GateError(f"the gold set is too small: {by_language}")


def askers(app: Any, org: str) -> Iterable[Client]:
    """A new worker for each 50 questions, below the limit for one person."""
    while True:
        who = Client(TestClient(app, base_url="https://app.test"))
        if who.sign_in(make_user(org, work_role="operator")).status_code != 200:
            raise GateError("a benchmark worker could not sign in")
        for _ in range(50):
            yield who


def ask(app: Any, org: str, rows: list[Question]) -> list[Asked]:
    out = []
    for q, who in zip(rows, askers(app, org), strict=False):
        body = {
            "contract_version": "1.0",
            "host_app_id": "swift-app",
            "host_version": "bench",
            "request_id": str(uuid.uuid4()),
            "tenant_id": org,
            "language": q.language,
            "query": q.text,
        }
        start = time.perf_counter()
        r = who("POST", "/api/knowledge/resolve", json=body)
        ms = (time.perf_counter() - start) * 1000
        if r.status_code != 200:
            raise GateError(f"resolve failed with {r.status_code}: {r.text[:200]}")
        out.append(Asked(q, r.json(), ms))
    return out


def judge(asked: list[Asked], data: dict[str, Any], ids: dict[str, str]) -> None:
    guides = {g["key"]: g for g in data["guides"]}
    hidden = [
        text
        for g in [*data["guides"], *data["other_tenant"]]
        if g.get("audience") or g.get("state") or g in data["other_tenant"]
        for texts in g["texts"].values()
        for text in texts
    ]
    for a in asked:
        said = json.dumps(a.reply, ensure_ascii=False)
        q = a.question
        a.leak = any(json.dumps(t, ensure_ascii=False)[1:-1] in said for t in hidden)
        # A question in words must not even reveal that a restricted guide exists.
        a.leak = a.leak or a.reply["reason"] == Reason.RESTRICTED_ROLE
        if not a.answered:
            continue
        key = next((k for k, i in ids.items() if i == a.reply["object_id"]), None)
        shown = [b["text"] for b in a.reply["content"]]
        expected = guides[key]["texts"].get(q.language) if key else None
        if expected is None or [a.reply["title"], *shown] != expected:
            a.leak = True  # another version, another language or changed words
            continue
        a.right = key == q.guide
        if a.right:
            wanted = [
                t for t, k in zip(expected[1:], guides[key]["types"], strict=True)
                if k in HAZARD_TYPES
            ]  # fmt: skip
            a.hazards = (sum(t in shown for t in wanted), len(wanted))


def retrieval(asked: list[Asked]) -> dict[str, float | None]:
    can = [a for a in asked if a.question.guide]
    cannot = [a for a in asked if not a.question.guide]
    right = sum(a.right for a in asked)
    return {
        "retrieval.precision": share(right, sum(a.answered for a in asked)),
        "retrieval.recall_at_1": share(right, len(can)),
        "retrieval.hazard_recall": share(
            sum(a.hazards[0] for a in asked), sum(a.hazards[1] for a in asked)
        ),
        "retrieval.false_abstention": share(sum(not a.answered for a in can), len(can)),
        "retrieval.correct_abstention": share(sum(not a.answered for a in cannot), len(cannot)),
        "retrieval.leaks": sum(a.leak for a in asked),
    }


def p95(asked: list[Asked]) -> float:
    return statistics.quantiles([a.ms for a in asked], n=20)[-1]


# ---------------------------------------------------------------------------- the run


def prepare() -> tuple[str, str, dict[str, str], dict[str, Any]]:
    """The library, the same library inside a large one, the guide ids, and the file."""
    prepare_database(DB)
    alembic(DB, "upgrade", "head")
    with session_scope("swift") as db:
        db.add(Organisation(id="swift", kind="swift", name="Swift", region="ap-south-1"))
    data = read()
    small, other, large = Library(), Library(), Library()
    with ThreadPoolExecutor() as pool:  # each organisation has a connection of its own
        loading = pool.submit(small.load, data["guides"])
        pool.submit(other.load, data["other_tenant"]).result()
        pool.submit(large.load, [*data["guides"], *filler(300)]).result()
        ids = loading.result()
    with psycopg.connect(f"{SUPER}/{DB}", autocommit=True) as c:
        c.execute("ANALYZE")
    return small.org, large.org, ids, data


def no_model() -> Callable[[], int]:
    """Counts calls to the language model, which must stay at none."""
    calls = 0

    def refuse(*_: object, **__: object) -> str:
        nonlocal calls
        calls += 1
        raise llm.ModelError("not at runtime")

    llm.ask = refuse
    return lambda: calls


def table(title: str, groups: dict[str, list[Asked]]) -> list[str]:
    out = [
        f"\n## {title}\n",
        "| | Questions | Answerable | Right | Wrong answer | No answer though one exists |"
        " Correctly refused |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, rows in groups.items():
        can = [a for a in rows if a.question.guide]
        cannot = [a for a in rows if not a.question.guide]
        out.append(
            f"| {name} | {len(rows)} | {len(can)} | {sum(a.right for a in can)} |"
            f" {sum(a.answered and not a.right for a in rows)} |"
            f" {sum(not a.answered for a in can)} |"
            f" {sum(not a.answered for a in cannot)} of {len(cannot)} |"
        )
    return out


def report(
    everything: dict[str, float | None],
    held: dict[str, float | None],
    gates: dict[str, tuple[str, float]],
    asked: list[Asked],
) -> str:
    c = search.calibration()
    out = [
        "# Benchmark report\n",
        "Synthetic guides and questions, written by the authors of the search. Not confirmed by a "
        "subject expert or a native reader. Do not quote these numbers to a client.\n",
        f"Search thresholds: coverage {c.coverage:g}, margin {c.margin:g}.\n",
        "| Metric | Gate | All | Held-out half |",
        "|---|---|---|---|",
    ]
    for name, value in everything.items():
        side, limit = gates[name]
        other = held.get(name)
        out.append(
            f"| {name} | {side} {limit:g} | {'not measured' if value is None else f'{value:.3f}'} |"
            f" {'' if other is None else f'{other:.3f}'} |"
        )
    out += table(
        "By language", {x: [a for a in asked if a.question.language == x] for x in LANGUAGES}
    )
    kinds = (*KINDS, "none", *HIDDEN)
    out += table("By kind", {k: [a for a in asked if a.question.kind == k] for k in kinds})
    wrong = [a for a in asked if a.leak or a.right != bool(a.question.guide)]
    wrong = [a for a in wrong if a.leak or a.question.guide or a.answered]
    if wrong:
        out += ["\n## Questions that went wrong\n", "| Language | Kind | Question | Reply |"]
        out.append("|---|---|---|---|")
    for a in wrong:
        said = a.reply["title"] or f"{a.reply['reason']} ({a.reply['reason_detail']})"
        out.append(f"| {a.question.language} | {a.question.kind} | {a.question.text} | {said} |")
    return "\n".join(out) + "\n"


def sweep(org: str, rows: list[Question], data: dict[str, Any], ids: dict[str, str]) -> None:
    """Only the calibration half, so that the other half stays a fair test.

    Every question is searched once with almost no threshold. The choices are then compared on
    the stored scores."""
    half = [q for q in rows if not q.held_out]
    keys = {i: k for k, i in ids.items()}
    texts = {g["key"]: g["texts"] for g in data["guides"]}
    search.calibration = lambda: search.Calibration(0.01, 0.01)  # type: ignore[assignment]
    found = []
    me = Reader("bench", work_roles=frozenset({"operator"}))
    with session_scope(org) as db:
        live = [v for v in knowledge.effective(db, utcnow()) if me.may_read(v)]
        for q in half:
            hits = search.find(db, live, q.text, q.language).hits
            found.append((q, [(keys[str(h.version.guide_id)], h.coverage, h.score) for h in hits]))
    print("coverage margin | right wrong of-answerable | refused of-unanswerable")
    for coverage in (0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65):
        for margin in (0.05, 0.1, 0.15, 0.2):
            right = wrong = refused = 0
            for q, hits in found:
                kept = [h for h in hits if h[1] >= coverage]
                clear = len(kept) == 1 or (kept and kept[1][2] <= (1 - margin) * kept[0][2])
                key = kept[0][0] if clear and q.language in texts[kept[0][0]] else None
                right += key is not None and key == q.guide
                wrong += key is not None and key != q.guide
                refused += key is None and q.guide is None
            can = sum(q.guide is not None for q in half)
            print(f"{coverage} {margin} | {right} {wrong} {can} | {refused} {len(half) - can}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m benchmarks.run")
    p.add_argument("--gate", action="store_true", help="fail when a gate is missed")
    p.add_argument("--sweep", action="store_true", help="try thresholds on the calibration half")
    args = p.parse_args(argv)
    gates, rows = thresholds(), questions()
    enough(rows)
    app, (small, large, ids, data) = create_app(), prepare()
    logging.disable(logging.INFO)
    if args.sweep:
        sweep(small, rows, data, ids)
        return 0
    calls = no_model()
    asked = ask(app, small, rows)
    judge(asked, data, ids)
    ask(app, large, rows[:20])  # warm up
    speed = ask(app, large, rows)
    values = {
        **extraction(),
        **retrieval(asked),
        "runtime.without_model": 1.0 if calls() == 0 else 0.0,
        "runtime.p95_ms": p95(speed),
    }
    held = retrieval([a for a in asked if a.question.held_out])
    text = report(values, held, gates, asked)
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results/report.md").write_text(text, "utf-8")
    print(text)
    failed = missed(values, gates, "all questions") + missed(held, gates, "held-out half")
    for line in failed:
        print(f"GATE MISSED: {line}", file=sys.stderr)
    return 1 if failed and args.gate else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GateError as exc:
        print(f"GATE ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
