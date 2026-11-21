# Ticket 05: existing PLE table map

This is a native Windows ARM64 **reader compatibility** check, not a serving benchmark. It does not regenerate the map, load the port, or run the historical DLL as an oracle. The oracle compares bytes from the existing map with independent reads from the [pinned checkpoint](https://huggingface.co/nvidia/Qwen3.8-Flash-Next-FP4-Local/tree/b9ce18a6887e18c089fdea8509a33e63429a3300). A passing oracle or a full-file fingerprint does not imply that the public reader opened the map.

**Result: no-go as a drop-in (2026-11-21).** Both public `DiskTable` symbols imported on Windows ARM64, and public PLE computed the correct storage shapes. Its disk reader did not build: the native Clang invocation reached `fcntl`, `pread`, `O_DIRECT` and other unavailable POSIX interfaces. Neither `DiskTable` nor its underlying reader opened the map; **zero candidate rows** were returned. Independently, reads at the public planner's offsets for rows 1 and 42 gave the wrong bytes on both planes. Porting only the operating-system backend would not fix the format mismatch.

The [measured receipt](result.json) identifies the adapter, checkpoint, wheel, module inventories and per-plane sample hashes. Two independent streaming implementations read all 31,207,772,160 bytes and produced SHA-256 `cdd2cd9923278a0b013b223145c9e6d4ccee210f959c9e1728f8eca57138268a`. The reviewed run used an exported harness-only tree from `30d0c8d2efd277fbcf06d7aaf6ff83214175a801`, a private copy of the native dependencies with no port installed, and an unmodified wheel. Neither process's before/after module snapshots contained a closed table DLL; the worker had no foreign `site-packages` images. This is not a trace of transient loads or the project-wide stripped-install check.

Diagnostic only: existing-file open 77.6 µs, median packed-oracle seek/read 3.7 µs across 13 samples with the OS cache **not flushed**, final checksum 253.03 s. Peak Windows working set: parent 247,537,664 bytes, candidate worker 631,349,248 bytes (separate processes; not additive peak RAM). There is **no public-reader latency or performance result**.

## Storage contract

The headerless map holds 320,001,536 rows in 128 logical shards. Each 4,096-byte page has 42 slots of 96 bytes and 64 bytes of page padding. A slot contains 80 bytes of packed NVFP4 weights, 10 bytes of FP8 E4M3 scales, then 6 bytes of padding. The last page has eight rows. Both planes matched the checkpoint for the original 13 IDs; all 256 source-plane extents were checked against the headers and bounds of seven safetensors files.

FlashInfer's [PLE DiskTable](https://github.com/flashinfer-ai/flashinfer/blob/9aa920602276537b27e017a762a71e3437fc7f0d/flashinfer/experimental/b12x/sequence/ple_embedding/_disk.py) supports these element formats. Its [native row planner](https://github.com/flashinfer-ai/flashinfer/blob/9aa920602276537b27e017a762a71e3437fc7f0d/flashinfer/experimental/b12x/loader/_row_plan.h) supports one base offset per shard per plane and advances by **plane width**, not by packed row or page stride. Both bases can reference the same file; no choice of two bases for shard 0 gives both row 0 and row 1 the right addresses.

| Row ID | Actual weight / scale byte offsets | Public offsets with row 0 anchored |
|---:|---:|---:|
| 0 | 0 / 80 | 0 / 80 |
| 1 | 96 / 176 | 80 / 90 |
| 42 | 4,096 / 4,176 | 3,360 / 500 |

The separate [Engram DiskTable](https://github.com/flashinfer-ai/flashinfer/blob/9aa920602276537b27e017a762a71e3437fc7f0d/flashinfer/experimental/b12x/sequence/engram/_disk.py) expects 256-byte E4M3 weights and 8-byte E8M0 scales, also planar. A custom stride-aware reader, repacking, or 640,003,072 individual plane registrations for one-row pseudo-shards is **not** the tested 128-shard drop-in. None was attempted.

## Reproduce

Use native ARM64 PowerShell 7.4+, uv and CPython 3.13. From a checkout containing this harness, prepare a new directory **outside** the port and its installed runtime. Only the evaluation Python sources belong on the module search path. The checkpoint and existing map are read-only inputs. Serialize the run with other GPU workloads and full-table scans.

```powershell
$Work = Read-Host 'New external work directory'
New-Item -ItemType Directory $Work -ErrorAction Stop | Out-Null
$Model = Read-Host 'Absolute path to the pinned local Flash-Next checkpoint'
$Map = Join-Path $env:LOCALAPPDATA 'vllm-rtx-spark/ple-nvme/map-9745478ddb83'
$Requirements = (Resolve-Path .scratch/open-source-replacement-evaluation/ple/requirements-win-arm64.txt).Path
New-Item -ItemType Directory (Join-Path $Work 'harness') | Out-Null
Copy-Item benchmarks/evaluation/*.py (Join-Path $Work 'harness')
Push-Location $Work
try {
    uv venv --python 3.13.18 measure
    $Py = (Resolve-Path measure/Scripts/python.exe).Path
    uv pip install --python $Py --link-mode copy --index-strategy unsafe-best-match -r $Requirements
    if ($LASTEXITCODE) { throw 'Native measurement environment unavailable' }
    $Release = Invoke-RestMethod 'https://pypi.org/pypi/flashinfer-python/0.7.5/json'
    $Wheel = $Release.urls | Where-Object filename -eq 'flashinfer_python-0.7.5-py3-none-any.whl'
    Invoke-WebRequest $Wheel.url -OutFile $Wheel.filename
    $env:CC = 'C:/msys64/clangarm64/bin/clang.exe'  # Installed native Clang; adjust for your host.
    $env:CUDA_HOME = $env:CUDA_PATH               # Existing native CUDA toolkit, not /usr/local/cuda.
    & $Py -E -s -B harness/run.py --check ple --ple-model $Model --ple-map $Map --ple-wheel $Wheel.filename --ple-evidence details.json > report.json
    $LASTEXITCODE  # 0 pass; 1 compatibility failure; 3 incomplete measurement
} finally { Pop-Location }
```

Preserve both JSON files. The harness checks the wheel digest before executing it and refuses to overwrite the detail receipt. Use a new directory for a repeat. Full-map SHA-256 identifies every byte **including padding**; it is not a checksum of a flat concatenation of checkpoint tensors, nor a publisher-supplied integrity signature. Exact sample IDs and per-plane SHA-256s are recorded independently of the public candidate.

Use physical copies as shown: Windows may report an alternate hardlink's pathname for a mapped DLL. The worker intentionally treats an image attributed to a different `site-packages` as inconclusive rather than claiming clean provenance. Pre-construction/import errors are not, by themselves, evidence that a reader rejected particular map bytes. The raw receipt preserves the native stage and exception separately from the per-shard layout verdict.
