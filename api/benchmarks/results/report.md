# Benchmark report (synthetic corpus)

## B1 extraction (heuristic-v1)
- Completed: True
- extractor: heuristic-v1
- seconds: 0.001
- step_recall: 1.0
- hazard_recall: 1.0
- extra_or_invented_blocks: 0
- sme_correction_vs_authoring_time: Not measured here: requires timed SME sessions (review minutes are logged per object in the audit trail)
- **Result step_recall: Threshold not set**
- **Result hazard_recall: Threshold not set**
- **Result invented_blocks: Met**

## B2 retrieval
- Completed: True
- recall_at_1: 1.0
- correct_abstention: 1.0
- citation_correct: True
- wrong_version_leakage: 0
- by_class: {'code_mixed': '1/1', 'exact_code': '3/3', 'native': '3/3', 'native_script': '2/2', 'no_answer': '2/2', 'transliterated': '1/1', 'wrong_context': '2/2'}
- **Result recall_at_1: Threshold not set**
- **Result correct_abstention: Threshold not set**
- **Result wrong_version_leakage: Met**

## B3 serving
- Completed: False
- note: Run `python -m benchmarks.b3_serving` on the GPU host (Ollama and vLLM serving the same model).

## B4 runtime path
- Completed: True
- requests: 300
- non_generative_share: 1.0
- note: The delivery service has no generative path; context-key lookups use no model.
- p50_ms: 2.69
- p95_ms: 3.7
- environment: in-process, SQLite, single thread (indicative only)
- **Result non_generative_share: Met**
- **Result p95_ms: Threshold not set**
