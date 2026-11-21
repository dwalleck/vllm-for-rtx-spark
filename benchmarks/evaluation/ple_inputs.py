"""Inspect the existing NVFP4 PLE map and its checkpoint rows with bounded reads."""

import json
import os
import struct
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns
from typing import BinaryIO

_TENSOR_PREFIX = "model.language_model.layers.1.ple.ple_embedding.ngram_embedding"
_INDEX_SHA256 = "5fa166bbb1cf25adda455117563efa72a2072272001f459eedece131ffc913e1"
_SHARD_COUNT = 128
_ROWS_PER_SHARD = 2_500_012
_TOTAL_ROWS = _SHARD_COUNT * _ROWS_PER_SHARD
_WEIGHT_WIDTH = 80
_SCALE_WIDTH = 10
_SCALE_OFFSET = _WEIGHT_WIDTH
_ROW_STRIDE = 96
_PAGE_BYTES = 4096
_ROWS_PER_PAGE = _PAGE_BYTES // _ROW_STRIDE
_MIB = 1024 * 1024

# Expanded in the original order from the historical verifier's `ids` list.
# Neither the verifier (which loads a DLL) nor its local manifest is required.
_HISTORICAL_IDS = (
    0, 1, 41, 42, 43, 2_500_011, 2_500_012, 2_500_013, 320_001_535,
    12_345_678, 98_765_432, 200_000_000, 319_999_999,
)


def _read_exact(source: BinaryIO, size: int) -> bytes:
    data = source.read(size)
    if len(data) != size:
        raise EOFError(f"{source.name}: short read ({len(data)} of {size} bytes)")
    return data


def _read_at(source: BinaryIO, offset: int, size: int) -> bytes:
    source.seek(offset)
    return _read_exact(source, size)


def _metadata_bytes(path: Path, limit: int) -> bytes:
    with path.open("rb", buffering=0) as source:
        size = os.fstat(source.fileno()).st_size
        if not 2 <= size <= limit:
            raise ValueError(f"{path}: invalid or excessive metadata size")
        return _read_exact(source, size)


def _unique_object(pairs: list) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key in safetensors header")
    return result


def _shard_header(source: BinaryIO) -> tuple[dict, dict]:
    file_bytes = os.fstat(source.fileno()).st_size
    size, = struct.unpack("<Q", _read_exact(source, 8))
    if not 2 <= size <= min(16 * _MIB, file_bytes - 8):
        raise ValueError(f"{source.name}: invalid or excessive safetensors header size")
    raw = _read_exact(source, size)
    if not raw.startswith(b"{"):
        raise ValueError(f"{source.name}: safetensors header must be a JSON object")
    header = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    data_offset = 8 + size
    ranges = []
    for name, tensor in header.items():
        if name == "__metadata__":
            continue
        offsets = tensor.get("data_offsets") if isinstance(tensor, dict) else None
        if (not isinstance(offsets, list) or len(offsets) != 2
                or any(type(offset) is not int for offset in offsets)
                or not 0 <= offsets[0] <= offsets[1] <= file_bytes - data_offset):
            raise ValueError(f"{source.name}: invalid data offsets for {name}")
        ranges.append(offsets)
    # Include unrelated tensors in the range check so a PLE extent cannot alias
    # another tensor's bytes. No tensor payload is needed for this check.
    cursor = 0
    for start, end in sorted(ranges):
        if start != cursor:
            raise ValueError(f"{source.name}: overlapping or incomplete tensor ranges")
        cursor = end
    if cursor != file_bytes - data_offset:
        raise ValueError(f"{source.name}: tensor ranges do not cover the payload")
    return header, dict(file_bytes=file_bytes, header_bytes=size, data_offset=data_offset,
                        header_sha256=sha256(raw).hexdigest())


def _shard_path(model: Path, file: str) -> Path:
    relative = Path(file)
    if relative.anchor or ".." in relative.parts or relative.suffix != ".safetensors":
        raise ValueError(f"{file}: expected a relative safetensors shard path")
    path = (model / relative).resolve(strict=True)
    # HF snapshot files can be symlinks to a direct child of the sibling blobs/.
    hf_blob = model.parent.name == "snapshots" and path.parent == model.parent.parent / "blobs"
    if not (path.is_relative_to(model) or hf_blob):
        raise ValueError(f"{file}: tensor path escapes the checkpoint")
    return path


def _checkpoint(model: Path, stack: ExitStack) -> tuple[dict, dict[str, BinaryIO]]:
    raw = _metadata_bytes(model / "config.json", _MIB)
    config_sha = sha256(raw).hexdigest()
    config = json.loads(raw)
    text = config["text_config"]
    quant = config["quantization_config"]["quantized_layers"][_TENSOR_PREFIX]
    if (text["split_ngram_parts"] != _SHARD_COUNT or text["ple_embedding_dtype"] != "nvfp4"
            or quant["quant_algo"] != "NVFP4" or quant["group_size"] != 16):
        raise ValueError("checkpoint config does not describe the historical NVFP4 PLE table")

    raw = _metadata_bytes(model / "model.safetensors.index.json", 64 * _MIB)
    index_sha = sha256(raw).hexdigest()
    if index_sha != _INDEX_SHA256:
        raise ValueError("checkpoint index differs from the pinned PLE evaluation input")
    prefix = _TENSOR_PREFIX + ".shard_"
    index = {name: file for name, file in json.loads(raw)["weight_map"].items()
             if name.startswith(prefix)}
    del raw

    shards = []
    by_file = {}
    for shard in range(_SHARD_COUNT):
        first_row = shard * _ROWS_PER_SHARD
        shards.append(dict(id=shard, first_row=first_row, end_row_exclusive=first_row + _ROWS_PER_SHARD))
        for plane, dtype, width in (("weight", "U8", _WEIGHT_WIDTH), ("weight_scale", "F8_E4M3", _SCALE_WIDTH)):
            name = f"{prefix}{shard}.{plane}"
            if name not in index:
                raise ValueError(f"missing checkpoint tensor: {name}")
            by_file.setdefault(index.pop(name), []).append((shard, plane, name, dtype, width))
    if index:
        raise ValueError(f"unexpected indexed PLE tensors: {sorted(index)}")

    files = {}
    file_metadata = []
    for file, planes in sorted(by_file.items()):
        source = stack.enter_context(_shard_path(model, file).open("rb", buffering=0))
        files[file] = source
        header, extent = _shard_header(source)
        file_metadata.append(dict(path=file, **extent))
        for shard, plane, name, dtype, width in planes:
            tensor = header.get(name)
            if tensor is None:
                raise ValueError(f"{file}: missing {name} in shard header")
            shape = tensor.get("shape")
            if (tensor.get("dtype") != dtype or not isinstance(shape, list)
                    or any(type(dim) is not int for dim in shape) or shape != [_ROWS_PER_SHARD, width]):
                raise ValueError(f"{file}: unexpected dtype or shape for {name}")
            start, end = tensor["data_offsets"]
            if end - start != _ROWS_PER_SHARD * width:
                raise ValueError(f"{file}: tensor extent does not match shape for {name}")
            shards[shard][plane] = dict(name=name, file=file, dtype=dtype, shape=shape,
                                        data_offsets=[start, end], byte_offset=extent["data_offset"] + start,
                                        byte_length=end - start)
        del header
    return dict(checkpoint_index_sha256=index_sha, checkpoint_config_sha256=config_sha,
                public_geometry=dict(vocab_size=text["vocab_size"], eos_token_id=text["eos_token_id"],
                                     max_order=text["ngram_size"], heads_per_order=text["heads_per_ngram"],
                                     embedding_dim=text["ple_embed_dim"], base_table_size=text["ngram_vocab_size_base"],
                                     table_alignment=text["make_ngram_vocab_size_divisible_by"]),
                checkpoint_files=file_metadata, shards=shards,
                quantization=dict(algorithm="NVFP4", group_size=16, head_dim=2 * _WEIGHT_WIDTH)), files


def _source_row(files: dict[str, BinaryIO], plane: dict, local_id: int) -> bytes:
    width = plane["shape"][1]  # both checkpoint dtypes use one byte per stored element
    return _read_at(files[plane["file"]], plane["byte_offset"] + local_id * width, width)


def inspect_inputs(model: Path, table: Path) -> tuple[dict, list[dict]]:
    """Return validated geometry and independent, undecoded map/checkpoint samples.

    Both input sets must stay immutable during the evaluation. Only bounded
    metadata and the sampled rows/padding are read, never a full tensor or map.
    """
    last_page, last_slot = divmod(_TOTAL_ROWS - 1, _ROWS_PER_PAGE)
    last_page_rows = last_slot + 1
    file_bytes = (last_page + 1) * _PAGE_BYTES
    slot_padding = _ROW_STRIDE - _WEIGHT_WIDTH - _SCALE_WIDTH
    page_payload = _ROWS_PER_PAGE * _ROW_STRIDE
    last_page_payload = last_page_rows * _ROW_STRIDE

    with ExitStack() as stack:
        source = stack.enter_context(table.open("rb", buffering=0))
        if os.fstat(source.fileno()).st_size != file_bytes:
            raise ValueError(f"{table}: expected a headerless map of exactly {file_bytes} bytes")
        checkpoint, files = _checkpoint(model.resolve(strict=True), stack)
        if any(_read_at(source, last_page * _PAGE_BYTES + last_page_payload, _PAGE_BYTES - last_page_payload)):
            raise ValueError(f"{table}: nonzero padding after the last row slot")

        rows = []
        padding_pages = {last_page}
        for row_id in _HISTORICAL_IDS:
            shard, local_id = divmod(row_id, _ROWS_PER_SHARD)
            page, slot = divmod(row_id, _ROWS_PER_PAGE)
            start = perf_counter_ns()
            data = _read_at(source, page * _PAGE_BYTES + slot * _ROW_STRIDE, _ROW_STRIDE)
            map_read_ns = perf_counter_ns() - start
            if any(data[_SCALE_OFFSET + _SCALE_WIDTH:]):
                raise ValueError(f"{table}: nonzero slot padding for row {row_id}")
            if page not in padding_pages:
                if any(_read_at(source, page * _PAGE_BYTES + page_payload, _PAGE_BYTES - page_payload)):
                    raise ValueError(f"{table}: nonzero padding for page {page}")
                padding_pages.add(page)

            planes = checkpoint["shards"][shard]
            start = perf_counter_ns()
            source_weight = _source_row(files, planes["weight"], local_id)
            source_scale = _source_row(files, planes["weight_scale"], local_id)
            source_read_ns = perf_counter_ns() - start
            rows.append(dict(id=row_id, shard=shard, map_weight=data[:_WEIGHT_WIDTH],
                             map_scale=data[_SCALE_OFFSET:_SCALE_OFFSET + _SCALE_WIDTH],
                             source_weight=source_weight, source_scale=source_scale,
                             map_read_ns=map_read_ns, source_read_ns=source_read_ns))

    metadata = dict(
        header_bytes=0, data_offset=0, file_bytes=file_bytes,
        page_bytes=_PAGE_BYTES, page_count=last_page + 1, rows_per_page=_ROWS_PER_PAGE,
        last_page_rows=last_page_rows, row_stride=_ROW_STRIDE,
        slot_padding_bytes=slot_padding, page_padding_bytes=_PAGE_BYTES - page_payload,
        last_page_padding_bytes=_PAGE_BYTES - last_page_payload, padding_pages_sampled=len(padding_pages),
        weight_offset=0, weight_width=_WEIGHT_WIDTH, scale_offset=_SCALE_OFFSET, scale_width=_SCALE_WIDTH,
        shard_count=_SHARD_COUNT, rows_per_shard=_ROWS_PER_SHARD, total_rows=_TOTAL_ROWS,
        historical_sample=dict(
            ids=list(_HISTORICAL_IDS),
            script=".build/mbx-loader/ple_validate_existing.py",
            script_sha256="c1bd2ccc18934e148898ae3bb6acf655d58ac476200a8f341c0624f0dc662a5e",
            manifest=".build/ple-map/manifest.json",
            manifest_sha256="4cb0d7f720e5c5f830a1de014e34f098da2b4669889de072445a10d7d3a57f7d",
        ),
        **checkpoint,
    )
    return metadata, rows
