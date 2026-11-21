"""Read completed ticket-03 runner output and print a compact JSON receipt.

Usage: python .scratch/open-source-replacement-evaluation/dynamic-k7/extract-receipt.py RESULTS_DIR
Keep the raw output as evidence. The receipt checks the runner's client-side
results; server build, model revision, dynamic K=7 and hardware are separate.
"""

import argparse
import hashlib
import json
from pathlib import Path
import statistics
import sys


WORKLOADS = ('mixed', 'code', 'structured', 'prose')
CONCURRENCIES = (1, 16)
REPEATS = 2
SECONDS = 20
MAX_TOKENS = 512
WARMUP_TOKENS = 32
MODEL = 'Qwen/Qwen3.8-Flash-Next'
SOURCES = {
    'run.py': ('executed-source.py', '14896ff24676c711412961630183f5580f303f0e17b8ffefaca3dcd4428eace4'),
    'prompts.json': ('workloads.json', '7580738528aac523536a45c4180e11e6642c85f71a7903d01a120c2f39192133'),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    data = path.read_bytes()
    try:
        return json.loads(data), sha(data)
    except ValueError as issue:
        raise ValueError(f'{path}: {issue}') from issue


def portable_parts(path):
    return path.replace('\\', '/').split('/')


def audit_window(root, record, name, concurrency, repeat):
    directory = f'{name}-c{concurrency}-repeat{repeat}'
    relative = f'{directory}/result.json'
    require((record['workload'], record['concurrency'], record['repeat']) == (name, concurrency, repeat)
            and portable_parts(record['result'])[-2:] == [directory, 'result.json'],
            f'{directory}: unexpected window membership or path')
    result, digest = load(root / relative)
    require(record['result_sha256'] == digest, f'{directory}: result digest mismatch')
    for summary in (record, result):
        require(summary['status'] == 'completed_observation', f'{directory}: {summary["status"]}')
        for key, expected in (('window_valid', True), ('benchmark_full_output_eligible', True),
                              ('output_ceiling_truncation_observed', False)):
            require(summary.get(key) is expected, f'{directory}: {key}={summary.get(key)!r}, expected {expected}')
        require(summary['measured_seconds'] == SECONDS, f'{directory}: wrong window duration')
    rate_key = 'aggregate_window_tokens_per_second'
    count_key = 'window_token_ids_count'
    rate, count = result[rate_key], result[count_key]
    require(type(rate) in (int, float) and type(count) is int and count >= 0 and rate == count / SECONDS
            and record[rate_key] == rate and record[count_key] == count, f'{directory}: inconsistent token rate')
    return {'result': relative, 'sha256': digest, count_key: count, 'tokens_per_second': rate}


def extract(root):
    report, report_digest = load(root / 'result.json')
    status, reason = report['status'], report.get('error')
    require(status == 'completed_benchmark', f'runner status {status}' + (f': {reason}' if reason else ''))
    for key, expected in (('HTTP_executed', True), ('all_windows_valid', True),
                          ('all_windows_full_output_eligible', True), ('any_output_ceiling_truncation', False),
                          ('source_unchanged', True)):
        require(report.get(key) is expected, f'runner status {status}: {key}={report.get(key)!r}, expected {expected}')
    require(report['schema_validation_preflight']['ready'] is True, 'guided schema preflight was not ready')
    settings = dict(workload_order=list(WORKLOADS), concurrency_order=list(CONCURRENCIES), seconds=SECONDS,
                    repeats=REPEATS, max_tokens_local_ceiling=MAX_TOKENS, warmups_per_workload_concurrency=1,
                    warmup_max_tokens=WARMUP_TOKENS, seed='omitted', top_k='omitted')
    for key, value in settings.items():
        require(report[key] == value, f'{key}: expected {value!r}, found {report[key]!r}')
    pins = {name: digest for name, (_, digest) in SOURCES.items()}
    reported_sources = report['source_sha256']
    require(len(reported_sources) == len(pins)
            and {portable_parts(path)[-1]: digest for path, digest in reported_sources.items()} == pins,
            'reported runner/prompt identities do not match the ticket pins')
    for path, digest in SOURCES.values():
        require(sha((root / path).read_bytes()) == digest, f'{path}: captured source digest mismatch')
    request_settings = dict(model=MODEL, max_tokens=MAX_TOKENS, temperature=1.0, top_p=0.95,
                            ignore_eos=False, n=1, chat_template_kwargs={'enable_thinking': False},
                            stream=True, stream_options={'include_usage': True}, return_token_ids=True)
    requests = report['requests']
    require(set(requests) == set(WORKLOADS), 'unexpected planned requests')
    for name, request in requests.items():
        require(all(request.get(key) == value for key, value in request_settings.items()),
                f'{name}: recorded request settings do not match the pins')
    cell_count = len(WORKLOADS) * len(CONCURRENCIES)
    require(len(report['windows']) == cell_count * REPEATS and len(report['aggregates']) == cell_count,
            'expected exactly eight cells with two windows each')
    cells = []
    for name in WORKLOADS:
        for concurrency in CONCURRENCIES:
            index = len(cells)
            runs = [audit_window(root, report['windows'][index * REPEATS + repeat], name, concurrency, repeat)
                    for repeat in range(REPEATS)]
            rates = [run['tokens_per_second'] for run in runs]
            mean = statistics.mean(rates)
            aggregate = report['aggregates'][index]
            require((aggregate['workload'], aggregate['concurrency']) == (name, concurrency)
                    and aggregate['runs'] == rates and aggregate['arithmetic_mean'] == mean,
                    f'{name}/c{concurrency}: aggregate does not match window rates')
            cells.append(dict(workload=name, concurrency=concurrency, runs=runs,
                              arithmetic_mean_tokens_per_second=mean))
    return dict(schema_version=1, status='eligible_throughput_results', model=MODEL, settings=settings,
                client_dependencies=report['client_dependencies'], source_sha256=pins,
                result_json_sha256=report_digest, cells=cells)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('results', type=Path, help='Completed throughput runner output; read only')
    args = parser.parse_args()
    try:
        receipt = extract(args.results)
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, RuntimeError) as issue:
        print(f'Receipt rejected: {issue}', file=sys.stderr)
        return 1
    print(json.dumps(receipt, ensure_ascii=True, allow_nan=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
