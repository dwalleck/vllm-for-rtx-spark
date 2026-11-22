"""Run the three pinned adapters in a dedicated stripped tree, not the server."""

import json
import os
from collections.abc import Callable
from hashlib import file_digest, sha256
from pathlib import Path
import subprocess
import sys


_PIN = {
    "release": "0.7.5",
    "commit": "9aa920602276537b27e017a762a71e3437fc7f0d",
    "wheel_sha256": "f7f3ba5c7e6b437734e9687d59ce6f5258642d5ac17c3ffbda78e290fe650ec3",
}
_ARMS = ("csf", "ple", "loader")
_CLOSED = "stripped_closed_artifact"
_PLE_AUDIT = "SPARK_EVAL_PLE_AUDIT"
_EXIT = {"pass": 0, "fail": 1, "inconclusive": 3}


def _payload(value: dict) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _write_new(path: Path, value: dict) -> None:
    with path.open("xb") as f:
        f.write(_payload(value))


def _inventory(operation: Callable[[], dict]) -> dict:
    from stripped_inventory import InventoryError

    try:
        return operation()
    except InventoryError as exc:
        return {"status": "fail" if exc.code == _CLOSED else "inconclusive",
                "error": {"code": exc.code, "message": str(exc)}, "findings": exc.details}
    except (OSError, ValueError, RuntimeError) as exc:
        return {"status": "inconclusive", "error": {"code": "stripped_inventory_error",
                "message": f"{type(exc).__name__}: {exc}"}}


def _before_path(audit: Path) -> Path:
    return audit.with_suffix(".before.json")


def _audited_worker(tree: Path, audit: Path, operation: Callable[[], int],
                    extra_import_roots: Callable[[], tuple[Path, ...]]) -> int:
    from stripped_inventory import install_audit_hook, prepare_worker, snapshot

    setup = _inventory(lambda: prepare_worker(tree))
    before = {"pid": os.getpid(), "cwd": str(Path.cwd()), "setup": setup}
    after = {"pid": os.getpid(), "operation_invoked": False}
    collect = None
    try:
        if setup["status"] == "pass":
            collect = install_audit_hook()
            before["snapshot"] = _inventory(snapshot)
        # Preserve the before inventory even if a native call terminates the process.
        _write_new(_before_path(audit), before)
        if before.get("snapshot", {}).get("status") != "pass":
            return 3
        after["operation_invoked"] = True
        code = operation()
        after["operation_exit_code"] = code
        return code
    finally:
        if collect is not None:
            after["snapshot"] = _inventory(lambda: snapshot(extra_import_roots=extra_import_roots()))
            after["python_audit"] = _inventory(collect)
        _write_new(audit, after)


def _arm_environment(name: str, work: Path, audit: Path) -> dict[str, str]:
    # Keep the supplied native developer shell (including SDK include/lib and CUDA),
    # not Python injection variables or upstream cache locations from another run.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PYTHON")}
    env.pop(_PLE_AUDIT, None)
    env.pop("FLASHINFER_CUBIN_DIR", None)
    if name == "csf":
        configured_tools = tuple(Path(env[key]).resolve() for key in
                                 ("CUDA_HOME", "CUDA_PATH", "VCTOOLSINSTALLDIR", "VSINSTALLDIR") if env.get(key))
        remove = set()
        for key in ("CC", "CXX"):
            compiler = Path(env.pop(key, ""))
            if compiler.is_absolute():
                bin_dir = compiler.parent.resolve()
                if not any(bin_dir.is_relative_to(root) for root in configured_tools):
                    remove.add(bin_dir)
        if remove:
            env["PATH"] = os.pathsep.join(entry for entry in env.get("PATH", "").split(os.pathsep)
                                          if Path(entry.strip('"')).resolve() not in remove)
    if name == "ple":
        env[_PLE_AUDIT] = str(audit)
    temp, cache = work / "tmp", work / "cache"
    temp.mkdir()
    cache.mkdir()
    env.update({
        "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp),
        "XDG_CACHE_HOME": str(cache), "FLASHINFER_WORKSPACE_BASE": str(cache),
        "TRITON_CACHE_DIR": str(cache / "triton"), "TRITON_HOME": str(cache / "triton-home"),
        "TORCH_EXTENSIONS_DIR": str(cache / "torch"), "TORCHINDUCTOR_CACHE_DIR": str(cache / "inductor"),
        "CUDA_CACHE_PATH": str(cache / "cuda"), "MBX_LOADER_PREPARE": "0",
    })
    return env


def _json_evidence(path: Path, record: dict) -> dict:
    try:
        payload = path.read_bytes()
        record["sha256"] = sha256(payload).hexdigest()
        parsed = json.loads(payload)
        if not isinstance(parsed, dict):
            raise ValueError("Expected a JSON object")
        return parsed
    except (OSError, ValueError) as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"
        return {}


def _audit_summary(before: dict, after: dict) -> dict:
    phases = {"setup": before.get("setup", {}), "before": before.get("snapshot", {}),
              "after": after.get("snapshot", {}), "python_audit": after.get("python_audit", {})}
    closed = [phase for phase, data in phases.items()
              if data.get("error", {}).get("code") == _CLOSED or data.get("denied_attempts")]
    same_process = isinstance(before.get("pid"), int) and before.get("pid") == after.get("pid")
    invoked = after.get("operation_invoked") is True
    complete = same_process and invoked and all(value.get("status") == "pass" for value in phases.values())
    return {"status": "fail" if closed else "pass" if complete else "inconclusive",
            "pid": before.get("pid"), "operation_invoked": invoked, "closed_findings_in": closed,
            "operation_exit_code": after.get("operation_exit_code"),
            "phases": {phase: data.get("status", "missing") for phase, data in phases.items()}}


def _public_path(name: str, detail: dict, status: str) -> dict:
    # Adapter-specific milestones distinguish actual upstream calls from imports
    # and the independent oracle (which can succeed without public output).
    if name == "csf":
        call = detail.get("last_candidate_call", {})
        attempted = call.get("symbol") == "decode_nvfp4_csf_pair adapter" and bool(call.get("projection"))
        projections = detail.get("projections", [])
        returned = len(projections) + int(bool(detail.get("mismatch", {}).get("candidate_sha256")))
        complete = (detail.get("completed_passes", 0) >= 1 and len(projections) == 10
                    and all(row.get("candidate_sha256") for row in projections))
        progress = {"last_candidate_call": call, "completed_passes": detail.get("completed_passes", 0)}
    elif name == "ple":
        reader = detail.get("public_reader", {})
        native_calls = [entry["call"] for entry in reader.get("native_attempts", [])]
        registered = reader.get("public_registration_complete") is True
        attempted = "b12x.loader._native.load()" in native_calls or registered
        returned = reader.get("rows_returned", 0)
        complete = (registered and reader.get("public_map_opened") is True
                    and reader.get("native_stage") == "read_completed" and reader.get("opened_existing_map") is True
                    and returned == len(reader.get("candidate_rows", [])) == 13)
        progress = {"stage": reader.get("native_stage"), "native_calls": native_calls,
                    "public_registration_complete": registered, "worker_exit_code": reader.get("worker", {}).get("exit_code")}
    else:
        reader = detail.get("public_reader", {})
        stage = reader.get("stage")
        attempted = bool(reader.get("source")) and stage in {
            "session", "native_prerequisite", "native_build", "native_import", "read_prerequisite", "read",
            "transfer", "stats", "close", "complete",
        }
        returned = len(reader.get("rows", []))
        complete = (reader.get("status") == "completed" and stage == "complete" and returned > 0
                    and returned == len(detail.get("port_rows", [])))
        progress = {"stage": stage, "matched_tensors": detail.get("matched_tensors", 0)}
    return {"candidate_operation_attempted": attempted, "returned_outputs": returned, **progress,
            "status": "pass" if attempted and complete else "fail" if attempted and status == "fail" else "inconclusive"}


def _launch(name: str, directory: Path, tree: Path, model: Path, table: Path, wheel: Path,
            pins: Path | None) -> dict:
    report, detail, audit, stderr = (directory / f"{name}.{suffix}"
                                    for suffix in ("report.json", "details.json", "audit.json", "stderr.log"))
    work = directory / name
    work.mkdir()
    ple_audit = directory / "ple.worker.audit.json"
    argv = ["--check", name, f"--{name}-model", str(model), f"--{name}-evidence", str(detail)]
    if name == "ple":
        argv += ["--ple-map", str(table)]
    if name in ("ple", "loader"):
        argv += [f"--{name}-wheel", str(wheel)]
    if pins is not None:
        argv += ["--pins", str(pins)]
    command = [sys.executable, "-I", "-B", "-X", "utf8", "-X", f"pycache_prefix={work / 'pycache'}",
               str(Path(__file__).resolve()), str(tree), str(audit), *argv]
    arm = {"command": command, "cwd": str(work), "exit_code": None, "files": {}}
    env = _arm_environment(name, work, ple_audit)
    try:
        with report.open("xb") as out, stderr.open("xb") as err:
            completed = subprocess.run(command, cwd=work, env=env, stdout=out, stderr=err, check=False)
        arm["exit_code"] = completed.returncode
    except OSError as exc:
        arm["launch_error"] = f"{type(exc).__name__}: {exc}"

    def load(path: Path) -> dict:
        receipt = arm["files"][path.name] = {}
        return _json_evidence(path, receipt)

    cli = load(report)
    evidence = load(detail)
    arm["audit"] = _audit_summary(load(_before_path(audit)), load(audit))
    if name == "ple":
        arm["worker_audit"] = _audit_summary(load(_before_path(ple_audit)), load(ple_audit))
    if stderr.is_file():
        with stderr.open("rb") as stream:
            arm["files"][stderr.name] = {"sha256": file_digest(stream, "sha256").hexdigest()}

    checks = cli.get("checks", [])
    check = checks[0] if isinstance(checks, list) and len(checks) == 1 and isinstance(checks[0], dict) else {}
    status = check.get("status", "missing")
    harness_ok = (cli.get("schema_version") == 1 and check.get("check") == name and isinstance(status, str)
                  and status in _EXIT and cli.get("status") == status
                  and arm["exit_code"] == arm["audit"]["operation_exit_code"] == _EXIT[status]
                  and arm["audit"]["operation_invoked"])
    details_ok = (harness_ok and bool(evidence) and all(evidence.get(key) == check.get(key) for key in
                  ("check", "status", "failure_reason", "candidate_version"))
                  and check.get("evidence") == [{"name": detail.name, "sha256": arm["files"][detail.name]["sha256"]}])
    arm.update(harness_execution="pass" if harness_ok else "inconclusive",
               adapter_detail="pass" if details_ok else "inconclusive", adapter_result=check,
               public_data_path=_public_path(name, evidence if details_ok else {}, status))
    if name == "ple":
        worker = arm["worker_audit"]
        worker_code = arm["public_data_path"]["worker_exit_code"]
        arm["worker_execution"] = ("pass" if worker["operation_invoked"] and worker["pid"] != arm["audit"]["pid"]
                                   and worker["operation_exit_code"] == worker_code == 0 else "inconclusive")
    # The adapter's narrower in-operation inventory is evidence too: a closed
    # module seen there must not be excused by a clean outer after snapshot.
    inventories = [evidence.get("module_audit", {}), evidence.get("public_reader", {}).get("audit", {})]
    reason = check.get("failure_reason") or {}
    arm["adapter_closed_findings"] = any(any(inventory.get(key) for key in
        ("closed_images", "closed_python_modules", "closed_table_modules")) for inventory in inventories) or (
        reason.get("code") in ("ple_closed_table_loaded", "loader_closed_artifact")
        or (reason.get("code") == "csf_comparison_failed" and "Closed CSF mapping:" in reason.get("message", "")))
    return arm


def _verdict(detail: dict) -> tuple[str, str | None, str | None]:
    arms = detail["arms"]
    audits = [arm["audit"]["status"] for arm in arms.values()]
    if "ple" in arms:
        audits.append(arms["ple"]["worker_audit"]["status"])
    preflight = [detail.get(key, {}).get("status") for key in ("preflight", "model_scan")]
    closed = "fail" in preflight + audits or any(arm["adapter_closed_findings"] for arm in arms.values())
    isolation_ok = len(audits) == 4 and all(status == "pass" for status in preflight + audits)
    harness_ok = (len(arms) == len(_ARMS) and all(arm["harness_execution"] == "pass" for arm in arms.values())
                  and arms["ple"]["worker_execution"] == "pass")
    attempts_ok = harness_ok and all(arm["public_data_path"]["candidate_operation_attempted"] for arm in arms.values())
    detail_ok = harness_ok and all(arm["adapter_detail"] == "pass" for arm in arms.values())
    paths = {name: arm["public_data_path"]["status"] for name, arm in arms.items()}
    negatives = [name for name, arm in arms.items()
                 if arm["audit"]["status"] == "pass" and arm["adapter_detail"] == "pass"
                 and (name != "ple" or arm["worker_audit"]["status"] == arm["worker_execution"] == "pass")
                 and arm["public_data_path"]["candidate_operation_attempted"] and arm["adapter_result"]["status"] == "fail"]
    compatible = (not closed and isolation_ok and detail_ok and attempts_ok and
                  all(paths[name] == "pass" and arms[name]["adapter_result"]["status"] == "pass" for name in _ARMS))
    compatibility = "pass" if compatible else "fail" if not closed and negatives else "inconclusive"
    if closed:
        status, code, message = "fail", _CLOSED, "A closed artifact or a denied access to one was observed."
    elif not (isolation_ok and detail_ok and attempts_ok):
        status, code, message = ("inconclusive", "stripped_evidence_incomplete",
                                 "Required isolation, adapter evidence or public operation evidence is missing.")
    elif negatives:
        status, code, message = ("fail", "stripped_public_adapter_failed",
                                 f"Public adapter checks failed under clean isolation: {', '.join(negatives)}.")
    elif not compatible:
        status, code, message = ("inconclusive", "stripped_public_path_incomplete",
                                 "Clean isolation does not establish working public data paths and compatibility.")
    else:
        status, code, message = "pass", None, None
    detail["boundaries"] = {
        "harness_execution": "pass" if harness_ok else "inconclusive",
        "closed_artifact_isolation": "fail" if closed else "pass" if isolation_ok else "inconclusive",
        "public_candidate_attempts": "pass" if attempts_ok else "inconclusive",
        "public_data_paths": paths, "confirmed_adapter_negatives": negatives,
        "full_adapter_compatibility": compatibility, "serving_path": "not_run",
    }
    return status, code, message


def run_stripped(result, model: Path, table: Path, wheel: Path, output: Path, *, pins: Path | None = None) -> None:
    """Require an audited real native run and compatibility from every public adapter."""
    from stripped_inventory import preflight, scan_model

    if any(_PIN.get(key) != value for key, value in (result["candidate_version"] or {}).items()):
        result.update(status="fail", failure_reason={"code": "candidate_pin_mismatch",
                      "message": "Requested stripped pin does not match the evaluated FlashInfer wheel."})
        return
    result["candidate_version"] = _PIN
    tree = Path(__file__).resolve().parents[2]
    detail = {"schema_version": 1, "check": "stripped-artifacts", "candidate_version": _PIN,
              "scope": "Native Windows ARM64 adapters only. No serving-path or system-wide file I/O proof.",
              "arms": {}}
    try:
        work = (tree.parent / "work").resolve(strict=True)
        output = output.parent.resolve(strict=True) / output.name
        if output.suffix != ".json" or not output.parent.is_relative_to(work):
            raise ValueError("Stripped evidence must be a new .json file under the dedicated proof/work directory")
        if work != tree.parent / "work":
            raise ValueError("The dedicated proof/work directory must not redirect outside the stripped layout")
    except (OSError, ValueError) as exc:
        result.update(status="inconclusive", failure_reason={"code": "stripped_output_invalid", "message": str(exc)})
        return
    try:
        with output.open("xb") as stream:
            try:
                detail["preflight"] = _inventory(lambda: preflight(tree, wheel))
                if detail["preflight"]["status"] == "pass":
                    detail["model_scan"] = _inventory(lambda: scan_model(model))
                if detail.get("model_scan", {}).get("status") == "pass":
                    model, table, wheel = (path.resolve(strict=True) for path in (model, table, wheel))
                    if not table.is_file():
                        raise ValueError("The existing PLE map must be a file")
                    pins = pins.resolve(strict=True) if pins is not None else None
                    directory = output.with_suffix("")
                    directory.mkdir()
                    detail["child_evidence_directory"] = directory.name
                    for name in _ARMS:
                        detail["arms"][name] = _launch(name, directory, tree, model, table, wheel, pins)
            except (OSError, ValueError) as exc:
                detail["error"] = {"type": type(exc).__name__, "message": str(exc)}
            status, code, message = _verdict(detail)
            result.update(status=status, failure_reason={"code": code, "message": message} if code else None)
            detail.update(status=status, failure_reason=result["failure_reason"])
            payload = _payload(detail)
            stream.write(payload)
        result["evidence"] = [{"name": output.name, "sha256": sha256(payload).hexdigest()}]
    except OSError as exc:
        result.update(status="fail", failure_reason={"code": "stripped_evidence_unwritable", "message": str(exc)})


def _run_cli(argv: list[str]) -> int:
    import run

    sys.argv = [str(Path(run.__file__)), *argv]
    return run.main()


def _arm_child() -> int:
    tree, audit = (Path(argument) for argument in sys.argv[1:3])
    argv = sys.argv[3:]
    sys.path.insert(0, str(Path(__file__).resolve().parent))

    def extra_roots() -> tuple[Path, ...]:
        if argv[:2] != ["--check", "loader"]:
            return ()
        # Loader removes the wheel extraction from sys.path after the call;
        # its imported modules still point to that verified private copy.
        return tuple(Path(os.environ["TEMP"]).glob("fi-*"))

    return _audited_worker(tree, audit, lambda: _run_cli(argv), extra_roots)


if __name__ == "__main__":
    raise SystemExit(_arm_child())
