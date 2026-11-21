"""Run the pinned b12x CUDA decoder, not a CPU reference or Marlin CSF."""

from collections.abc import Callable
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, distribution
from importlib.util import find_spec, module_from_spec
from pathlib import Path
import sys


COMMIT = "9aa920602276537b27e017a762a71e3437fc7f0d"
SOURCE_SHA256 = "fffca3596dbcf7baebe4629a7209242b6b3d5e34f05e3a59a7730f0b135c92be"
_SOURCE_PATH = "flashinfer/experimental/b12x/_lib/quant/nvfp4_csf.py"
_MODULE_NAME = "b12x._lib.quant.nvfp4_csf"


class CandidateUnavailable(RuntimeError):
    """The pinned production decoder cannot run in this environment."""


def _verified_source(path: Path) -> bytes:
    source = path.read_bytes()
    digest = sha256(source).hexdigest()
    if digest != SOURCE_SHA256:
        raise ValueError(f"FlashInfer CSF source SHA-256 mismatch: {path}: {digest}")
    return source


def load_candidate(
    source: Path | None = None, *, device: str = "cuda"
) -> Callable[[bytes, bytes, int, int], bytes]:
    """Load the codec-0/layout-0 decoder from the FlashInfer 0.7.5 wheel.

    If supplied, ``source`` is a second copy to verify against the same pin.
    b12x's compatibility shim does not initialize the FlashInfer package.
    """
    if source is not None:
        _verified_source(source)
    if device.partition(":")[0] != "cuda":
        raise CandidateUnavailable("FlashInfer b12x NVFP4-CSF has no CPU decoder")

    try:
        release = distribution("flashinfer-python")
    except PackageNotFoundError as exc:
        raise CandidateUnavailable("FlashInfer 0.7.5 wheel is not installed") from exc
    if release.version != "0.7.5":
        raise CandidateUnavailable(f"FlashInfer 0.7.5 required; found {release.version}")
    installed = Path(release.locate_file(_SOURCE_PATH)).resolve()
    verified = _verified_source(installed)

    try:
        import numpy as np
        import torch

        if not torch.cuda.is_available():
            raise CandidateUnavailable("FlashInfer b12x NVFP4-CSF requires CUDA")
        cuda_device = torch.device(device)
        spec = find_spec(_MODULE_NAME)
        if spec is None or spec.origin is None or Path(spec.origin).resolve() != installed:
            raise ValueError("b12x CSF module does not resolve to the verified FlashInfer wheel")
        candidate = module_from_spec(spec)
        previous = sys.modules.get(_MODULE_NAME)
        sys.modules[_MODULE_NAME] = candidate
        try:
            # Execute the bytes we hashed; do not load a cached .pyc.
            exec(compile(verified, str(installed), "exec"), vars(candidate))
        except BaseException:
            if previous is None:
                del sys.modules[_MODULE_NAME]
            else:
                sys.modules[_MODULE_NAME] = previous
            raise
    except ImportError as exc:
        raise CandidateUnavailable(f"FlashInfer b12x CSF dependency unavailable: {exc}") from exc

    def decode(fixed: bytes, exceptions: bytes, rows: int, columns: int) -> bytes:
        with torch.cuda.device(cuda_device):
            batch = candidate.make_nvfp4_csf_batch(
                [np.frombuffer(fixed, dtype=np.uint8)],
                [np.frombuffer(exceptions, dtype=np.uint8)],
                rows=rows,
                columns=columns,
                device=cuda_device,
                codec=0,
                layout=0,
            )
            native = torch.empty((1, rows, columns), dtype=torch.uint8, device=cuda_device)
            other = torch.empty_like(native)
            # Mode 3 expands all experts without reading ids. The pair API
            # requires two disjoint outputs, but can reuse the compressed input.
            ids = torch.empty(1, dtype=torch.int32, device=cuda_device)
            candidate.decode_nvfp4_csf_pair(batch, batch, ids, native, other, mode=3)
            # Invert F8_128x4 storage; bytes are never converted to floats.
            return (
                native.cpu().numpy()
                .reshape(rows // 128, columns // 4, 32, 4, 4)
                .transpose(0, 3, 2, 1, 4)
                .tobytes()
            )

    return decode
