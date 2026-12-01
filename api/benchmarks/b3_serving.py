"""B3 serving benchmark: compare serving engines (e.g. Ollama vs vLLM) with the same model
and GPU through their OpenAI-compatible chat endpoints.

    python -m benchmarks.b3_serving \\
        --endpoint ollama=http://gpu-host:11434 --endpoint vllm=http://gpu-host:8000 \\
        --model qwen3.5 --concurrency 8 --requests 64 [--gpu-memory]

Reports p50/p95 latency, request and token throughput, and errors per engine at the agreed
concurrency. ``--gpu-memory`` samples ``nvidia-smi`` after each engine run. The result is
evidence for the serving decision, not a pass/fail of the developer (D07 §8.1).
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx

PROMPT = (
    "Convert this procedure step into JSON with keys type and text: "
    "'Check the emergency stop button EST-1 by pressing and releasing it.'"
)


@dataclass
class EngineResult:
    engine: str
    url: str
    model: str
    concurrency: int
    requests: int
    errors: int
    p50_ms: float | None
    p95_ms: float | None
    requests_per_second: float
    completion_tokens_per_second: float | None
    gpu_memory_mib: list[int] | None


def _one(client: httpx.Client, url: str, model: str, max_tokens: int) -> tuple[float, int | None]:
    started = time.perf_counter()
    response = client.post(
        f"{url.rstrip('/')}/v1/chat/completions",
        json={
            "model": model,
            "temperature": 0,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": PROMPT}],
        },
    )
    response.raise_for_status()
    elapsed = (time.perf_counter() - started) * 1000
    usage = response.json().get("usage") or {}
    return elapsed, usage.get("completion_tokens")


def _gpu_memory() -> list[int] | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return [int(v) for v in out.split() if v.strip().isdigit()]


def run_engine(
    name: str,
    url: str,
    model: str,
    concurrency: int,
    requests: int,
    max_tokens: int = 128,
    gpu_memory: bool = False,
    timeout: float = 120.0,
) -> EngineResult:
    latencies: list[float] = []
    tokens: list[int] = []
    errors = 0
    with httpx.Client(timeout=timeout) as client:
        _one(client, url, model, max_tokens)  # warm-up, not counted
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = [pool.submit(_one, client, url, model, max_tokens) for _ in range(requests)]
            for future in futures:
                try:
                    ms, completion = future.result()
                except (httpx.HTTPError, ValueError):
                    errors += 1
                    continue
                latencies.append(ms)
                if completion is not None:
                    tokens.append(completion)
        wall = time.perf_counter() - started
    latencies.sort()
    return EngineResult(
        engine=name,
        url=url,
        model=model,
        concurrency=concurrency,
        requests=requests,
        errors=errors,
        p50_ms=round(statistics.median(latencies), 1) if latencies else None,
        p95_ms=round(latencies[int(0.95 * (len(latencies) - 1))], 1) if latencies else None,
        requests_per_second=round(len(latencies) / wall, 3) if wall else 0.0,
        completion_tokens_per_second=round(sum(tokens) / wall, 1) if tokens and wall else None,
        gpu_memory_mib=_gpu_memory() if gpu_memory else None,
    )


def main(argv: list[str] | None = None) -> list[EngineResult]:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--endpoint",
        action="append",
        required=True,
        help="name=url of an OpenAI-compatible server (repeat per engine)",
    )
    parser.add_argument("--model", required=True)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--requests", type=int, default=64)
    parser.add_argument("--max-tokens", type=int, default=128)
    parser.add_argument("--gpu-memory", action="store_true")
    parser.add_argument("--out", default=str(Path(__file__).parent / "results" / "b3.json"))
    args = parser.parse_args(argv)
    results = []
    for spec in args.endpoint:
        name, _, url = spec.partition("=")
        results.append(
            run_engine(
                name,
                url,
                args.model,
                args.concurrency,
                args.requests,
                args.max_tokens,
                args.gpu_memory,
            )
        )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps([asdict(r) for r in results], indent=2), encoding="utf-8")
    for r in results:
        print(
            f"{r.engine:10} p50={r.p50_ms}ms p95={r.p95_ms}ms rps={r.requests_per_second} "
            f"tok/s={r.completion_tokens_per_second} errors={r.errors}"
        )
    return results


if __name__ == "__main__":
    main()
