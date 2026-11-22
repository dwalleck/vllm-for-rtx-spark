"""Run FlashInfer's pinned public pytest sources against the installed 0.7.5 wheel.

Use the native Windows ARM64 test venv, a clean upstream checkout, an external
output directory that does not exist yet, and the run's exclusive GPU lock.
The upstream pytest.ini and discovered conftests are used in the stock runs.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import time
import xml.etree.ElementTree as ET


PIN = "9aa920602276537b27e017a762a71e3437fc7f0d"
WHEEL_VERSION = "0.7.5"
B12X = "tests/experimental/b12x/"

# Whole-file exclusions: every test/launcher in these files needs multiple
# physical devices (or, for RoCE, multiple ranks and a suitable fabric).
COMM_MULTI = (
    "test_pcie_collective_validation_gpu",
    "test_pcie_dcp_a2a_gpu",
    "test_pcie_dcp_topk_gpu",
    "test_pcie_dma_rank_consistency_gpu",
    "test_pcie_hierarchical_gpu",
    "test_pcie_island_rs_gpu",
    "test_pcie_oneshot_fused_rmsnorm_gpu",
    "test_pcie_oneshot_opposite_order_gpu",
    "test_pcie_oneshot_torture",
    "test_pcie_teardown_gpu",
    "test_roce_oneshot_gpu",
)
MULTI_FILES = {f"{B12X}comm/{stem}.py" for stem in COMM_MULTI}
MULTI_NODES = {
    B12X + "attention/test_qsa_contract.py": (
        "test_qsa_score_uses_tensor_device_and_stream",
        "test_qsa_run_stream_resources_use_plan_device",
    ),
    B12X + "comm/test_pcie_dma_gpu.py": (
        "test_pcie_dma_all_reduce_eager_and_graph",
        "test_pcie_dma_all_reduce_compressed_wire",
        "test_pcie_dma_preparation_tolerates_rank_skew_and_replays",
    ),
    B12X + "loader/test_shared_checkpoint.py": (
        "test_shared_gds_completion_and_group_error",
    ),
    B12X + "norm/test_hyperconnection.py": (
        "test_cute_backend_uses_tensor_device_for_resolution_and_launch",
    ),
    B12X + "quantization/test_mxfp4_csf.py": (
        "test_preparation_rejects_projections_on_different_devices",
    ),
    B12X + "quantization/test_nvfp4_csf.py": (
        "test_pair_rejects_projections_on_different_devices",
    ),
    B12X + "sequence/test_mtp_feedback.py": (
        "test_standalone_cute_norm_uses_source_device_when_non_current",
    ),
    "tests/moe/test_b12x_fused_moe.py": (
        "test_wrapper_shared_output_rejects_other_gpu",
    ),
}

# A nonempty cutoff enables a focused diagnostic only if the stock run could
# not load tests/conftest.py. Descendant conftests (including b12x's autouse
# seed fixture) still load. None of these diagnostics count as stock passes.
FOCUSED = (
    ("pr8300-norm", "tests/norm", ("tests/norm/test_fused_rmsnorm_silu.py",)),
    ("pr8300-compile-pool", "tests/experimental", (
        B12X + "preparation/test_compile_pool_fake_indexing.py",
    )),
    ("pr8300-calibration", "tests/experimental", (B12X + "moe/test_calibration.py",)),
    ("pr8714-sharding-lock", "tests/test_sharding", ("tests/test_sharding/test_state.py",)),
    ("pr8714-sparse-lock", "tests/cpu", ("tests/cpu/jit/test_sparse_cache_lock.py",)),
    ("pr8714-sweep-lock", "tests/prims_ts", (
        "tests/prims_ts/sweep/test_moe_sweep_search.py::"
        "test_gpu_lock_timeout_releases_turnstile_and_preserves_owner",
    )),
    ("pr8714-b12x-cache", "tests/experimental", (
        B12X + "_lib/test_compile_cache_integrity.py",
        B12X + "preparation/test_selection_cache.py",
    )),
)
SOURCE_SCOPE = (
    "tests", "pytest.ini", "pyproject.toml", "scripts/test_sharding",
    "benchmarks/experimental/b12x", "flashinfer",
)

# pytest.ini uses importlib mode. Append (never prepend) the checkout so
# upstream tests/plugins can import each other but release imports prefer the
# wheel over the checkout. Record resolved and actually loaded import origins
# without importing FlashInfer early or overriding any pytest hook.
PYTEST_MAIN = """\
import importlib.util, json, os, pathlib, sys
sys.path.append(os.getcwd())
sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')
origins_file = pathlib.Path(sys.argv[1])
packages = ('flashinfer', 'b12x', '_flashinfer_filelock', 'torch', 'cutlass',
            'portalocker', 'pytest', 'tests')
resolved = {}
for name in packages:
    spec = importlib.util.find_spec(name)
    resolved[name] = spec.origin if spec is not None else None
origins_file.write_text(json.dumps({'resolved': resolved}, indent=2), encoding='utf-8')
expected = json.loads(sys.argv[2])
for name, path in expected.items():
    if resolved[name] is None or pathlib.Path(resolved[name]).resolve() != pathlib.Path(path):
        sys.exit(f'Unexpected {name} import origin: {resolved[name]} (wanted {path})')
import pytest
try:
    code = pytest.main(sys.argv[3:])
finally:
    loaded = {
        name: str(module.__file__)
        for name, module in sorted(sys.modules.items())
        if (name in packages or name.endswith('conftest')
            or name.startswith(('flashinfer.experimental.b12x', 'b12x.'))
            or name.startswith(('benchmarks.experimental.b12x', 'scripts.test_sharding')))
        and getattr(module, '__file__', None) is not None
    }
    origins_file.write_text(json.dumps({'resolved': resolved, 'loaded': loaded}, indent=2), encoding='utf-8')
sys.exit(code)
"""


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(root), *args]).decode("utf-8")


def verify_checkout(root: Path) -> list[str]:
    if Path(git(root, "rev-parse", "--show-toplevel").strip()).resolve() != root:
        raise SystemExit(f"Not an upstream checkout root: {root}")
    if git(root, "rev-parse", "HEAD").strip() != PIN:
        raise SystemExit(f"Expected FlashInfer commit {PIN}: {root}")
    if git(root, "diff", "--cached", "--name-only", PIN, "--"):
        raise SystemExit("Upstream index differs from the release commit")
    paths = git(root, "ls-files", "-vz", "--", *SOURCE_SCOPE).split("\0")[:-1]
    if any(not entry.startswith("H ") for entry in paths):
        raise SystemExit(f"Upstream test sources absent or hidden by index flags: {SOURCE_SCOPE}")
    if git(root, "diff", "--name-only", "--no-ext-diff", "HEAD", "--"):
        raise SystemExit("Tracked upstream checkout differs from the release commit")
    # Include ignored files: an extra conftest or helper must not affect collection.
    if git(root, "ls-files", "--others", "-z", "--", *SOURCE_SCOPE):
        raise SystemExit("Untracked/ignored files present in upstream tests, config or helpers")
    tracked = [entry[2:] for entry in paths]
    for path in ("tests/conftest.py", "scripts/test_sharding/state.py",
                 "flashinfer/gemm/kernels/dense_blockscaled_gemm_sm120_b12x.py",
                 "flashinfer/cute_dsl/sparse/bsa_utils/cache_utils.py"):
        if path not in tracked or not (root / path).is_file():
            raise SystemExit(f"Required tracked source missing: {path}")
    return tracked


def verify_wheel() -> dict[str, str]:
    if sysconfig.get_platform() != "win-arm64" or sys.prefix == sys.base_prefix:
        raise SystemExit("Use the isolated native Windows ARM64 Python venv")
    dist = importlib.metadata.distribution("flashinfer-python")
    if dist.version != WHEEL_VERSION:
        raise SystemExit(f"Expected flashinfer-python=={WHEEL_VERSION}, found {dist.version}")
    origins = {}
    for name, rel in {
        "flashinfer": "flashinfer/__init__.py",
        "b12x": "b12x/__init__.py",
        "_flashinfer_filelock": "_flashinfer_filelock.py",
    }.items():
        spec = importlib.util.find_spec(name)
        expected = dist.locate_file(rel).resolve()
        if spec is None or spec.origin is None or Path(spec.origin).resolve() != expected:
            raise SystemExit(f"{name} must resolve from the FlashInfer wheel at {expected}")
        if not expected.is_relative_to(Path(sys.prefix).resolve()):
            raise SystemExit(f"{name} is not in the selected venv: {expected}")
        origins[name] = str(expected)
    return origins


def make_groups(tracked: list[str]) -> list[tuple[str, str | None, tuple[str, ...]]]:
    test_files = {path for path in tracked if Path(path).match("test_*.py")}
    b12x = sorted(path for path in test_files if path.startswith(B12X))
    groups = list(FOCUSED)
    groups.extend((
        ("b12x-csf", "tests/experimental", tuple(
            p for p in b12x if "csf" in Path(p).stem
        )),
        ("b12x-ple", "tests/experimental", tuple(
            B12X + "sequence/" + file for file in (
                "test_ple.py", "test_ple_embedding.py", "test_ple_hash_checkpoint_order.py",
                "test_disk_row_cache.py", "test_engram.py",
            )
        )),
        ("b12x-loader", "tests/experimental", tuple(p for p in b12x if p.startswith(B12X + "loader/"))),
    ))
    covered = {target.split("::", 1)[0] for _, _, targets in groups for target in targets}
    if not (covered | MULTI_FILES | MULTI_NODES.keys()) <= test_files:
        raise SystemExit("Pinned test manifest differs from the upstream checkout")
    components: dict[str, list[str]] = {}
    for p in b12x:
        if p in covered or p in MULTI_FILES:
            continue
        suffix = p.removeprefix(B12X)
        component = suffix.split("/", 1)[0] if "/" in suffix else "root"
        components.setdefault(component, []).append(p)
    groups.extend((f"b12x-{name}", None, tuple(files)) for name, files in components.items())
    stable = sorted(p for p in test_files if p.startswith(("tests/cpu/", "tests/moe/"))
                    and "b12x" in Path(p).stem)
    groups.extend((f"stable-{Path(p).stem}", None, (p,)) for p in stable)
    if not all(targets for _, _, targets in groups):
        raise SystemExit("A pinned test selection is empty")
    if len({name for name, _, _ in groups}) != len(groups):
        raise SystemExit("Duplicate pinned test group name")
    return groups


def junit_counts(report: Path) -> tuple[dict[str, int], list[str]]:
    totals = dict(passed=0, failed=0, errors=0, skipped=0, xfailed=0)
    collection_errors = []
    for case in ET.parse(report).iter("testcase"):
        if (error := case.find("error")) is not None:
            totals["errors"] += 1
            if error.get("message") == "collection failure":
                collection_errors.append(case.get("name", "unknown"))
        elif case.find("failure") is not None:
            totals["failed"] += 1
        elif (skipped := case.find("skipped")) is not None:
            totals["skipped"] += 1
            if skipped.get("type") == "pytest.xfail":
                totals["xfailed"] += 1  # included in skipped
        else:
            totals["passed"] += 1  # JUnit convention includes non-strict XPASS
    return totals, collection_errors


def run_group(root, out, env, expected_origins, name, targets, timeout, cutoff=None, *, response_file=False):
    path = out / ("standalone" if cutoff else "stock") / name
    path.mkdir(parents=True)
    report = path / "junit.xml"
    origins = path / "origins.json"
    pytest_args = [
        "-c", "pytest.ini", "-v", "-ra", "--tb=short",
        "-p", "no:cacheprovider", "--continue-on-collection-errors", "--color=no",
        f"--junitxml={report}", f"--basetemp={path / 'tmp'}",
    ]
    for target in targets:
        for node in MULTI_NODES.get(target, ()):
            pytest_args.extend(("--deselect", f"{target}::{node}"))
    if cutoff:
        pytest_args.extend(("--confcutdir", cutoff))
    pytest_args.extend(targets)
    if response_file:
        pytest_list = path / "pytest-args.txt"
        pytest_list.write_text("\n".join(pytest_args) + "\n", encoding="utf-8")
        pytest_args = [f"@{pytest_list}"]
    args = [
        sys.executable, "-I", "-B", "-X", "utf8", "-c", PYTEST_MAIN, str(origins),
        json.dumps(expected_origins), *pytest_args,
    ]
    (path / "command.json").write_text(json.dumps(args, indent=2), encoding="utf-8")
    started = time.monotonic()
    stopped = None
    with (path / "stdout.log").open("wb") as stdout, (path / "stderr.log").open("wb") as stderr:
        proc = subprocess.Popen(args, cwd=root, env=env, stdout=stdout, stderr=stderr)
        try:
            proc.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
            # On Windows, killing only pytest can leave a CUDA/compiler child
            # active while the next group starts. Kill its process tree first.
            stopped = "interrupted" if isinstance(exc, KeyboardInterrupt) else "timeout"
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=stdout, stderr=stderr, check=True, timeout=20,
                )
                proc.wait(timeout=5)
            except (subprocess.SubprocessError, OSError):
                stopped = "process_tree_cleanup_failed"

    status = stopped or "pytest_abort"
    counts, collection_errors = None, []
    if report.is_file():
        try:
            counts, collection_errors = junit_counts(report)
        except ET.ParseError:
            status = stopped or "invalid_junit"
        else:
            if not stopped:
                status = {0: "completed", 1: "failed", 2: "pytest_interrupted",
                          3: "pytest_internal_error", 4: "pytest_usage_error",
                          5: "no_tests_collected"}.get(proc.returncode, "process_crashed")
    elif not stopped:
        stderr_data = (path / "stderr.log").read_text(encoding="utf-8", errors="replace")
        conftest = (root / "tests/conftest.py").as_posix().casefold()
        loading_error = f"ImportError while loading conftest '{conftest}'".casefold()
        if loading_error in stderr_data.replace("\\", "/").casefold():
            status = "global_conftest_load_error"
        elif proc.returncode not in range(6):
            status = "process_crashed"
    result = dict(name=name, status=status, returncode=proc.returncode, counts=counts,
                  collection_errors=collection_errors, seconds=round(time.monotonic() - started, 2),
                  targets=list(targets), confcutdir=cutoff, artifacts=path.relative_to(out).as_posix())
    print(f"{result['artifacts']}: {status}, {counts}", flush=True)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="clean FlashInfer checkout at v0.7.5")
    parser.add_argument("output", type=Path, help="new external receipt directory")
    parser.add_argument("--group-timeout", type=int, default=600, metavar="SECONDS")
    parser.add_argument("--group", action="append", help="Run a named receipt group only (repeatable).")
    parser.add_argument("--standalone-if-conftest-blocked", action="store_true",
                        help="run focused diagnostics without tests/conftest.py; never count as stock")
    args = parser.parse_args()
    if args.group_timeout <= 0:
        parser.error("--group-timeout must be positive")
    root, out = args.upstream.resolve(), args.output.resolve()
    ticket_repo = Path(__file__).resolve().parents[3]
    if any(out.is_relative_to(p) for p in (root, ticket_repo, Path(sys.prefix).resolve())):
        parser.error("output must be outside both checkouts and the venv")
    tracked = verify_checkout(root)
    origins = verify_wheel()
    expected_origins = {**origins, "tests": str(root / "tests/__init__.py")}
    groups = make_groups(tracked)
    if args.group:
        selected = set(args.group)
        unknown = selected - {name for name, _, _ in groups}
        if unknown:
            parser.error(f"Unknown group(s): {', '.join(sorted(unknown))}")
        groups = [group for group in groups if group[0] in selected]
    out.mkdir(parents=True, exist_ok=False)

    env = dict(os.environ)
    removed = ("PYTHONPATH", "PYTHONHOME", "PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTEST_DISABLE_PLUGIN_AUTOLOAD",
               "CC", "CXX", "NVCC", "CUDAHOSTCXX")
    for key in removed:
        env.pop(key, None)
    settings = dict(
        CUDA_VISIBLE_DEVICES="0", PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
        FLASHINFER_WORKSPACE_BASE=str(out / "workspace"),
        CUTE_DSL_CACHE_DIR=str(out / "cute-dsl-cache"),
        B12X_COMPILE_CACHE_DIR=str(out / "b12x-compile-cache"),
        TRITON_CACHE_DIR=str(out / "triton-cache"),
    )
    env.update(settings)
    receipt = dict(
        upstream_pin=PIN, cwd=str(root), wheel_version=WHEEL_VERSION, wheel_origins=origins,
        controlled_environment=settings, cleared_environment=removed,
        checkout_direct_sources=[
            "scripts/test_sharding/state.py",
            "flashinfer/gemm/kernels/dense_blockscaled_gemm_sm120_b12x.py",
            "flashinfer/cute_dsl/sparse/bsa_utils/cache_utils.py",
        ],
        group_timeout_seconds=args.group_timeout,
        counts_note="JUnit test/collection reports; startup/crash with no JUnit is not a test count. "
                    "xfailed is a subset of skipped. Non-strict XPASS is a JUnit pass; see stdout.",
        excluded_multi_device=dict(files=sorted(MULTI_FILES), nodes=MULTI_NODES,
                                   non_pytest_launchers=[
                                       B12X + "comm/test_pcie_twoshot.py (torchrun main only)",
                                       B12X + "comm/test_pcie_twoshot_bf16.py (torchrun main only)",
                                       B12X + "comm/validate_prepared_twoshot_native_rows.py",
                                   ]),
        out_of_scope="Unrelated full-project GPU suites, including #8714 block-sparse/VSA sweeps; "
                     "locking and b12x coverage are retained.",
        standalone_limitations="The top-level tests/conftest.py and its hooks/plugins are not loaded: "
                               "no global torch.compile, OOM/JIT skip policies, or GPU/architecture "
                               "marking. Local conftests still apply; missing fixtures are errors. "
                               "Used only after a stock global conftest load error, not stock evidence.",
        stock=[], standalone=[], checkout_rechecked=False,
    )

    def save():
        (out / "summary.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")

    save()
    blocked = set()
    for i, (name, _, targets) in enumerate(groups):
        stock = run_group(root, out, env, expected_origins, name, targets, args.group_timeout)
        receipt["stock"].append(stock)
        save()
        if stock["status"] in ("process_tree_cleanup_failed", "interrupted"):
            return 130 if stock["status"] == "interrupted" else 1
        if stock["status"] != "global_conftest_load_error":
            continue
        blocked.add(name)
        if i != 0 or len(groups) == 1:
            continue
        # The same global conftest gates every selected file. Still attempt
        # all remaining stock targets, but in one response-file invocation.
        broad_targets = tuple(target for _, _, ts in groups[1:] for target in ts)
        broad = run_group(root, out, env, expected_origins, "remaining-after-conftest-block",
                          broad_targets, args.group_timeout, response_file=True)
        receipt["stock"].append(broad)
        save()
        if broad["status"] in ("process_tree_cleanup_failed", "interrupted"):
            return 130 if broad["status"] == "interrupted" else 1
        if broad["status"] == "global_conftest_load_error":
            blocked.update(group_name for group_name, _, _ in groups[1:])
        break

    if args.standalone_if_conftest_blocked:
        for name, cutoff, targets in groups:
            if not cutoff or name not in blocked:
                continue
            focus = run_group(root, out, env, expected_origins, name, targets, args.group_timeout, cutoff)
            receipt["standalone"].append(focus)
            save()
            if focus["status"] in ("process_tree_cleanup_failed", "interrupted"):
                return 130 if focus["status"] == "interrupted" else 1
    verify_checkout(root)
    receipt["checkout_rechecked"] = True
    save()
    return int(any(result["status"] != "completed" for result in receipt["stock"]))


if __name__ == "__main__":
    raise SystemExit(main())
