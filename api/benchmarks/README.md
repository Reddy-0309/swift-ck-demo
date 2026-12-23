# Benchmarks

```bash
uv run python -m benchmarks.run          # measure and write results/report.md
uv run python -m benchmarks.run --gate   # the same, and fail when a gate of docs/PRD.md §9 is missed
```

They need the services of `docker-compose.test.yml` and use a database of their own (`swift_test_bench`).
Questions go through the real HTTP API as a signed-in worker.

| File | What it holds |
|---|---|
| `thresholds.json` | The gates. A missing, extra or null value stops the run. Never relax one to match a result. |
| `data/library.json` | Guides in 12 languages, with restricted, withdrawn, future, expired and other-tenant ones |
| `data/gold.tsv` | Questions with the guide that should answer, or none |
| `data/extraction.json` | The block types expected from each document |

**What the numbers do not show.** The guides, the translations and the questions are synthetic. The people who
wrote the search wrote them too. No subject expert and no native reader has confirmed them. They catch regressions.
They do not support a claim to a client until real questions replace them.

## Calibration

`app/services/knowledge/calibration.json` holds the two search thresholds. Odd questions of each language and kind
are the calibration half, which may be used to choose them (`--sweep` prints the choices). Even ones are held out.
The gates must pass on all questions and again on the held-out half. A change to the way words are indexed needs a
new `INDEX_VERSION`, a new calibration and `python -m app.cli reindex`.
