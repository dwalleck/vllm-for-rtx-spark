"""Whole-tensor oracle for NVIDIA Flash-Next FP4 Local revision b9ce18a6887e18c089fdea8509a33e63429a3300.

Compare original stored bytes, not dequantized weights or reconstructed CSF
scales. The registered Windows port reader is used without activating vLLM.
"""

from hashlib import sha256
from pathlib import Path
import sys
from types import ModuleType
from uuid import uuid4


_MAX_TENSOR_BYTES = 1024 * 1024  # The shipped read_tensor ceiling.
_INDEX_SIZE = 47_280_974
_INDEX_SHA256 = "5fa166bbb1cf25adda455117563efa72a2072272001f459eedece131ffc913e1"
_CONFIG_SHA256 = "b50dbc52a0c83b0cd2a44a372c1fb6b5e0e6827d22f2611c97d4d030f92f6b28"

# Registered qwen3_8 helpers from port snapshot 39953840fc8d4ff751996cf4a99882089e600d70.
# These exact bytes also match the shipped baseline wheel's qwen3_8 helper entries.
_SOURCES = (
    ("csf_codec.py", 3_622, "926ae2b070a377e8b85254f8dba22eed5dd6ff0374665f07383e8ed01a2bf31e"),
    ("raw_reader.py", 9_796, "c2e94b1549f2ce691774110e6650f957d8d9bd2780be03942a75f541aa28ef7b"),
)

# Index-relative shard, header byte length, then (whole tensor name, safetensors
# dtype, shape, absolute file offset), measured from the real index and headers.
_SELECTION = (
    ("tensors/model-00001-of-00021.safetensors", 1_141_056, (
        # Early language attention: FP8 weight and U8 block scales.
        ("model.language_model.layers.0.linear_attn.in_proj_a.weight",
         "F8_E4M3", (48, 2560), 2_394_544),
        ("model.language_model.layers.0.linear_attn.in_proj_a.weight_scale",
         "U8", (48, 80), 2_862_057_904),
    )),
    ("tensors/model-00002-of-00021.safetensors", 3_291_072, (
        # Late expert: packed FP4 weight and fixed CSF bytes beyond 4 GiB,
        # the separate U32 exception words, and a rank-zero FP32 global scale.
        ("model.language_model.layers.47.mlp.experts.0.down_proj.weight",
         "U8", (2560, 320), 4_500_704_416),
        ("model.language_model.layers.47.mlp.experts.0.down_proj.weight_scale.nvfp4_csf_fixed",
         "U8", (160, 336), 4_501_523_616),
        ("model.language_model.layers.47.mlp.experts.0.down_proj.weight_scale.nvfp4_csf_exceptions",
         "U32", (331,), 9_885_244),
        ("model.language_model.layers.47.mlp.experts.0.down_proj.weight_scale_2",
         "F32", (), 3_311_684),
    )),
    ("tensors/model-00015-of-00021.safetensors", 9_747_992, (
        # Native BF16 weight mid-model and a visual FP8 scale plane.
        ("model.language_model.layers.23.attn_hyper_connection.block_inject_weight.weight",
         "BF16", (4, 10240), 1_829_415_128),
        ("model.visual.blocks.0.mlp.linear_fc1.weight_scale",
         "F8_E4M3", (4304, 72), 3_341_513_544),
    )),
)
_TORCH_DTYPES = {
    "U8": "torch.uint8",
    "U32": "torch.uint32",
    "F32": "torch.float32",
    "F8_E4M3": "torch.float8_e4m3fn",
    "BF16": "torch.bfloat16",
}


def _pinned_bytes(path: Path, size: int, digest: str) -> bytes:
    with path.open("rb") as source:
        data = source.read(size + 1)
    if len(data) != size or sha256(data).hexdigest() != digest:
        raise ValueError(f"{path}: differs from the pinned file")
    return data


def _validate_index(path: Path) -> None:
    # The reader itself parses the index; avoid holding a second full copy.
    remaining = _INDEX_SIZE
    digest = sha256()
    with path.open("rb") as source:
        while remaining:
            chunk = source.read(min(remaining, 1024 * 1024))
            if not chunk:
                break
            digest.update(chunk)
            remaining -= len(chunk)
        if remaining or source.read(1) or digest.hexdigest() != _INDEX_SHA256:
            raise ValueError(f"{path}: differs from the pinned Flash-Next checkpoint index")


def _load_reader(helpers: Path):
    sources = [(helpers / name, _pinned_bytes(helpers / name, size, digest))
               for name, size, digest in _SOURCES]
    package = f"_spark_loader_oracle_{uuid4().hex}"
    namespace = ModuleType(package)
    namespace.__path__ = []  # Allow only the preloaded, verified relative sibling.
    modules = {package: namespace}
    try:
        sys.modules[package] = namespace
        for path, data in sources:
            name = f"{package}.{path.stem}"
            module = modules[name] = ModuleType(name)
            module.__file__ = str(path)
            module.__package__ = package
            sys.modules[name] = module
            # Execute the checked bytes, not a second file read or cached bytecode.
            exec(compile(data, str(path), "exec"), module.__dict__)
        return modules[f"{package}.raw_reader"].CSFCheckpoint
    finally:
        for name in modules:
            del sys.modules[name]


def _validated_selection(checkpoint):
    if len(checkpoint.index) != 375_487:
        raise ValueError("Unexpected Flash-Next checkpoint tensor count")
    for shard, header_size, tensors in _SELECTION:
        for name, *_ in tensors:
            if checkpoint.index.get(name) != shard:
                raise ValueError(f"{name}: not indexed in pinned shard {shard}")
        # Check the length prefix before the unchanged reader parses this header.
        path = checkpoint.path(tensors[0][0])
        with path.open("rb") as source:
            if source.read(8) != header_size.to_bytes(8, "little"):
                raise ValueError(f"{shard}: differs from the pinned shard header length")
        for name, dtype, shape, offset in tensors:
            metadata = checkpoint.metadata(name)
            if (metadata["dtype"], metadata["shape"], metadata["byte_offset"]) != (dtype, shape, offset):
                raise ValueError(f"{name}: differs from the pinned tensor geometry in {shard}")
            nbytes = metadata["byte_length"]
            if not 0 < nbytes <= _MAX_TENSOR_BYTES:
                raise ValueError(f"{name}: expected a nonempty whole tensor of at most one MiB")
            yield name, shard, _TORCH_DTYPES[dtype], shape, nbytes, offset


def oracle_rows(model: Path, helpers: Path) -> list[dict]:
    """Hash selected CPU tensors in order, using only the pinned local inputs.

    Pass the registered recipe's helpers directory (containing raw_reader.py
    and its csf_codec.py sibling). The checkpoint must remain immutable while
    the shipped reader reopens its verified metadata; only three shard headers
    and the selected whole tensors are read. Source files must match exactly.
    """
    _validate_index(model / "model.safetensors.index.json")
    _pinned_bytes(model / "config.json", 75_217, _CONFIG_SHA256)
    reader = _load_reader(helpers)
    import torch

    rows = []
    with reader(model) as checkpoint:
        for name, shard, dtype, shape, nbytes, offset in _validated_selection(checkpoint):
            tensor = checkpoint.read_tensor(name, max_bytes=nbytes)
            if (str(tensor.dtype), tuple(tensor.shape), tensor.nbytes) != (dtype, shape, nbytes):
                raise ValueError(f"{name}: shipped reader returned different dtype, shape or byte count")
            if tensor.device.type != "cpu" or not tensor.is_contiguous():
                raise ValueError(f"{name}: shipped reader must return a dense CPU tensor")
            # Reinterpret storage, without float conversion or an extra bytes copy.
            digest = sha256(tensor.view(-1).view(torch.uint8).numpy()).hexdigest()
            rows.append(dict(name=name, shard=shard, dtype=dtype, shape=list(shape),
                             nbytes=nbytes, sha256=digest, byte_offset=offset))
    return rows
