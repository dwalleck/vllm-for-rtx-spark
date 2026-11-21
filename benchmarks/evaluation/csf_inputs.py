"""Read the ten historical expert-0 CSF projections without mapping their shards."""

import json
import os
import struct
from collections.abc import Iterator
from math import prod
from pathlib import Path
from typing import BinaryIO

_SELECTION = (
    (0, "down"), (0, "gate"), (0, "up"),
    (1, "down"), (1, "gate"), (1, "up"),
    (2, "down"), (2, "gate"),
    (47, "down"), (47, "gate"),
)
_SUFFIXES = (".weight", ".weight_scale.nvfp4_csf_fixed", ".weight_scale.nvfp4_csf_exceptions")
_QUANTIZATION = {"quant_algo": "NVFP4", "group_size": 16, "weight_scale_encoding": "csf"}
_ITEM_BYTES = {"U8": 1, "U32": 4}
_MIB = 1024 * 1024
_SLAB_ROWS = 16
_ROW_ALIGNMENT = 128
_POSITION_BITS = 24


def _read_exact(source: BinaryIO, size: int) -> bytes:
    data = source.read(size)
    if len(data) != size:
        raise EOFError(f"{source.name}: truncated checkpoint data")
    return data


def _read_json(path: Path, limit: int) -> dict:
    with path.open("rb") as source:
        size = os.fstat(source.fileno()).st_size
        if not 2 <= size <= limit:
            raise ValueError(f"{path}: invalid or excessive metadata size")
        return json.loads(_read_exact(source, size))


def _tensor_ranges(model: Path, names: Iterator[str]) -> dict[str, dict]:
    index = _read_json(model / "model.safetensors.index.json", 64 * _MIB)["weight_map"]
    by_shard = {}
    for name in names:
        by_shard.setdefault(index[name], []).append(name)
    del index

    tensors = {}
    for shard, selected in by_shard.items():
        relative = Path(shard)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"{shard}: expected a relative shard path")
        path = (model / relative).resolve()
        # Standard HF snapshots link each file to a direct child of the
        # sibling blobs/ directory. Flat checkpoint exports need no exception.
        hf_blob = (model.parent.name == "snapshots"
                   and path.parent == model.parent.parent / "blobs")
        if not (path.is_relative_to(model) or hf_blob):
            raise ValueError(f"{shard}: tensor path escapes the checkpoint")
        with path.open("rb", buffering=0) as source:
            file_size = os.fstat(source.fileno()).st_size
            header_size, = struct.unpack("<Q", _read_exact(source, 8))
            if not 2 <= header_size <= min(16 * _MIB, file_size - 8):
                raise ValueError(f"{shard}: invalid or excessive safetensors header size")
            header = json.loads(_read_exact(source, header_size))
        data_base = 8 + header_size
        for name in selected:
            tensor = header[name]
            dtype, shape, offsets = (tensor[key] for key in ("dtype", "shape", "data_offsets"))
            if dtype not in _ITEM_BYTES or not isinstance(shape, list) or any(
                type(dim) is not int or dim < 0 for dim in shape
            ):
                raise ValueError(f"{name}: invalid original tensor dtype or shape")
            if not isinstance(offsets, list) or len(offsets) != 2 or any(
                type(offset) is not int for offset in offsets
            ):
                raise ValueError(f"{name}: malformed tensor offsets")
            start, end = offsets
            if not 0 <= start <= end <= file_size - data_base or end - start != prod(shape) * _ITEM_BYTES[dtype]:
                raise ValueError(f"{name}: tensor extent does not match its shape or shard")
            tensors[name] = dict(name=name, shard=shard, dtype=dtype, shape=shape,
                                 data_offsets=offsets, byte_offset=data_base + start, byte_length=end - start)
        del header
    return tensors


def _read_payload(model: Path, tensor: dict) -> bytes:
    if tensor["byte_length"] > _MIB:
        raise ValueError(f"{tensor['name']}: compressed tensor exceeds the one-MiB read budget")
    with (model / tensor["shard"]).open("rb", buffering=0) as source:
        source.seek(tensor["byte_offset"])
        return _read_exact(source, tensor["byte_length"])


def projections(model: Path) -> Iterator[dict]:
    """Yield unmodified checkpoint streams and their validated geometry."""
    model = model.resolve()
    config = _read_json(model / "config.json", _MIB)
    quantization = config["quantization_config"]
    if quantization.get("quant_method") != "modelopt":
        raise ValueError("Expected original ModelOpt NVFP4-CSF checkpoint metadata")
    text = config["text_config"]
    hidden, intermediate = text["hidden_size"], text["moe_intermediate_size"]
    selections = [
        (layer, role, f"model.language_model.layers.{layer}.mlp.experts")
        for layer, role in _SELECTION
    ]
    names = [(layer, role, group, f"{group}.0.{role}_proj") for layer, role, group in selections]
    tensors = _tensor_ranges(model, (name + suffix for _, _, _, name in names for suffix in _SUFFIXES))

    for layer, role, group, name in names:
        quant = quantization["quantized_layers"][group]
        if quant != _QUANTIZATION:
            raise ValueError(f"{group}: expected the original NVFP4-CSF group-size-16 declaration")
        weight, fixed_info, exceptions_info = (tensors[name + suffix] for suffix in _SUFFIXES)
        if weight["dtype"] != "U8" or len(weight["shape"]) != 2:
            raise ValueError(f"{name}: expected a packed U8 weight matrix")
        rows, packed_columns = weight["shape"]
        input_width = 2 * packed_columns  # Two FP4 weights per byte.
        expected = (hidden, intermediate) if role == "down" else (intermediate, hidden)
        columns, remainder = divmod(input_width, quant["group_size"])
        if ((rows, input_width) != expected or rows <= 0 or rows % _ROW_ALIGNMENT
                or remainder or columns <= 0 or columns % 4 or rows * columns > 1 << _POSITION_BITS):
            raise ValueError(f"{name}: packed weight does not have aligned codec-0 scale geometry")
        slab_bytes = _SLAB_ROWS * (1 + columns // 2)
        if fixed_info["dtype"] != "U8" or fixed_info["shape"] != [rows // _SLAB_ROWS, slab_bytes]:
            raise ValueError(f"{name}: expected the original 16-row fixed slabs")
        exception_shape = exceptions_info["shape"]
        if exceptions_info["dtype"] != "U32" or len(exception_shape) != 1 or exception_shape[0] > rows * columns:
            raise ValueError(f"{name}: expected one vector of U32 exception words")

        # There are no numeric IDs in the index or header. Admit the original
        # codec/layout only after checking the declaration, geometry and streams.
        fixed = _read_payload(model, fixed_info)
        exceptions = _read_payload(model, exceptions_info)
        if any(max(fixed[start:start + _SLAB_ROWS]) > 240 for start in range(0, len(fixed), slab_bytes)):
            raise ValueError(f"{name}: a base byte plus a nibble can overflow codec-0")
        previous = -1
        for word, in struct.iter_unpack("<I", exceptions):
            position = word & ((1 << _POSITION_BITS) - 1)
            if not previous < position < rows * columns:
                raise ValueError(f"{name}: exception positions must be sorted, unique and in range")
            previous = position

        yield dict(
            name=name, layer=layer, rows=rows, columns=columns, codec=0, layout=0,
            fixed=fixed, exceptions=exceptions,
            geometry=dict(row_alignment=_ROW_ALIGNMENT, row_blocks=rows // _ROW_ALIGNMENT,
                          slab_rows=_SLAB_ROWS, slab_bytes=slab_bytes, exception_count=exception_shape[0]),
            provenance=dict(expert=0, projection=role, quantization_layer=group, quantization=quant,
                            weight=weight, fixed=fixed_info, exceptions=exceptions_info),
        )
