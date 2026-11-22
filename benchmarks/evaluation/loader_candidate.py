"""Read selected weights through the unmodified FlashInfer bounce loader."""

import atexit
from hashlib import file_digest, sha256
from importlib.util import find_spec
import json
from pathlib import Path
from subprocess import CalledProcessError
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


COMMIT = "9aa920602276537b27e017a762a71e3437fc7f0d"
WHEEL_SHA256 = "f7f3ba5c7e6b437734e9687d59ce6f5258642d5ac17c3ffbda78e290fe650ec3"
_LOADER = Path("flashinfer/experimental/b12x/loader")
# These wheel members match the Git blobs at COMMIT.
_SOURCE_SHA256 = {
    "_checkpoint": "a29ead41938517ba13adcbea8932ee0742fd29769e6043a51ca9ba759ba581ac",
    "_native": "cab6cad0d00db12a9bd9f873f6b84ddbab027910c17c20fc7bde89cd1aaed719",
}


def _verified_wheel(wheel: Path) -> Path:
    with wheel.open("rb") as data:
        digest = file_digest(data, "sha256").hexdigest()
        if digest != WHEEL_SHA256:
            raise ValueError(f"FlashInfer wheel SHA-256 mismatch: {wheel}: {digest}")
        with ZipFile(data) as archive:
            metadata = archive.read("flashinfer/_build_meta.py").decode().splitlines()
            if not {'__version__ = "0.7.5"', f'__git_commit__ = "{COMMIT}"'} <= set(metadata):
                raise ValueError("FlashInfer wheel build metadata does not match the release pin")
            for module, digest in _SOURCE_SHA256.items():
                path = (_LOADER / f"{module}.py").as_posix()
                if sha256(archive.read(path)).hexdigest() != digest:
                    raise ValueError(f"FlashInfer source does not match {COMMIT}: {path}")
            scratch = TemporaryDirectory(prefix="fi-")
            try:
                archive.extractall(scratch.name)
            except BaseException:
                scratch.cleanup()
                raise
    # The dedicated CLI inventories the loaded modules after this adapter returns.
    atexit.register(scratch.cleanup)
    return Path(scratch.name).resolve()


def _error(exc: Exception) -> dict:
    return {"type": type(exc).__name__, "message": str(exc)}


def _failure_stage(stage: str, exc: Exception) -> str:
    message = str(exc)
    if stage == "session":
        if isinstance(exc, CalledProcessError) or message.startswith((
            "b12x.loader needs a C99 compiler",
            "b12x.loader build dependency is missing:",
        )):
            return "native_prerequisite"
        if message.startswith("b12x.loader native build failed:"):
            return "native_build"
        if isinstance(exc, ImportError) or message == "b12x.loader native ABI mismatch":
            return "native_import"
    if stage == "read" and (
        message.startswith("io_uring bounce support is unavailable:")
        or isinstance(exc, AttributeError) and exc.name in {"O_DIRECT", "O_CLOEXEC"}
    ):
        return "read_prerequisite"
    return stage


def candidate_read(model: Path, wheel: Path, selectors: list[dict], *, host_values=False) -> dict:
    """Run once in an isolated CLI process; selectors contain no oracle evidence."""
    rows = []
    result = {"status": "blocked", "rows": rows, "error": None, "stats": None}
    stage = "selection"
    search = None
    try:
        if not selectors or any(row.keys() != {"name", "shard"} for row in selectors):
            raise ValueError("expected a nonempty list of name/shard selectors only")
        selected = {row["name"]: row["shard"] for row in selectors}
        if len(selected) != len(selectors):
            raise ValueError("tensor selectors must be unique by name")
        index = model / "model.safetensors.index.json"
        if not index.is_file():
            raise FileNotFoundError(str(index))

        stage = "source"
        if any(name.partition(".")[0] in {"b12x", "flashinfer"} for name in sys.modules):
            raise ImportError("FlashInfer or b12x was already imported before candidate isolation")
        root = _verified_wheel(wheel)
        search = str(root)
        sys.path.insert(0, search)
        for package in ("b12x", "flashinfer"):
            spec = find_spec(package)
            if spec is None or spec.origin is None or Path(spec.origin).resolve() != root / package / "__init__.py":
                raise ImportError(f"{package} did not resolve to the verified wheel: {spec}")

        stage = "import"
        from b12x.loader import DirectWeightSession
        import torch

        stage = "source"
        checkpoint = root / _LOADER / "_checkpoint.py"
        for module in _SOURCE_SHA256:
            loaded = sys.modules[f"b12x.loader.{module}"]
            if Path(loaded.__file__).resolve() != root / _LOADER / f"{module}.py":
                raise ImportError(f"{loaded.__name__} escaped the verified wheel: {loaded.__file__}")
        if DirectWeightSession.__module__ != "b12x.loader._checkpoint":
            raise ImportError(f"unexpected DirectWeightSession origin: {DirectWeightSession.__module__}")
        result["source"] = {
            "commit": COMMIT, "wheel_sha256": WHEEL_SHA256,
            "checkpoint": str(checkpoint), "checkpoint_sha256": _SOURCE_SHA256["_checkpoint"],
        }

        stage = "cuda"
        torch.cuda.init()
        device = torch.device("cuda", 0)
        stage = "session"
        with DirectWeightSession(read_mode="bounce", device=0) as session:
            try:
                stage = "selection"
                # Bind each name to its requested shard, not merely to any shard
                # in the union that the loader selects from.
                weight_map = json.loads(index.read_text(encoding="utf-8"))["weight_map"]
                for name, shard in selected.items():
                    if weight_map.get(name) != shard:
                        raise ValueError(f"checkpoint index does not assign {name} to {shard}")
                del weight_map
                files = list(dict.fromkeys((model / shard).resolve() for shard in selected.values()))

                stage = "read"
                for name, source in session.weights(
                    files, skip=lambda name: name not in selected, index_path=index,
                    needs_values=(lambda entry: True) if host_values else None,
                ):
                    tensor = source if host_values else session.materialize(source)
                    expected_device = torch.device("cpu") if host_values else device
                    if tensor.device != expected_device:
                        raise RuntimeError(f"{name}: expected {expected_device}, got {tensor.device}")
                    stage = "transfer"
                    cpu = tensor.detach().cpu().contiguous()
                    # Flatten first: a dtype reinterpretation of a 0-D tensor can fail.
                    payload = cpu.view(-1).view(torch.uint8).numpy()
                    rows.append({
                        "name": name, "dtype": str(cpu.dtype), "shape": list(cpu.shape),
                        "nbytes": cpu.nbytes, "sha256": sha256(payload).hexdigest(),
                    })
                    del tensor, cpu, payload
                    stage = "read"
                session.finish()
                if (missing := selected.keys() - {row["name"] for row in rows}):
                    raise ValueError(f"loader did not return selected tensors: {sorted(missing)}")
                stage = "stats"
            finally:
                try:
                    result["stats"] = session.stats(flush=False)
                except Exception as exc:
                    if stage == "stats":
                        raise
                    result["stats_error"] = _error(exc)
            stage = "close"
    except Exception as exc:
        result.update(stage=_failure_stage(stage, exc), error=_error(exc))
    else:
        result.update(status="completed", stage="complete")
    finally:
        if search is not None:
            sys.path.remove(search)
    return result
