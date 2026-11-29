"""Measure first rendered A2UI chunk latency and provider-reported token usage."""
import argparse
import json
import statistics
import time
from typing import Any, Dict, List, Optional

import httpx


def run_once(base_url: str, prompt: str, stream_timeout_seconds: float = 600.0) -> Dict[str, Any]:
    started_at = time.perf_counter()
    first_chunk_ms: Optional[float] = None
    usage: Optional[Dict[str, int]] = None
    provider: Optional[str] = None

    # The OpenRouter free pool can stream slowly; give the read side a
    # generous deadline instead of failing a run that would have completed.
    timeout = httpx.Timeout(connect=10.0, read=stream_timeout_seconds, write=30.0, pool=10.0)
    with httpx.Client(timeout=timeout) as client:
        health = client.get(f"{base_url.rstrip('/')}/api/health")
        health.raise_for_status()
        provider = health.json().get("llm_provider")
        with client.stream(
            "POST",
            f"{base_url.rstrip('/')}/api/agent/chat",
            json={"prompt": prompt},
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if event.get("type") == "a2ui" and first_chunk_ms is None:
                    first_chunk_ms = (time.perf_counter() - started_at) * 1000
                elif event.get("type") == "metrics":
                    payload = event.get("payload") or {}
                    provider = payload.get("provider")
                    usage = payload.get("usage")

    return {
        "first_chunk_ms": first_chunk_ms,
        "provider": provider,
        "usage": usage,
    }


def wait_for_backend(base_url: str, timeout_seconds: int) -> None:
    deadline = time.monotonic() + timeout_seconds
    with httpx.Client(timeout=2) as client:
        while True:
            try:
                response = client.get(f"{base_url.rstrip('/')}/api/health")
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"Backend did not become ready at {base_url}")
                time.sleep(1)
                continue
            response.raise_for_status()
            return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--prompt", default="Create a complete landing page for a photography studio")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--latency-target-ms", type=float, default=1500)
    parser.add_argument("--wait-for-backend", action="store_true")
    parser.add_argument("--startup-timeout-seconds", type=int, default=60)
    parser.add_argument("--stream-timeout-seconds", type=float, default=600.0)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    if args.startup_timeout_seconds < 1:
        parser.error("--startup-timeout-seconds must be at least 1")
    if args.wait_for_backend:
        wait_for_backend(args.url, args.startup_timeout_seconds)

    samples: List[Dict[str, Any]] = []
    for index in range(args.runs):
        sample = run_once(args.url, args.prompt, args.stream_timeout_seconds)
        samples.append(sample)
        latency = sample["first_chunk_ms"]
        if latency is None:
            print(f"Run {index + 1}: no A2UI chunk returned")
        else:
            print(f"Run {index + 1}: first A2UI chunk {latency:.0f} ms")
        print(f"  provider: {sample['provider'] or 'unknown'}")
        print(f"  usage: {json.dumps(sample['usage']) if sample['usage'] else 'not reported'}")

    latencies = [sample["first_chunk_ms"] for sample in samples if sample["first_chunk_ms"] is not None]
    usages = [
        sample["usage"]["total_tokens"]
        for sample in samples
        if sample["usage"] and "total_tokens" in sample["usage"]
    ]
    latency_target_failed = not latencies
    if latencies:
        average_latency = statistics.mean(latencies)
        print(f"Average first A2UI chunk: {average_latency:.0f} ms (target < {args.latency_target_ms:.0f} ms)")
        latency_passed = average_latency < args.latency_target_ms
        print("Latency target:", "PASS" if latency_passed else "FAIL")
        latency_target_failed = not latency_passed
    else:
        print("Latency target: NOT MEASURED (no UI chunks returned)")
    if usages:
        average_tokens = statistics.mean(usages)
        print(f"Average tokens: {average_tokens:.0f}")
    else:
        print("Token usage: NOT MEASURED (provider did not report token usage)")

    return 1 if latency_target_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
