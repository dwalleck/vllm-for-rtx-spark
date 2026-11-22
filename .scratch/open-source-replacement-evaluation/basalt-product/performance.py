"""Run the unchanged ticket 03 HTTP workload and collect a separate chat timing probe.

Use the same client interpreter for this script and the runner, with
benchmarks/requirements.txt installed. Exit 3 means the 10% comparison is
inconclusive; inspect report.json and the preserved raw receipts.
"""

import argparse
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter

REPO = Path(__file__).resolve().parents[3]
RUNNER = REPO / "benchmarks/throughput/run.py"
PROMPTS = RUNNER.with_name("prompts.json")
REQUIREMENTS = REPO / "benchmarks/requirements.txt"
PINS = {
    RUNNER: "14896ff24676c711412961630183f5580f303f0e17b8ffefaca3dcd4428eace4",
    PROMPTS: "7580738528aac523536a45c4180e11e6642c85f71a7903d01a120c2f39192133",
}
WORKLOADS = ("mixed", "code", "structured", "prose")
CONCURRENCY = (1, 16)
BASELINE = {
    "branch_commit": "1ee8a483470e04ae722a090776084e027b77a1c6",
    "evidence": "03-run-20261121T151916Z/benchmark/result.json",
    "evidence_sha256": "185e60bbe774196b36da4216e0ded54300ea7fb5309b7f017a3645a17a826582",
    "status": "completed_benchmark_with_output_ceiling_truncation",
    "exact_valid_windows": 16,
    "full_output_eligible_windows": 0,
    "capped_requests_including_tail": 140,
    "all_requests_including_tail": 148,
    "capped_output_tokens_per_second_mean": {
        "mixed-c1": 68.025, "mixed-c16": 224.475,
        "code-c1": 62.375, "code-c16": 308.125,
        "structured-c1": 49.200, "structured-c16": 248.975,
        "prose-c1": 43.650, "prose-c16": 230.075,
    },
    "window_metric": "Exact output token IDs received in [start, deadline) / 20 s, including prefill/refill time; mean of two windows, aggregate at c16. Warmup and drain IDs excluded.",
    "phase_metrics": {
        "status": "present_but_not_comparable",
        "scope": "Server per-request phase histogram sums/counts around each measured window through drain. Includes capped requests and tail; sums overlap at c16. No phase control matched to the solo chat diagnostic, or strict-window prefill rate.",
        "example": {
            "result": "mixed-c1-repeat0/result.json",
            "sha256": "a5a31439d6c476fa45881f37a996b01000ab96136ff031fa0eb2055bf620da8f",
            "requests": 3,
            "prefill_kv_computed_tokens": 106,
            "prefill_seconds_sum": 0.32602419999966514,
            "completion_tokens": 1536,
            "decode_seconds_sum": 21.612620200001402,
        },
    },
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def receipt(path, output):
    return {"path": path.relative_to(output).as_posix(), "sha256": digest(path)}


def request_receipt(directory, output):
    result = directory / "result.json"
    if not result.is_file():
        return None
    return {
        "result": load(result),
        "evidence": {path.name: receipt(path, output) for path in directory.iterdir()
                     if path.is_file()},
    }


def benchmark_result(output, benchmark):
    raw = output / "benchmark"
    result = raw / "result.json"
    report = load(result) if result.is_file() else {}
    warmup = request_receipt(raw / "mixed-c1-warm0", output)
    benchmark["first_stream"] = warmup  # Actual runner request, ID/usage checks, chunks and errors.
    windows = report.get("windows", [])
    aggregates = {(row["workload"], row["concurrency"]): row for row in report.get("aggregates", [])}
    benchmark.update(status=report.get("status", "no_runner_report"),
                     runner_result=receipt(result, output) if report else None,
                     runner_error=report.get("error"), cells=[])
    first_failure = None
    for workload in WORKLOADS:
        for concurrency in CONCURRENCY:
            cell = f"{workload}-c{concurrency}"
            observed = [row for row in windows if (row["workload"], row["concurrency"]) == (workload, concurrency)]
            aggregate = aggregates.get((workload, concurrency))
            warm_path = raw / f"{cell}-warm0" / "result.json"
            warm_status = load(warm_path)["status"] if warm_path.is_file() else "not_run"
            if warm_status == "failed" and first_failure is None:
                first_failure = {"stage": "warmup", "cell": cell,
                                 **request_receipt(warm_path.parent, output)}
            if first_failure is None and any(not row["window_valid"] for row in observed):
                first_failure = {"stage": "window", "cell": cell,
                                 "window": next(row for row in observed if not row["window_valid"])}
            if len(observed) == 2 and all(row["window_valid"] for row in observed):
                status = "measured" if all(row["benchmark_full_output_eligible"] for row in observed) else "measured_capped"
                reason = None
            elif observed:
                status, reason = "incomplete", "Runner did not produce two valid 20-second windows."
            else:
                status = "unmeasured"
                reason = (f"Runner stopped at {first_failure['cell']} {first_failure['stage']}; no measured window for this cell."
                          if first_failure else "Runner did not complete a measured window for this cell; see runner log/error.")
            benchmark["cells"].append({"workload": workload, "concurrency": concurrency, "status": status,
                                       "warmup": warm_status, "completed_window_reports": len(observed),
                                       "arithmetic_mean_output_tokens_per_second": aggregate["arithmetic_mean"] if aggregate else None,
                                       "reason": reason})
    benchmark["first_failure"] = first_failure
    benchmark["full_output_eligible_windows"] = sum(row["benchmark_full_output_eligible"] for row in windows)


def chat_diagnostic(port, model, output):
    # Separate from benchmark input and counting: one solo, capped, non-streaming request.
    messages = load(PROMPTS)["workloads"]["mixed"]["messages"][0]
    payload = {"model": model, "messages": messages, "max_tokens": 32, "temperature": 1.0,
               "top_p": 0.95, "ignore_eos": False, "n": 1,
               "chat_template_kwargs": {"enable_thinking": False}, "stream": False}
    path = output / "diagnostic-request.json"
    request_bytes = (json.dumps(payload, ensure_ascii=True, indent=2) + "\n").encode("utf-8")
    path.write_bytes(request_bytes)
    route = "/v1/chat/completions"
    result = {"status": "failed", "workload": "mixed", "prompt_index": 0, "concurrency": 1,
              "requests_attempted": 1, "max_output_tokens": 32, "route": route, "socket_timeout_seconds": 120,
              "request": receipt(path, output), "comparable_to_throughput_gate": False}
    start = perf_counter()
    try:
        with closing(HTTPConnection("127.0.0.1", port, timeout=120)) as conn:
            conn.request("POST", route, request_bytes, {"Content-Type": "application/json"})
            with conn.getresponse() as response:
                result["http_status"] = response.status
                limit = 1 << 20
                raw = response.read(limit + 1)
                result["client_wall_seconds"] = perf_counter() - start
        path = output / "diagnostic-response.bin"
        path.write_bytes(raw[:limit])
        result["response"] = receipt(path, output)
        if len(raw) > limit:
            raise ValueError("Diagnostic response exceeded 1 MiB; raw receipt contains only the prefix")
        if result["http_status"] != 200:
            raise ValueError(f"Diagnostic returned HTTP {result['http_status']}")
        body = json.loads(raw)
        [choice] = body["choices"]
        message, usage = choice["message"], body["usage"]
        counts = [usage[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens")]
        if (body["object"] != "chat.completion" or body["model"] != model or choice["index"] != 0
                or message["role"] != "assistant" or not isinstance(message.get("content"), str)
                or not message["content"].strip() or choice["finish_reason"] not in ("stop", "length")
                or any(type(n) is not int or n <= 0 for n in counts) or counts[0] + counts[1] != counts[2]):
            raise ValueError("Expected a finished assistant completion with authentic, consistent token usage")
        timings = body.get("timings")
        result.update(status="valid_chat", requests_completed=1, usage=usage,
                      finish_reason=choice["finish_reason"], server_timings=timings,
                      timing_status="reported" if isinstance(timings, dict) and
                      all(timings.get(key) is not None for key in ("prompt_ms", "predicted_ms")) else "unavailable",
                      timing_units={
                          "server_timings": "Engine-reported prefill (prompt_ms) and decode (predicted_ms) in milliseconds, *_per_second in tokens/s and *_n in tokens. prompt_n excludes cache_n reused tokens. Retained as reported, not derived from usage.",
                          "client_wall_seconds": "Client wall clock from POST through full non-streaming response body; includes queue, prefill, generation and HTTP; not TTFT or phase time.",
                      })
    except (OSError, HTTPException, ValueError, TypeError, KeyError) as issue:
        result.setdefault("client_wall_seconds", perf_counter() - start)
        result.update(error=repr(issue), requests_completed=0)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be in 1..65535")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    base = f"http://127.0.0.1:{args.port}"
    command = [sys.executable, "-IB", str(RUNNER), "--base-url", base, "--model", args.model,
               "--workloads", str(PROMPTS), "--cases", ",".join(WORKLOADS), "--concurrency", "1,16",
               "--seconds", "20", "--repeats", "2", "--max-tokens", "512", "--warmups", "1",
               "--output", str(output / "benchmark"), "--execute"]
    benchmark = {"argv": command, "exit_code": None, "preflight_error": None}
    gate = {"status": "inconclusive", "max_relative_slowdown_percent": 10, "meets_gate": None,
            "measured_relative_slowdown_percent": None,
            "reason": "Ticket 03 has no full-output eligible window; its capped rates are diagnostic. There is no matched prefill/decode phase comparison."}
    report = {"model": args.model, "base_url": base, "benchmark": benchmark, "baseline": BASELINE,
              "ten_percent_gate": gate, "diagnostic": {"status": "not_run"}}
    try:
        benchmark["source_sha256"] = {path.relative_to(REPO).as_posix(): digest(path) for path in PINS}
        if any(digest != PINS[REPO / path] for path, digest in benchmark["source_sha256"].items()):
            raise ValueError("Runner or prompt file differs from the raw ticket 03 baseline pin")
        package, required = REQUIREMENTS.read_text(encoding="utf-8").strip().split("==")
        if version(package) != required:
            raise ValueError(f"Install benchmarks/requirements.txt: expected {package}=={required}")
    except (OSError, ValueError, PackageNotFoundError) as issue:
        benchmark["preflight_error"] = f"{issue}; use an interpreter with benchmarks/requirements.txt installed"
    else:
        log = output / "benchmark.log"
        with log.open("xb") as stream:
            try:
                benchmark["exit_code"] = subprocess.run(command, cwd=REPO, stdout=stream,
                                                        stderr=subprocess.STDOUT, check=False).returncode
            except OSError as issue:
                benchmark["launch_error"] = repr(issue)
        benchmark["log"] = receipt(log, output)
    benchmark_result(output, benchmark)
    if benchmark["full_output_eligible_windows"] == 0:
        gate["reason"] += " No Basalt full-output eligible window was recorded; see the benchmark receipt."
    if benchmark["preflight_error"] is None:
        report["diagnostic"] = chat_diagnostic(args.port, args.model, output)
    save(output / "report.json", report)
    print(f"10% comparison inconclusive; see {output / 'report.json'}")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
