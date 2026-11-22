"""Probe the pinned FlashInfer b12x PLE reader, separately from the map oracle."""

import importlib
import importlib.util
import json
import os
import platform
import struct
import subprocess
import sys
import tempfile
import traceback
from hashlib import file_digest, sha256
from pathlib import Path
from time import perf_counter_ns
from zipfile import ZipFile


COMMIT = "9aa920602276537b27e017a762a71e3437fc7f0d"
WHEEL_SHA256 = "f7f3ba5c7e6b437734e9687d59ce6f5258642d5ac17c3ffbda78e290fe650ec3"
_B12X = "flashinfer/experimental/b12x/"
_PLE_DISK = _B12X + "sequence/ple_embedding/_disk.py"
_ENGRAM_DISK = _B12X + "sequence/engram/_disk.py"
_NATIVE = _B12X + "loader/_native.py"
_ROW_PLAN = _B12X + "loader/_row_plan.h"
_QUEUE_DEPTH = 64


def _map_offsets(meta, row_id):
    page, in_page = divmod(row_id, meta["rows_per_page"])
    base = meta["data_offset"] + page * meta["page_bytes"] + in_page * meta["row_stride"]
    return base + meta["weight_offset"], base + meta["scale_offset"]


def _format_evidence(meta):
    shard_rows = meta["rows_per_shard"]
    weights, scales = meta["weight_width"], meta["scale_width"]
    witnesses = []
    for row_id in (1, meta["rows_per_page"]):
        if row_id >= min(shard_rows, meta["total_rows"]):
            continue
        weight_base, scale_base = _map_offsets(meta, 0)
        expected = _map_offsets(meta, row_id)
        candidate = (weight_base + row_id * weights, scale_base + row_id * scales)
        if candidate != expected:
            witnesses.append({
                "id": row_id,
                "shard": 0,
                "map_offsets": dict(zip(("weight", "scale"), expected)),
                "public_offsets_from_row_0": dict(zip(("weight", "scale"), candidate)),
            })
    return {
        "format_incompatible": bool(witnesses),
        "format_counterexample": {
            "criterion": "Register the existing map directly with its checkpoint shard geometry",
            "public_offset_rule": "source_offset[shard, plane] + (id % shard_rows) * plane_row_bytes",
            "public_rule_source": _ROW_PLAN + ":ple_plan",
            "map_offset_rule": "data_offset + (id // rows_per_page) * page_bytes + (id % rows_per_page) * row_stride + plane_offset",
            "checkpoint_shard_count": meta["shard_count"],
            "checkpoint_shard_rows": shard_rows,
            "map_row_0_plane_bases": list(_map_offsets(meta, 0)),
            "offset_mismatches": witnesses,
            "one_row_shard_workaround": {
                "source_registrations": 2 * meta["total_rows"],
                "note": "Offsets could be expressed with one-row pseudo-shards, not the checkpoint's shard geometry. Each plane registration grows and sorts the native source array; this was not attempted.",
            },
        },
        "public_layouts": {
            "ple_embedding": {
                "source": _PLE_DISK,
                "format": "NVFP4 group16 weights and FP8 E4M3 row scales in separate dense planes",
                "head_dim": 160,
                "weight_row_bytes": 80,
                "scale_row_bytes": 10,
            },
            "engram": {
                "source": _ENGRAM_DISK,
                "format": "FP8 E4M3 weights and raw E8M0 row scales in separate dense planes",
                "weight_row_bytes": 256,
                "scale_row_bytes": 8,
            },
        },
        "backend_requirements": {
            "io_uring": (
                "The C99 loader requires POSIX/Linux headers and O_DIRECT. The row "
                "constructor requires liburing and a kernel supporting io_uring; "
                "no Windows backend is implemented."
            ),
            "gds": (
                "Not attempted: the alternative needs CUDA GPU staging and cuFile; "
                "its native loader uses libcufile.so and the same O_DIRECT row planner."
            ),
        },
    }


def _error(exc):
    return {
        "type": type(exc).__name__,
        "message": str(exc),
        "traceback": traceback.format_exc(),
    }


def _tracked(attempts, call, operation):
    started = perf_counter_ns()
    attempt = {"call": call}
    attempts.append(attempt)
    try:
        return operation()
    except Exception as exc:
        attempt["error"] = _error(exc)
        raise
    finally:
        attempt["elapsed_ns"] = perf_counter_ns() - started


def _source(root, module):
    return Path(module.__file__).resolve().relative_to(root).as_posix()


def _resolve_disk_table(root, name):
    module = importlib.import_module(f"b12x.sequence.{name}")
    disk_table = module.DiskTable
    return _source(root, sys.modules[disk_table.__module__])


def _public_open(root, table, meta, report):
    # Use real checkpoint geometry and a one-token cache, not a synthetic _State
    # or a resident table allocation. This is the public PLE (not Engram) path.
    api = importlib.import_module("b12x.sequence.ple_embedding")
    report["public_disk_source"] = _source(root, sys.modules[api.DiskTable.__module__])
    caps = api.Caps(**meta["public_geometry"], device="cuda:0", max_tokens=1, max_seqs=1,
                    dense_layer_ordinal=0, tp_size=1, tp_rank=0,
                    quant_mode="nvfp4_group16", table_memory="io_uring")
    layout = api.storage_layout(caps)
    report["public_storage_layout"] = {"rows": layout.padded_vocab_size,
                                       "weight": list(layout.weight_shape), "scale": list(layout.weight_scale_shape)}
    if layout.padded_vocab_size != meta["total_rows"]:
        raise ValueError("Public PLE storage geometry does not match the existing table row count")
    disk = api.DiskTable(layout, meta["rows_per_shard"])
    for shard in range(meta["shard_count"]):
        for scale, offset in enumerate(_map_offsets(meta, shard * meta["rows_per_shard"])):
            disk.add_shard(shard, str(table), offset, scale=bool(scale))
            report["public_map_opened"] = True
    report["public_registration_complete"] = True


def _canonical_loader(root):
    module = importlib.import_module("b12x.loader._native")
    if _source(root, module) != _NATIVE:
        raise ImportError("b12x native loader did not resolve to the pinned wheel source")
    return module


def _direct_loader(root):
    # This file has no package-relative imports. Load the original source and
    # its original adjacent C files, but not the package's Python dependencies.
    spec = importlib.util.spec_from_file_location("_ple_probe_loader", root / _NATIVE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _raw_probe(root, table, meta, ids, report):
    attempts = report["native_attempts"]
    try:
        native_loader = _tracked(
            attempts, "import b12x.loader._native", lambda: _canonical_loader(root)
        )
        report["native_loader_import"] = "b12x.loader._native"
    except Exception:
        native_loader = _tracked(
            attempts, f"load source file {_NATIVE}", lambda: _direct_loader(root)
        )
        report["native_loader_import"] = "direct verified source file"

    report["native_stage"] = "load"
    native = _tracked(attempts, "b12x.loader._native.load()", native_loader.load)
    extension = Path(native.__file__).resolve()
    report["native_extension"] = extension.relative_to(root.parent / "cache").as_posix()
    weights, scales = meta["weight_width"], meta["scale_width"]
    shard_rows, total_rows = meta["rows_per_shard"], meta["total_rows"]
    args = (shard_rows, total_rows, 0, total_rows, weights, scales, len(ids), _QUEUE_DEPTH)
    report["native_stage"] = "construct"
    reader = _tracked(attempts, f"ple_reader{args}", lambda: native.ple_reader(*args))

    def register():
        # Anchor each dense plane at the actual first row of the relevant map
        # shard. Registration can accept these file ranges without validating
        # layout; bytes after row zero of a shard may still be wrong.
        for shard in sorted({row_id // shard_rows for row_id in ids}):
            for scale, offset in enumerate(_map_offsets(meta, shard * shard_rows)):
                native.ple_reader_add(reader, shard, str(table), offset, bool(scale))
                report["opened_existing_map"] = True
                report["registered_source_planes"] += 1

    report["native_stage"] = "register"
    _tracked(attempts, f"ple_reader_add for sampled shards in {table}", register)
    report["native_stage"] = "read"
    weight_out, scale_out = bytearray(len(ids) * weights), bytearray(len(ids) * scales)
    packed_ids = struct.pack(f"={len(ids)}q", *ids)
    _tracked(
        attempts,
        f"ple_reader_run for global IDs {ids}",
        lambda: native.ple_reader_run(reader, packed_ids, weight_out, scale_out, len(ids)),
    )
    report["native_stage"] = "read_completed"
    report["candidate_rows"] = [
        {
            "id": row_id,
            "weight": weight_out[i * weights : (i + 1) * weights].hex(),
            "scale": scale_out[i * scales : (i + 1) * scales].hex(),
        }
        for i, row_id in enumerate(ids)
    ]
    report["rows_returned"] = len(ids)


def _loaded_images(process):
    return sorted({
        mapping.path
        for mapping in process.memory_maps(grouped=False)
        if Path(mapping.path).suffix.lower() in (".dll", ".pyd", ".exe", ".so")
    })


def _closed_table_modules(images):
    return sorted({path for path in images if Path(path).name.casefold().startswith(
        ("mbx_ple", "libmbx_ple", "libmbx_table", "mbx_table"))})


def _worker(root, table, request):
    report = {
        "public_imports": [],
        "public_scope": "Construct PLE DiskTable from checkpoint geometry and register existing map; resolve Engram separately.",
        "public_map_opened": False,
        "native_backend": "io_uring",
        "native_scope": "Raw CPU buffers via the production native reader, without CUDA staging.",
        "native_attempts": [],
        "native_stage": "import",
        "opened_existing_map": False,
        "registered_source_planes": 0,
        "rows_returned": 0,
        "host": {
            "platform": sys.platform,
            "machine": platform.machine(),
            "python": sys.executable,
            "python_version": sys.version,
            "CC": os.environ.get("CC"),
            "CUDA_HOME": os.environ.get("CUDA_HOME"),
            "CUDA_PATH": os.environ.get("CUDA_PATH"),
        },
    }
    audit = report["audit"] = {
        "method": "psutil mapped image snapshots before/after candidate",
        "loaded_images_before": [],
        "loaded_images_after": [],
        "closed_table_modules": [],
        "passed": False,
    }
    try:
        import psutil

        process = psutil.Process()
        audit["loaded_images_before"] = _loaded_images(process)
        audit["closed_table_modules"] = _closed_table_modules(audit["loaded_images_before"])
    except Exception as exc:
        audit["error"] = _error(exc)
        return report
    if audit["closed_table_modules"]:
        return report

    try:
        if "b12x" in sys.modules or "flashinfer" in sys.modules:
            raise ImportError("candidate package is already imported outside the pinned source path")
        sys.path.insert(0, str(root))
        for name in ("ple_embedding", "engram"):
            attempts = report["public_imports"]
            try:
                source = _tracked(
                    attempts,
                    f"resolve b12x.sequence.{name}.DiskTable",
                    lambda: _resolve_disk_table(root, name),
                )
            except Exception:
                continue  # Keep the original error and try the independent paths.
            attempts[-1]["source"] = source
        try:
            _tracked(report["public_imports"], "PLE storage_layout / DiskTable / add_shard",
                     lambda: _public_open(root, table, request["metadata"], report))
        except Exception:
            pass  # Keep the original public-API error; also exercise the raw reader below.
        _raw_probe(root, table, request["metadata"], request["ids"], report)
    except Exception as exc:
        report["native_error"] = _error(exc)
    finally:
        torch = sys.modules.get("torch")
        if torch is not None:
            report["host"]["torch"] = torch.__version__
        try:
            audit["loaded_images_after"] = _loaded_images(process)
            audit["closed_table_modules"] = _closed_table_modules(
                audit["loaded_images_before"] + audit["loaded_images_after"]
            )
            if sys.platform == "win32":
                audit["peak_working_set_bytes"] = process.memory_info().peak_wset
            environment = Path(sys.prefix).resolve()
            audit["external_site_images"] = sorted({path for path in audit["loaded_images_before"] + audit["loaded_images_after"]
                if "site-packages" in Path(path).parts and not Path(path).resolve().is_relative_to(environment)})
            audit["passed"] = not (audit["closed_table_modules"] or audit["external_site_images"])
        except Exception as exc:
            audit["error"] = _error(exc)
    return report


def probe_candidate(wheel: Path, table: Path, metadata: dict, rows: list[dict]) -> dict:
    """Return JSON evidence; only the upstream native run can produce candidate rows."""
    wheel, table = wheel.resolve(), table.resolve()
    receipt = _format_evidence(metadata)
    # These are independent OS reads at the planner's addresses, not output
    # returned by FlashInfer. Check actual data as well as the address formula.
    samples = {row["id"]: row for row in rows}
    with table.open("rb", buffering=0) as source:
        for witness in receipt["format_counterexample"]["offset_mismatches"]:
            observed = {}
            for plane, offset in witness["public_offsets_from_row_0"].items():
                expected = samples[witness["id"]]["source_" + plane]
                source.seek(offset)
                data = source.read(len(expected))
                if len(data) != len(expected):
                    raise ValueError("Short read at the public planner's offset")
                observed[plane] = {"sha256": sha256(data).hexdigest(), "matches_checkpoint": data == expected}
            witness["independent_reads_at_public_offsets"] = observed
    receipt.update({"commit": COMMIT, "wheel": str(wheel), "wheel_sha256": WHEEL_SHA256})
    with wheel.open("rb") as handle:
        digest = file_digest(handle, "sha256").hexdigest()
        if digest != WHEEL_SHA256:
            raise ValueError(f"FlashInfer PLE wheel SHA-256 mismatch: {wheel}: {digest}")
        with tempfile.TemporaryDirectory(prefix="ple-candidate-") as scratch:
            work = Path(scratch)
            root = work / "source"
            with ZipFile(handle) as archive:
                # Top-level helpers (e.g. _flashinfer_filelock on Windows) are
                # also upstream inputs. Don't manufacture import failures by pruning the wheel.
                archive.extractall(root)
            request, reply = work / "request.json", work / "reply.json"
            request.write_text(
                json.dumps({"metadata": metadata, "ids": [row["id"] for row in rows]}),
                encoding="utf-8",
            )
            # Do not forward another Python installation's DLL search directories.
            windows = Path(os.environ["SystemRoot"])
            path = [Path(sys.executable).parent, windows / "System32", windows]
            if os.environ.get("CUDA_PATH"):
                path.append(Path(os.environ["CUDA_PATH"]) / "bin")
            cc = os.environ.get("CC")
            if cc and Path(cc).is_absolute():
                path.append(Path(cc).parent)
            stripped_audit = os.environ.get("SPARK_EVAL_PLE_AUDIT")
            python_flags = ["-I", "-B"]
            audit_args = []
            if stripped_audit:
                python_flags += ["-X", "utf8", "-X", f"pycache_prefix={work / 'pycache'}"]
                audit_args.append(stripped_audit)
            completed = subprocess.run(
                [
                    sys.executable, *python_flags, str(Path(__file__).resolve()),
                    str(root), str(table), str(request), str(reply), *audit_args,
                ],
                cwd=work,
                env={
                    **os.environ,
                    "PATH": os.pathsep.join(map(str, path)),
                    "XDG_CACHE_HOME": str(work / "cache"),
                    "B12X_DISK_BACKEND": "io_uring",
                },
                capture_output=True,
                encoding="utf-8",
                errors="replace",
            )
            receipt["worker"] = {
                "exit_code": completed.returncode,
                "stdout": completed.stdout,
                "stderr": completed.stderr,
            }
            if completed.returncode != 0 or not reply.is_file():
                receipt.update({
                    "opened_existing_map": False,
                    "rows_returned": 0,
                    "audit": {"passed": False, "closed_table_modules": []},
                    "native_stage": "worker_failed",
                })
                return receipt
            receipt.update(json.loads(reply.read_text(encoding="utf-8")))

    if receipt["rows_returned"]:
        expected = {row["id"]: row for row in rows}
        for candidate in receipt["candidate_rows"]:
            row = expected[candidate["id"]]
            for plane in ("weight", "scale"):
                returned = bytes.fromhex(candidate[plane])
                candidate[f"{plane}_matches_source"] = returned == row[f"source_{plane}"]
                candidate[f"{plane}_matches_map"] = returned == row[f"map_{plane}"]
        if receipt["rows_returned"] == len(rows):
            receipt["all_planes_identical"] = all(
                row[f"{plane}_matches_{against}"]
                for row in receipt["candidate_rows"]
                for plane in ("weight", "scale")
                for against in ("source", "map")
            )
    return receipt


def _run_worker_cli(root: Path, table: Path, request: Path, reply: Path) -> int:
    worker_request = json.loads(request.read_text(encoding="utf-8"))
    worker_report = _worker(root, table, worker_request)
    with reply.open("x", encoding="utf-8") as stream:
        json.dump(worker_report, stream)
    return 0


if __name__ == "__main__":
    root_path, table_path, input_path, output_path = map(Path, sys.argv[1:5])
    if len(sys.argv) == 6:
        adapter_dir = Path(__file__).resolve().parent
        sys.path.insert(0, str(adapter_dir))
        from stripped_check import _audited_worker

        raise SystemExit(_audited_worker(
            adapter_dir.parents[1], Path(sys.argv[5]),
            lambda: _run_worker_cli(root_path, table_path, input_path, output_path),
            lambda: (root_path,),
        ))
    raise SystemExit(_run_worker_cli(root_path, table_path, input_path, output_path))
