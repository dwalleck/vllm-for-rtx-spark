# Ticket 06: exact checkpoint read-through

**No-go as a native Windows ARM64 drop-in, FlashInfer 0.7.5.** The [measured receipt](result.json) separates three executions from source `0b338971afa67bac75f0146b4d0441821912ba65`. Each used the same pinned wheel and eight whole checkpoint tensors (1,392,816 bytes total). These cover language layers 0, 23, 47 and a visual projection, five storage dtypes, three shards, a scalar and offsets above 4 GiB.

| Platform and destination | Matching public tensors | Observed result |
|---|---:|---|
| Native Windows ARM64, CUDA | 0/8 returned | CUDA initialized; Clang could not compile the public C transport (`fcntl`, `F_GETFL`, `O_DIRECT`, `pread`). No working Windows fallback or tensor mismatch observed. |
| WSLC Linux ARM64, CUDA bounce | 0/8 returned | Build with liburing 2.9 failed: `_storage.c` includes `_batch.c` (and hence `_bounce.c`) **before** `_direct.c` defines `IO_ALIGNMENT` and `validate_direct_range`. It did not reach a payload read. No patch applied. |
| WSLC Linux ARM64, explicit CPU values | 8/8 | Unmodified generic direct reader, without optional liburing, opened all three shards using `O_DIRECT`. Names, shapes, dtypes, lengths and SHA-256 matched. No CUDA weights were materialized. |

The CPU control reported 1,392,816 explicit-value bytes and zero CUDA payload bytes, transformed bytes or loaded CUDA tensors. Its process-tree trace recorded 20,606 successful opens, none at a known closed-module or MBXC cache path. The compile cache was fresh and separate from the checkpoint. All three process module inventories were clear of the closed loader and five known closed Cython names. This proves the observed public CPU reads did not require the weight cache; it does not make the blocked Windows path a success.

The shipped profile selects `mbx`, but the Windows facade accepts only `MBX_LOADER_PREPARE=0` ([loader_core.py](../../../src/recipes/qwen3_8/helpers/loader_core.py)). The historical closed recipe used an empty activation tag and mode 0; the MBXC q4 preparation/cache path is not a required transform. The reference for this ticket is the shipped `raw_reader.CSFCheckpoint.read_tensor`, not a surrogate safetensors reader or a CUDA re-encoding.

The candidate is FlashInfer 0.7.5's [public DirectWeightSession](https://github.com/flashinfer-ai/flashinfer/blob/9aa920602276537b27e017a762a71e3437fc7f0d/flashinfer/experimental/b12x/loader/_checkpoint.py). `read_mode="bounce"` selects its explicit direct-I/O transport with host staging; it is **not** a portable buffered-file fallback. The public reader receives names and shard filenames, not reference bytes or hashes. It must materialize unchanged CUDA tensors, transfer them back, and match the exact names, dtypes, shapes, lengths and SHA-256s. A meta tensor or a manifest-only read does not count. The upstream executor's transient batch of read descriptors is not a persistent MBXC queue/cache.

## Replay on native Windows ARM64

Run in a new native PowerShell 7.4+ session. Use a new directory outside Git/serving checkouts; download the pinned original [Flash-Next checkpoint](https://huggingface.co/nvidia/Qwen3.8-Flash-Next-FP4-Local/tree/b9ce18a6887e18c089fdea8509a33e63429a3300) as **local files** with the original index paths. A symlink escaping the model directory is correctly rejected by the port reader. No vLLM installation, model server, PLE map, closed binary or MBXC directory is needed. Serialize GPU access with other native and container workloads.

```powershell
$Model = (Resolve-Path (Read-Host 'Local checkpoint directory')).Path
$Work = Read-Host 'New absolute directory outside any checkout'
New-Item -ItemType Directory $Work -ErrorAction Stop | Out-Null
$Requirements = (Resolve-Path .scratch/open-source-replacement-evaluation/ple/requirements-win-arm64.txt).Path
$Files = @('benchmarks/evaluation/run.py','benchmarks/evaluation/loader_check.py','benchmarks/evaluation/loader_candidate.py','benchmarks/evaluation/loader_oracle.py','src/recipes/qwen3_8/helpers/raw_reader.py','src/recipes/qwen3_8/helpers/csf_codec.py')
git archive --format=tar -o "$Work/harness.tar" HEAD -- $Files
if ($LASTEXITCODE) { throw 'Cannot export evaluation inputs' }
Set-Location $Work
tar -xf harness.tar
uv venv --python 3.13.18 reader
$Py = (Resolve-Path reader/Scripts/python.exe).Path
uv pip install --python $Py --link-mode copy --index-strategy unsafe-best-match -r $Requirements
if ($LASTEXITCODE) { throw 'Native reader dependencies unavailable' }
$Release = Invoke-RestMethod https://pypi.org/pypi/flashinfer-python/0.7.5/json
$Wheel = $Release.urls | Where-Object filename -eq 'flashinfer_python-0.7.5-py3-none-any.whl'
Invoke-WebRequest $Wheel.url -OutFile $Wheel.filename
$env:CC = 'C:/msys64/clangarm64/bin/clang.exe' # Native Clang, adjust if necessary.
$env:CUDA_HOME = $env:CUDA_PATH
$env:Path = "$(Split-Path $Py);$env:SystemRoot/System32;$env:SystemRoot;$(Split-Path $env:CC);$env:CUDA_HOME/bin"
$env:XDG_CACHE_HOME = "$Work/native-cache" # New; only upstream JIT/build cache, not a weights cache.
$env:MBX_LOADER_PREPARE = '0'
& $Py -E -s -B benchmarks/evaluation/run.py --check loader --loader-model $Model --loader-wheel $Wheel.filename --loader-evidence windows-details.json > windows-report.json
$LASTEXITCODE # 0 = native byte parity, 1 = observed gate failure, 3 = inconclusive
```

The detail receipt is create-only. Inspect `port_rows`, `public_reader`, `matched_tensors`, `module_audit` and `failure_reason` separately. A blocked constructor cannot provide tensor hashes or prove a successful Windows cache-free read. Before/after module inventories are not a process-tree trace or the full ticket 08 stripped-install gate.

## Supplemental Linux ARM64 control

Use an isolated GPU-enabled Linux ARM64 container on the same RTX Spark; no user WSL distro is necessary. The [ticket 04 environment](../csf/README.md) supplies ARM64 PyTorch, the CUDA runtime and GCC. Provide the same exported sources and wheel, the original checkpoint read-only on a filesystem accepting `O_DIRECT`, and a new writable work directory. The [ticket 04 Linux requirements](../csf/requirements-linux-arm64.txt) pin the measurement environment. Where CUDA is supplied by those wheels rather than a system toolkit, give upstream a CUDA layout using the **real** headers/runtime/driver:

```sh
set -eu
apt-get update && apt-get install -y liburing-dev pkg-config strace
site=$(python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
mkdir -p "$PWD/cuda/lib64"
ln -s "$site/triton/backends/nvidia/include" "$PWD/cuda/include"
ln -s "$site/nvidia/cu13/lib/libcudart.so.13" "$PWD/cuda/lib64/libcudart.so"
ln -s /usr/lib/wsl/lib/libcuda.so "$PWD/cuda/lib64/libcuda.so"
export CUDA_HOME="$PWD/cuda" XDG_CACHE_HOME="$PWD/native-cache" MBX_LOADER_PREPARE=0
strace -f -qq -yy -s 512 -e trace=open,openat,openat2 -o opens.trace \
  python -E -s -B benchmarks/evaluation/run.py --check loader --loader-model "$MODEL" \
  --loader-wheel "$WHEEL" --loader-evidence linux-details.json > linux-report.json
```

Even exact Linux parity leaves this CLI at exit 3 (`loader_linux_control_only`): the required platform is Windows. Preserve the trace and both receipts. The trace distinguishes real direct shard opens and native JIT output from any persistent weight cache.

To independently compare the public host-value path, repeat the Linux command in a **new process**, with `--loader-host-values-control` and new trace/receipt filenames. For this arm alone, use `mkdir -p "$PWD/empty-pc"; export PKG_CONFIG_PATH= PKG_CONFIG_LIBDIR="$PWD/empty-pc" XDG_CACHE_HOME="$PWD/host-cache"`. This selects the release's generic direct reader **without** its optional liburing build feature; it does not change the wheel or OS policy. The real API's `needs_values` route reads explicit small values with native `direct_bytes`, not meta placeholders. These tensors stay on the CPU; this branch does not call `materialize` or substitute for the CUDA payload gate.
