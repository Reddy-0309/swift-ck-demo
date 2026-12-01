# Benchmarks B1–B4

`python -m benchmarks.run_benchmarks [--extractor heuristic|ollama]` runs the V0.2.2 D04
plan on the synthetic corpus and writes `results/results.json` and `results/report.md`.

| Benchmark | What is measured | Runs here |
|---|---|---|
| B1 Extraction | Step recall, warning/prohibition/escalation recall and invented blocks against the SME gold structure in `gold.json`. SME correction time vs authoring time needs timed SME sessions. | Yes (heuristic); `--extractor ollama` with a local model server |
| B2 Retrieval | Recall@1, correct abstention, citation presence and wrong-version leakage over native-script, transliterated, code-mixed, exact-code, wrong-context and no-answer queries. | Yes |
| B3 Serving | Ollama vs vLLM with the same model and GPU: p95 latency, throughput, memory. | No — needs a GPU host |
| B4 Runtime path | Share of requests answered without generative inference; p95 latency of C1 → C2. | Yes (in-process, indicative) |

Rules from the D07 brief:

* **Completion** (protocol run, raw results committed) and **result** (Met / Not met) are
  recorded separately.
* Thresholds live in `thresholds.json`. The Swift technical owner fixes them **before** a run
  (decision D-17) and never changes them after seeing results. `null` = not yet set.
* Wrong-version leakage is never a threshold: any leak is a delivery defect.
* `gold.json` is a synthetic stand-in. Swift supplies the real SME gold structure and B2
  query set (decision D-13).
