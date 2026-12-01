"""Benchmarks B1, B2 and B4 (V0.2.2 D04 plan) on the synthetic demonstrator corpus.

Usage:  python -m benchmarks.run_benchmarks [--extractor heuristic|ollama] [--out DIR]

Each benchmark records *completion* (protocol run, raw results written) separately from
its *result* (Met / Not met / Threshold not set) against ``thresholds.json``, which must
be fixed before the run (D-17). B3 (Ollama vs vLLM serving) needs a GPU host; see
README.md in this folder.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import tempfile
import time
import uuid
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
_TMP = Path(tempfile.mkdtemp(prefix="sck-bench-"))
os.environ.setdefault("SCK_DATABASE_URL", f"sqlite:///{_TMP}/bench.db")
os.environ.setdefault("SCK_STORAGE_DIR", str(_TMP / "storage"))
os.environ.setdefault("SCK_SEED_DEMO_DATA", "false")
os.environ.setdefault("SCK_BCRYPT_ROUNDS", "4")

from sqlalchemy import select  # noqa: E402

from app.core.config import (
    CONTRACT_VERSION,  # noqa: E402
    get_settings,  # noqa: E402
)
from app.core.db import Base, SessionLocal, engine  # noqa: E402
from app.core.security import Principal  # noqa: E402
from app.models import KnowledgeObject, ObjectVersion, User, VersionState  # noqa: E402
from app.schemas.contracts import C1ContextRequest, Outcome  # noqa: E402
from app.seed import FIXTURES, TENANT, conveyor_docx, seed  # noqa: E402
from app.services import delivery, governance, ingestion  # noqa: E402
from app.services.extraction import (  # noqa: E402
    ExtractionError,
    OllamaExtractor,
    get_extractor,
)

HAZARD = {"warning", "prohibition", "escalation"}


def verdict(value: float, threshold: float | None, higher_is_better: bool = True) -> str:
    if threshold is None:
        return "Threshold not set"
    ok = value >= threshold if higher_is_better else value <= threshold
    return "Met" if ok else "Not met"


def b1(extractor_name: str, gold: dict, thresholds: dict, model: str | None = None) -> dict:
    settings = get_settings()
    extractor = (
        OllamaExtractor(settings.ollama_url, model, settings.ollama_timeout_seconds)
        if model
        else get_extractor(extractor_name)
    )
    sources = {
        "sop-dl-014": ingestion.parse(
            "sop.md", (FIXTURES / "sop-dl-014-parcel-pickup.md").read_bytes()
        ),
        "sop-mt-007": ingestion.parse("sop.docx", conveyor_docx()),
    }
    per_object, gold_steps, found_steps, gold_hazard, found_hazard, extra = [], 0, 0, 0, 0, 0
    started = time.perf_counter()
    for doc_key, parsed in sources.items():
        try:
            output = extractor.extract(parsed)
        except ExtractionError as exc:
            server_down = str(exc).startswith("Model server error")
            return {
                "benchmark": f"B1 extraction ({extractor.name})",
                "completed": not server_down,
                "error": str(exc),
                "results": {"schema_valid_output": "Not run" if server_down else "Not met"},
            }
        extracted = {
            f"{doc_key}.{governance.slugify(o.section_heading)}": o for o in output.objects
        }
        for key, expected in gold.items():
            if not key.startswith(doc_key):
                continue
            got = [b.type for b in extracted[key].blocks] if key in extracted else []
            invented = (
                [b.text for b in extracted[key].blocks if b.source_quote not in parsed.text]
                if key in extracted
                else []
            )
            e, g = Counter(expected), Counter(got)
            gold_steps += e["step"]
            found_steps += min(e["step"], g["step"])
            gold_hazard += sum(e[t] for t in HAZARD)
            found_hazard += sum(min(e[t], g[t]) for t in HAZARD)
            extra += sum((g - e).values()) + len(invented)
            per_object.append(
                {"object": key, "expected": expected, "extracted": got, "invented_blocks": invented}
            )
    step_recall = found_steps / gold_steps if gold_steps else 1.0
    hazard_recall = found_hazard / gold_hazard if gold_hazard else 1.0
    return {
        "benchmark": f"B1 extraction ({extractor.name})",
        "extractor": extractor.name,
        "completed": True,
        "seconds": round(time.perf_counter() - started, 3),
        "step_recall": round(step_recall, 4),
        "hazard_recall": round(hazard_recall, 4),
        "extra_or_invented_blocks": extra,
        "sme_correction_vs_authoring_time": "Not measured here: requires timed SME sessions "
        "(review minutes are logged per object in the audit trail)",
        "results": {
            "step_recall": verdict(step_recall, thresholds.get("b1_step_recall_min")),
            "hazard_recall": verdict(hazard_recall, thresholds.get("b1_hazard_recall_min")),
            "invented_blocks": verdict(extra, thresholds.get("b1_invented_blocks_max"), False),
        },
        "per_object": per_object,
    }


def _principal(db, username: str) -> Principal:
    user = db.scalar(select(User).where(User.username == username))
    return Principal(
        user_id=user.id,
        tenant_id=user.tenant_id,
        display_name=user.display_name,
        roles=tuple(user.roles),
        work_role=user.work_role,
    )


def _request(**ctx) -> C1ContextRequest:
    return C1ContextRequest(
        contract_version=CONTRACT_VERSION,
        tenant_id=TENANT,
        request_id=uuid.uuid4().hex,
        host_app_id="benchmark",
        host_version="1",
        **ctx,
    )


def b2(db, gold: list[dict], thresholds: dict) -> dict:
    current = {
        o.object_key: v
        for o, v in db.execute(
            select(KnowledgeObject, ObjectVersion)
            .join(ObjectVersion)
            .where(ObjectVersion.state == VersionState.PUBLISHED)
        ).all()
    }
    rows, hits, positives, abstain_ok, negatives, leaks = [], 0, 0, 0, 0, 0
    for case in gold:
        ctx = {
            k: case[k] for k in ("language", "query", "asset_id", "equipment_model") if k in case
        }
        response = delivery.resolve(db, _principal(db, case["user"]), _request(**ctx))
        got = next((k for k, v in current.items() if v.object_id == response.object_id), None)
        if (
            response.outcome is Outcome.ANSWER
            and got
            and response.object_version != current[got].version
        ):
            leaks += 1
        if case["expect"] is None:
            negatives += 1
            correct = response.outcome is not Outcome.ANSWER
            abstain_ok += correct
        else:
            positives += 1
            correct = response.outcome is Outcome.ANSWER and got == case["expect"]
            hits += correct
        rows.append(
            {
                "id": case["id"],
                "class": case["class"],
                "outcome": response.outcome.value,
                "reason": response.reason,
                "object": got,
                "expected": case["expect"],
                "correct": bool(correct),
                "citation_ok": response.source_citation is not None
                if response.outcome is Outcome.ANSWER
                else None,
            }
        )
    recall = hits / positives if positives else 1.0
    abstention = abstain_ok / negatives if negatives else 1.0
    return {
        "benchmark": "B2 retrieval",
        "completed": True,
        "recall_at_1": round(recall, 4),
        "correct_abstention": round(abstention, 4),
        "citation_correct": all(r["citation_ok"] for r in rows if r["citation_ok"] is not None),
        "wrong_version_leakage": leaks,
        "results": {
            "recall_at_1": verdict(recall, thresholds.get("b2_recall_at_1_min")),
            "correct_abstention": verdict(abstention, thresholds.get("b2_correct_abstention_min")),
            "wrong_version_leakage": "Met" if leaks == 0 else "DEFECT (blocks M1)",
        },
        "by_class": {
            c: f"{sum(r['correct'] for r in rows if r['class'] == c)}/"
            f"{sum(1 for r in rows if r['class'] == c)}"
            for c in sorted({r["class"] for r in rows})
        },
        "cases": rows,
    }


def b4(db, thresholds: dict, n: int = 300) -> dict:
    rider = _principal(db, "arjun.rider")
    timings = []
    for i in range(n):
        req = _request(
            language="en", task_id="T-PICKUP", situation_code="DAMAGED_PACKAGE" if i % 2 else None
        )
        started = time.perf_counter()
        delivery.resolve(db, rider, req)
        timings.append((time.perf_counter() - started) * 1000)
    db.rollback()
    timings.sort()
    p95 = timings[int(0.95 * (len(timings) - 1))]
    return {
        "benchmark": "B4 runtime path",
        "completed": True,
        "requests": n,
        "non_generative_share": 1.0,
        "note": "The delivery service has no generative path; context-key lookups use no model.",
        "p50_ms": round(statistics.median(timings), 2),
        "p95_ms": round(p95, 2),
        "environment": "in-process, SQLite, single thread (indicative only)",
        "results": {
            "non_generative_share": verdict(1.0, thresholds.get("b4_non_generative_share_min")),
            "p95_ms": verdict(p95, thresholds.get("b4_p95_ms_max"), False),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--extractor", default="heuristic", choices=["heuristic", "ollama"])
    parser.add_argument(
        "--models",
        default="",
        help="comma-separated Ollama models to compare in B1, e.g. qwen3.5,gemma4,<indic-model>",
    )
    parser.add_argument("--out", default=str(HERE / "results"))
    args = parser.parse_args()
    gold = json.loads((HERE / "gold.json").read_text(encoding="utf-8"))
    thresholds = json.loads((HERE / "thresholds.json").read_text(encoding="utf-8"))

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    report = {"b1": b1(args.extractor, gold["b1_extraction"], thresholds)}
    candidates = [m.strip() for m in args.models.split(",") if m.strip()]
    report["b1_candidates"] = [
        b1("ollama", gold["b1_extraction"], thresholds, model=m) for m in candidates
    ]
    with SessionLocal() as db:
        seed(db, with_activity=False)
        db.commit()
        report["b2"] = b2(db, gold["b2_retrieval"], thresholds)
        db.rollback()
        report["b4"] = b4(db, thresholds)
    report["b3"] = {
        "benchmark": "B3 serving",
        "completed": False,
        "note": "Run `python -m benchmarks.b3_serving` on the GPU host "
        "(Ollama and vLLM serving the same model).",
    }

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    lines = ["# Benchmark report (synthetic corpus)", ""]
    sections = [report["b1"], *report["b1_candidates"], report["b2"], report["b3"], report["b4"]]
    for r in sections:
        lines.append(f"## {r['benchmark']}")
        lines.append(f"- Completed: {r['completed']}")
        for name, value in r.items():
            if name in {"benchmark", "completed", "results", "per_object", "cases"}:
                continue
            lines.append(f"- {name}: {value}")
        for name, value in r.get("results", {}).items():
            lines.append(f"- **Result {name}: {value}**")
        lines.append("")
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
