"""Command-line report contract for the open-source replacement evaluation."""

import argparse
import json
from pathlib import Path
import sys
from typing import Literal, TypedDict


CHECK_NAMES = ("csf", "ple", "loader", "windows-build", "stripped-artifacts", "baseline", "basalt")


class Evidence(TypedDict):
    name: str
    sha256: str


class FailureReason(TypedDict):
    code: str
    message: str


class CheckResult(TypedDict):
    check: str
    status: Literal["pass", "fail", "inconclusive", "not_run"]
    evidence: list[Evidence]
    candidate_version: dict[str, str] | None
    failure_reason: FailureReason | None


def unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return fields


def load_pins(path: Path) -> tuple[dict[str, object], FailureReason | None]:
    try:
        pins = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    except OSError:
        return {}, {"code": "pin_file_unreadable", "message": "Could not read the candidate pin file."}
    except (ValueError, RecursionError):
        return {}, {
            "code": "pin_file_invalid",
            "message": "The candidate pin file is not valid UTF-8 JSON with unique keys.",
        }
    if not isinstance(pins, dict) or any(name not in CHECK_NAMES for name in pins):
        return {}, {
            "code": "pin_file_invalid",
            "message": "The candidate pin file must be an object keyed by check name.",
        }
    return pins, None


def evaluate(check: str, pins: dict[str, object], pin_error: FailureReason | None) -> CheckResult:
    result: CheckResult = {
        "check": check,
        "status": "not_run",
        "evidence": [],
        "candidate_version": None,
        "failure_reason": {
            "code": "adapter_not_available",
            "message": "No adapter is available for this check.",
        },
    }
    if pin_error is not None:
        result["status"] = "fail"
        result["failure_reason"] = pin_error
    elif check in pins:
        pin = pins[check]
        if not isinstance(pin, dict) or not pin or any(
            not key.strip() or not isinstance(value, str) or not value.strip()
            for key, value in pin.items()
        ):
            result["status"] = "fail"
            result["failure_reason"] = {
                "code": "candidate_version_invalid",
                "message": "A candidate pin must be a nonempty object with nonblank string keys and values.",
            }
        else:
            result["candidate_version"] = pin
    return result


def summarize(checks: list[CheckResult]) -> tuple[str, int]:
    if any(check["status"] == "fail" for check in checks):
        return "fail", 1
    if checks and all(check["status"] == "pass" for check in checks):
        return "pass", 0
    return "inconclusive", 3


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--check", action="append", choices=CHECK_NAMES,
                        help="Select a check (repeatable; default: all checks).")
    parser.add_argument("--pins", type=Path, help="Optional JSON file of candidate pins keyed by check name.")
    parser.add_argument("--csf-model", type=Path, help="Run the public CSF decoder on this pinned local checkpoint.")
    parser.add_argument("--csf-evidence", type=Path, help="New JSON file for the CSF comparison evidence.")
    parser.add_argument("--ple-model", type=Path, help="Pinned local Flash-Next checkpoint.")
    parser.add_argument("--ple-map", type=Path, help="Existing NVMe table map (read-only).")
    parser.add_argument("--ple-wheel", type=Path, help="Pinned FlashInfer 0.7.5 wheel.")
    parser.add_argument("--ple-evidence", type=Path, help="New JSON file for the native PLE evidence.")
    parser.add_argument("--loader-model", type=Path, help="Pinned local Flash-Next checkpoint for exact reads.")
    parser.add_argument("--loader-wheel", type=Path, help="FlashInfer 0.7.5 wheel to verify and execute.")
    parser.add_argument("--loader-evidence", type=Path, help="New JSON file for native loader evidence.")
    parser.add_argument("--loader-host-values-control", action="store_true",
                        help="Linux diagnostic only: request explicit host values, not CUDA weight materialization.")
    parser.add_argument("--windows-wheel", type=Path, help="Pinned FlashInfer wheel installed in the probe environment.")
    parser.add_argument("--windows-evidence", type=Path, help="New JSON file for the native Windows import evidence.")
    parser.add_argument("--stripped-model", type=Path, help="Pinned checkpoint for the three stripped adapters.")
    parser.add_argument("--stripped-map", type=Path, help="Existing full PLE map (read-only).")
    parser.add_argument("--stripped-wheel", type=Path, help="Pinned FlashInfer wheel in the stripped environment.")
    parser.add_argument("--stripped-evidence", type=Path, help="New JSON file for the stripped proof.")
    args = parser.parse_args()

    selected = set(args.check or CHECK_NAMES)
    if bool(args.csf_model) != bool(args.csf_evidence) or (args.csf_model and "csf" not in selected):
        parser.error("--csf-model and --csf-evidence must be supplied together for a selected csf check")
    ple_inputs = (args.ple_model, args.ple_map, args.ple_wheel, args.ple_evidence)
    if any(ple_inputs) and (not all(ple_inputs) or "ple" not in selected):
        parser.error("--ple-model, --ple-map, --ple-wheel and --ple-evidence require each other and a selected ple check")
    loader_inputs = (args.loader_model, args.loader_wheel, args.loader_evidence)
    if any(loader_inputs) and (not all(loader_inputs) or "loader" not in selected):
        parser.error("--loader-model, --loader-wheel and --loader-evidence require each other and a selected loader check")
    if args.loader_host_values_control and not all(loader_inputs):
        parser.error("--loader-host-values-control requires the loader inputs")
    windows_inputs = (args.windows_wheel, args.windows_evidence)
    if any(windows_inputs) and (not all(windows_inputs) or "windows-build" not in selected):
        parser.error("--windows-wheel and --windows-evidence require each other and a selected windows-build check")
    stripped_inputs = (args.stripped_model, args.stripped_map, args.stripped_wheel, args.stripped_evidence)
    if any(stripped_inputs) and (not all(stripped_inputs) or "stripped-artifacts" not in selected):
        parser.error("All four --stripped-* inputs require each other and a selected stripped-artifacts check")
    pins, pin_error = load_pins(args.pins) if args.pins is not None else ({}, None)
    checks = [evaluate(name, pins, pin_error) for name in CHECK_NAMES if name in selected]
    if "csf" in selected:
        csf = next(check for check in checks if check["check"] == "csf")
        if csf["status"] == "not_run":
            if args.csf_model:
                from csf_check import run_csf
                run_csf(csf, args.csf_model, args.csf_evidence)
            else:
                csf["failure_reason"] = {"code": "csf_inputs_required",
                                         "message": "Supply --csf-model and --csf-evidence to execute this check."}
    if "ple" in selected:
        ple = next(check for check in checks if check["check"] == "ple")
        if ple["status"] == "not_run":
            if args.ple_model:
                from ple_check import run_ple
                run_ple(ple, *ple_inputs)
            else:
                ple["failure_reason"] = {"code": "ple_inputs_required",
                                         "message": "Supply --ple-model, --ple-map, --ple-wheel and --ple-evidence."}
    if "loader" in selected:
        loader = next(check for check in checks if check["check"] == "loader")
        if loader["status"] == "not_run":
            if args.loader_model:
                from loader_check import run_loader
                run_loader(loader, *loader_inputs, host_values=args.loader_host_values_control)
            else:
                loader["failure_reason"] = {"code": "loader_inputs_required",
                                            "message": "Supply --loader-model, --loader-wheel and --loader-evidence."}
    if "windows-build" in selected:
        windows = next(check for check in checks if check["check"] == "windows-build")
        if windows["status"] == "not_run":
            if args.windows_wheel:
                from windows_check import run_windows
                run_windows(windows, *windows_inputs)
            else:
                windows["failure_reason"] = {"code": "windows_inputs_required",
                                             "message": "Supply --windows-wheel and --windows-evidence."}
    if "stripped-artifacts" in selected:
        stripped = next(check for check in checks if check["check"] == "stripped-artifacts")
        if stripped["status"] == "not_run":
            if args.stripped_model:
                from stripped_check import run_stripped
                run_stripped(stripped, *stripped_inputs, pins=args.pins)
            else:
                stripped["failure_reason"] = {"code": "stripped_inputs_required",
                                              "message": "Supply the stripped checkpoint, map, wheel and evidence paths."}
    status, exit_code = summarize(checks)
    report = {"schema_version": 1, "status": status, "checks": checks}
    sys.stdout.buffer.write((json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
