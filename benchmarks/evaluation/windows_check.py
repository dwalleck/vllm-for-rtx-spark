"""Native Windows ARM64 import evidence for the installed, pinned FlashInfer wheel."""

from hashlib import file_digest, sha256
from importlib import import_module
from importlib.metadata import distribution
from importlib.util import find_spec
import json
from pathlib import Path
import platform
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
import traceback
from types import FunctionType
from zipfile import ZipFile


_B12X = "flashinfer/experimental/b12x"
_PACKAGES = {"b12x", "flashinfer", "_flashinfer_filelock", "build_backend", "build_utils"}
_PROBES = {
    "b12x": ("b12x", None, None),
    "csf_decoder": ("b12x._lib.quant.nvfp4_csf", "decode_nvfp4_csf_pair", "b12x._lib.quant.nvfp4_csf"),
    "ple_disk_table": ("b12x.sequence.ple_embedding", "DiskTable", "b12x.sequence.ple_embedding._disk"),
    "engram_disk_table": ("b12x.sequence.engram", "DiskTable", "b12x.sequence.engram._disk"),
    "direct_weight_session": ("b12x.loader", "DirectWeightSession", "b12x.loader._checkpoint"),
    "flashinfer_b12x": ("flashinfer.experimental.b12x", None, None),
    "flashinfer": ("flashinfer", None, None),
}


class _PinMismatch(ValueError):
    pass


def _error(exc):
    return {"type": type(exc).__name__, "message": str(exc), "traceback": traceback.format_exc()}


def _site_root():
    root = Path(sysconfig.get_path("purelib")).resolve()
    if sys.prefix == sys.base_prefix or not root.is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError("Use a dedicated Windows ARM64 Python virtual environment")
    return root


def _verify_install(wheel, pin, root, details):
    with wheel.open("rb") as data:
        digest = details["actual_wheel_sha256"] = file_digest(data, "sha256").hexdigest()
        if digest != pin["wheel_sha256"]:
            raise _PinMismatch(f"FlashInfer wheel SHA-256 mismatch: {digest}")
        release = distribution("flashinfer-python")
        if release.version != pin["release"] or Path(release.locate_file("")).resolve() != root:
            raise _PinMismatch(f"FlashInfer {release.version} is not the pinned release installed in {root}")
        with ZipFile(data) as archive:
            members = sorted(name for name in archive.namelist() if name.endswith(".py")
                             and name.partition("/")[0].removesuffix(".py") in _PACKAGES)
            for name in members:
                installed = root / name
                if (installed.resolve() != installed or not installed.is_file()
                        or installed.read_bytes() != archive.read(name)):
                    raise _PinMismatch(f"Installed source differs from wheel member: {name}")
    details.update(installed_site=str(root), verified_python_wheel_members=len(members))
    return members


def _external_site(path):
    parts = {part.casefold() for part in path.parts}
    return bool(parts & {"site-packages", "dist-packages"}) and not path.resolve().is_relative_to(
        Path(sys.prefix).resolve())


def _closed(name):
    return name.casefold().startswith(("mbx_", "libmbx_", "marlin_csf"))


def _snapshot():
    try:
        import psutil

        paths = {Path(mapping.path) for mapping in psutil.Process().memory_maps(grouped=False)}
        images = {path for path in paths if path.suffix.casefold() in {".dll", ".pyd", ".exe", ".so", ".cubin"}
                  or ".so." in path.name.casefold()}
        return {
            "native_images": sorted(map(str, images)),
            "closed_images": sorted(str(path) for path in images if _closed(path.name)),
            "closed_python_modules": sorted(name for name in sys.modules if _closed(name.rsplit(".", 1)[-1])),
            "external_site_images": sorted(str(path) for path in images if _external_site(path)),
        }
    except Exception as exc:
        return {"error": _error(exc)}


def _candidate_module(name):
    return name.partition(".")[0] in _PACKAGES


def _verify_loaded_origins(root, members, origins):
    for name, module in sorted(sys.modules.copy().items()):
        if module is None or not _candidate_module(name):
            continue
        filename = vars(module).get("__file__")
        if filename is not None:
            origin = Path(filename).resolve()
            origins[name] = str(origin)
            if not origin.is_relative_to(root) or origin.relative_to(root).as_posix() not in members:
                raise _PinMismatch(f"Loaded {name} from unverified source: {origin}")
        else:
            paths = [Path(path).resolve() for path in vars(module).get("__path__", ())]
            origins[name] = list(map(str, paths))
            if not paths or any(not path.is_relative_to(root) or not any(
                    member.startswith(path.relative_to(root).as_posix() + "/") for member in members)
                    for path in paths):
                raise _PinMismatch(f"Loaded {name} from an unverified namespace: {paths}")


def _inspect_cuda(report):
    import torch

    report.update(torch=torch.__version__, torch_source=torch.__file__, torch_cuda=torch.version.cuda, gpus=[])
    report["cuda_available"] = torch.cuda.is_available()
    for ordinal in range(torch.cuda.device_count()):
        report["gpus"].append({"ordinal": ordinal, "name": torch.cuda.get_device_name(ordinal),
                               "capability": torch.cuda.get_device_capability(ordinal)})


def _worker(name, manifest, reply):
    audit = {"before": _snapshot()}
    report = {"status": "error", "stage": "isolation", "audit": audit, "module_origins": {}}
    root = None
    members = set()
    try:
        root = _site_root()
        prefixes = [Path(prefix).resolve() for prefix in (sys.prefix, sys.base_prefix)]
        external = report["external_import_paths"] = [
            path for path in sys.path if _external_site(Path(path))
            or not any(Path(path).resolve().is_relative_to(prefix) for prefix in prefixes)
        ]
        if not sys.flags.isolated or external:
            raise RuntimeError("Worker is not isolated from external Python import paths")
        if any(_candidate_module(module) for module in sys.modules):
            raise RuntimeError("FlashInfer wheel modules were imported before the probe")
        members = set(json.loads(manifest.read_text(encoding="utf-8")))
        if name == "cuda_metadata":
            report["stage"] = "cuda_metadata"
            _inspect_cuda(report)
        else:
            package, symbol, definition = _PROBES[name]
            report.update(target=package if symbol is None else f"{package}:{symbol}", stage="entrypoint")
            top = package.partition(".")[0]
            spec = find_spec(top)
            origin = spec.origin if spec is not None else None
            report["entrypoint_origin"] = origin
            if origin is None or Path(origin).resolve() != root / top / "__init__.py":
                raise _PinMismatch(f"{top} entrypoint does not resolve to the verified install: {origin}")
            report["stage"] = "import"
            module = import_module(package)
            if package in {"b12x", "flashinfer.experimental.b12x"} and (
                module is not sys.modules.get("b12x") or Path(module.__file__).resolve() != root / _B12X / "_api.py"
            ):
                raise _PinMismatch(f"{package} did not resolve to the wheel's b12x API")
            if symbol is not None:
                report["stage"] = "resolve_export"
                value = getattr(module, symbol)
                kind = FunctionType if name == "csf_decoder" else type
                report["definition_module"] = getattr(value, "__module__", None)
                if not isinstance(value, kind) or value.__module__ != definition or definition not in sys.modules:
                    raise _PinMismatch(f"Unexpected definition for {package}:{symbol}")
                if name == "csf_decoder" and Path(value.__code__.co_filename).resolve() != (
                    root / _B12X / "_lib/quant/nvfp4_csf.py"
                ):
                    raise _PinMismatch("CSF decoder code does not originate in the verified wheel source")
        report.update(status="ok", stage="completed")
    except Exception as exc:
        report["error"] = _error(exc)
    finally:
        audit["after"] = _snapshot()
        if root is not None and members:
            try:
                _verify_loaded_origins(root, members, report["module_origins"])
            except Exception as exc:
                report["origin_error"] = _error(exc)
        report["passed"] = report["status"] == "ok" and "origin_error" not in report and all(
            not any(s.get(key) for key in ("error", "closed_images", "closed_python_modules", "external_site_images"))
            for s in audit.values())
        reply.write_text(json.dumps(report), encoding="utf-8")


def _launch(name, work, manifest):
    reply = work / f"{name}.json"
    try:
        child = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", "-X", f"pycache_prefix={work / 'pycache'}",
             str(Path(__file__).resolve()), name, str(manifest), str(reply)],
            cwd=work, capture_output=True, timeout=120, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        return {"status": "error", "passed": False, "error": _error(exc),
                "stdout": (exc.stdout or b"").decode("utf-8", errors="replace"),
                "stderr": (exc.stderr or b"").decode("utf-8", errors="replace")}
    except OSError as exc:
        return {"status": "error", "passed": False, "error": _error(exc)}
    try:
        report = json.loads(reply.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        report = {"status": "error", "passed": False, "error": _error(exc)}
    report.update(returncode=child.returncode, stdout=child.stdout.decode("utf-8", errors="replace"),
                  stderr=child.stderr.decode("utf-8", errors="replace"))
    if child.returncode:
        report["passed"] = False
    return report


def _evaluate(wheel, pin, details):
    host = details["host"]
    if (sys.platform != "win32" or host["platform_tag"] != "win-arm64"
            or host["machine"].casefold() not in {"arm64", "aarch64"}):
        return "inconclusive", "windows_platform_required", "Requires native Windows ARM64 Python."
    members = _verify_install(wheel, pin, _site_root(), details)
    with TemporaryDirectory(prefix="flashinfer-import-") as directory:
        work = Path(directory)
        manifest = work / "members.json"
        manifest.write_text(json.dumps(members), encoding="utf-8")
        probes = details["imports"] = {name: _launch(name, work, manifest) for name in _PROBES}
        details["cuda_environment"] = _launch("cuda_metadata", work, manifest)

    attempts = [*probes.values(), details["cuda_environment"]]
    if any(attempt.get(key, {}).get("type") == "_PinMismatch" for attempt in attempts
           for key in ("error", "origin_error")):
        return "fail", "candidate_pin_mismatch", "A worker did not import the pinned wheel source."
    snapshots = [snapshot for attempt in attempts for snapshot in attempt.get("audit", {}).values()]
    if any(s.get("closed_images") or s.get("closed_python_modules") for s in snapshots):
        return "fail", "windows_closed_artifact", "Closed MBX code appeared in a probe's inventory."
    if any(s.get("external_site_images") for s in snapshots):
        return "inconclusive", "windows_external_site_image", "A worker mapped an image from outside the venv."
    failed = [name for name, probe in probes.items() if not probe["passed"]]
    if failed:
        return "inconclusive", "windows_required_import_incomplete", "Required import probes did not pass: " + ", ".join(failed)
    if not details["cuda_environment"]["passed"]:
        return "inconclusive", "windows_environment_incomplete", "CUDA and process inventory evidence is incomplete."
    return "pass", None, None


def run_windows(result, wheel: Path, output: Path):
    """Record import evidence only, without constructing sessions or invoking kernels."""
    from loader_candidate import COMMIT, WHEEL_SHA256

    pin = {"release": "0.7.5", "commit": COMMIT, "wheel_sha256": WHEEL_SHA256}
    if any(pin.get(key) != value for key, value in (result["candidate_version"] or {}).items()):
        result.update(status="fail", failure_reason={"code": "candidate_pin_mismatch",
                      "message": "Requested Windows import pin differs from FlashInfer 0.7.5."})
        return
    result["candidate_version"] = pin
    details = {
        "check": "windows-build", "candidate_version": pin, "wheel": str(wheel),
        "candidate_runtime": "not_run",
        "scope": "Import and public symbol resolution only; no candidate kernel execution, JIT build, "
                 "DiskTable construction, or DirectWeightSession native load attempted.",
        "audit_method": "Python modules and psutil process mappings before and after each isolated probe; "
                        "not a file-open trace or GPU module inventory.",
        "host": {"os": platform.platform(), "machine": platform.machine(), "platform_tag": sysconfig.get_platform(),
                 "python": platform.python_version(), "executable": sys.executable, "venv": sys.prefix},
    }
    try:
        with output.open("xb") as stream:
            try:
                status, code, message = _evaluate(wheel, pin, details)
            except _PinMismatch as exc:
                details["error"] = _error(exc)
                status, code, message = "fail", "candidate_pin_mismatch", str(exc)
            except Exception as exc:
                details["error"] = _error(exc)
                status, code, message = "inconclusive", "windows_execution_incomplete", str(exc)
            reason = {"code": code, "message": message} if code else None
            details.update(status=status, failure_reason=reason)
            payload = (json.dumps(details, indent=2, sort_keys=True) + "\n").encode("utf-8")
            stream.write(payload)
        result.update(status=status, failure_reason=reason,
                      evidence=[{"name": output.name, "sha256": sha256(payload).hexdigest()}])
    except OSError as exc:
        result.update(status="fail", failure_reason={"code": "windows_evidence_unwritable", "message": str(exc)})


if __name__ == "__main__":
    _worker(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
