# Ticket 04: NVFP4-CSF format comparison

**Pass — 2026-11-21, RTX Spark N1X (SM 12.1).** All ten selected projections matched byte-for-byte: 1,024,000 logical scale bytes per pass. Two separate CUDA processes each completed two passes. The entire [detail receipt](details.json) and [harness report](report.json) were byte-identical across processes. [File-open audit](trace-result.json): 3,591 successful opens in each process tree, none for the closed Marlin CSF library or cubin. The measured adapter source is `b99a6625ee22e3fad5ca77a703a7615a0d000111`. Raw traces are external (`evidence/04/run-1` and `run-2`); the second trace SHA-256 is `549537dd84a783278bab6ff28c03cb0a927e7c2ee5b0b500acf9aff5bc93c2b1`.

Each projection contains 102,400 scale bytes: down is 2,560 × 40 (20 aligned blocks), gate/up is 640 × 160 (5 blocks). `details.json` identifies each tensor, shard, byte range, fixed/exception geometry, exception count and both decoded scale hashes. This proves the sampled format, not all experts, codecs, layouts or model quality.

This measures the [FlashInfer 0.7.5 b12x CUDA decoder](https://github.com/flashinfer-ai/flashinfer/blob/9aa920602276537b27e017a762a71e3437fc7f0d/flashinfer/experimental/b12x/_lib/quant/nvfp4_csf.py) against the port's `src/recipes/qwen3_8/helpers/csf_codec.py:decode_csf_byte_window`. The oracle's own header credits earlier public b12x work; this is a compatibility check against the shipped port, not evidence of independent invention. No decoder is copied into the serving path. Windows hosts the RTX Spark; the candidate runs on Linux ARM64 via WSLC. This is not the native Windows build/import gate (ticket 07), the stripped-install gate (08), or a Marlin performance test.

## Inputs and method

- [NVIDIA Flash-Next checkpoint](https://huggingface.co/nvidia/Qwen3.8-Flash-Next-FP4-Local/tree/b9ce18a6887e18c089fdea8509a33e63429a3300), snapshot `b9ce18a6887e18c089fdea8509a33e63429a3300`. Read bounded fixed/exception ranges, not weights or the entire model. Expert 0, down/gate/up at layers 0 and 1, down/gate at 2 and 47. The checkpoint has a CSF declaration and tensor geometry, not literal numeric codec/layout tags. The reader admits only the original U8 fixed slabs and sorted little-endian U32 exceptions supported by codec 0/layout 0.
- The candidate receives the original compressed bytes via `make_nvfp4_csf_batch`. Its `decode_nvfp4_csf_pair(..., mode=3)` expands all selected expert rows. The adapter reverses **only** the native F8_128x4 storage permutation to compare logical scale bytes; it does not re-quantize, decode nibbles or use tolerances. The oracle independently expands the same bytes in its normal row-major order. Any unexplained mismatch fails, including a single byte. Both passes must agree on inputs, geometry and outputs.
- Mount only the evaluation harness, the single oracle source, the checkpoint and a new external evidence directory. No port DLL, cubin, wheel, kernel cache or model server is needed. `measure.py` traces successful file opens in the entire worker/JIT process tree (including non-ELF cubins); the harness also inspects process mappings. The allowlisted mounts and clean CUDA compiler cache matter: module enumeration alone cannot see a device module.

## Replay

Use a fresh Linux ARM64 GPU container on the RTX Spark. The base used here was `python:3.12-slim` (`python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b`). Give it exclusive GPU access (`wslc run --gpus all`), not access to another running evaluation. Bind `benchmarks/evaluation` read-only at `/port/benchmarks/evaluation`; mount a directory containing **only** the oracle `csf_codec.py` read-only at `/port/src/recipes/qwen3_8/helpers`. Mount the checkpoint's HF cache repository read-only at `/checkpoint` (including its `blobs` and `snapshots`), and a fresh output directory at `/evidence`. Copy this directory's `measure.py` to `/evidence` before executing. In the container:

```sh
apt-get update && apt-get install -y --no-install-recommends g++ strace binutils
# Copy requirements-linux-arm64.txt from this directory to /evidence first.
pip install --no-deps -r /evidence/requirements-linux-arm64.txt
python /evidence/measure.py /port/benchmarks/evaluation/run.py \
  /checkpoint/snapshots/b9ce18a6887e18c089fdea8509a33e63429a3300 /evidence/run-1
```

Use a new output directory for each execution. Preserve `report.json`, `details.json`, `opens.trace`, `trace-result.json` and `runtime.log`. The measurement is accepted only if the harness passes, all ten comparisons match byte-for-byte twice, and the successful-open trace has no forbidden CSF artifacts. This source-only use of the wheel exercises the production b12x kernel and its dependencies; it does not validate every FlashInfer distribution dependency.
