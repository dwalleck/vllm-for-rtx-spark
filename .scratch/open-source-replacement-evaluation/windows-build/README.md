# FlashInfer on native Windows ARM64

**Import gate: pass on the RTX Spark. Normal package installation: blocked.** The unmodified public wheel imported as `b12x`, `flashinfer.experimental.b12x`, and `flashinfer`. Separate processes resolved `decode_nvfp4_csf_pair`, PLE `DiskTable`, Engram `DiskTable` and `DirectWeightSession` to their actual wheel definitions. All seven passed; the probe verified 3,732 installed Python sources against the wheel. Before/after module and native-image lists had no known closed MBX module or image from an external site-packages. This is an import observation, not a process-tree trace, stripped-install proof, disk read, or GPU kernel launch.

Native environment: Windows 11 ARM64 build 28000, ARM64 CPython 3.13.18, `torch 2.14.0+cu134`, RTX Spark N1X (CUDA device 0, SM121), nvcc 13.4.92 and ARM64 MSVC 19.44.35230. Normal resolution of both the base package and the `b12x` extra stopped on `nccl-extensions` (no `win_arm64` wheel). With the release wheel installed `--no-deps`, `uv pip check` identified exactly two missing base dependencies: `nccl-extensions` and `nccl4py`. In contrast to the older 4.8.1 DSL wheels, the `nvidia-cutlass-dsl-libs-cu13 4.9.0.dev1` wheel is tagged `cp313-cp313-win_arm64`; `cutlass.cute` imported here. This is **not** evidence of NCCL, multi-GPU or unqualified release support.

The upstream root `conftest.py` **did load** in this partial installation. The #8300 fake compile-pool tests passed 2/2. Of 160 fused norm tests, only the unsupported-shape rejection passed: for the JIT path, Ninja rejected the generated `build C:\...` rule at the unescaped drive colon, **before nvcc**. This is consistent with the separate header compile succeeding. The #8714 sharding and sparse-cache lock files passed 11/11 and 3/3; the sweep-lock case could not collect because the wheel omits `flashinfer.prims_ts.moe.tools` (present in Git). A test-source-only tool missing from the wheel is not a failed disk-lock operation.

Both #8300 MoE calibration tests passed with native MSVC, including a Torch-reference comparison on CUDA and two replays of a captured CUDA graph. In the initial diagnostic both failed to link Triton's host module with `_fltused` because the shell supplied MSYS Clang through `CC`. The corrected runner clears compiler overrides; the two environments' test counts must not be pooled.

**Stock pytest did not pass.** The [decision receipt](result.json) covers 34 single-device/CPU test groups: **4,801 passed, 1,213 failed, 1,481 errors, 102 skipped** (including one expected failure). Four groups exceeded the initial five-minute limit and finished on an extended run; their complete results *replace*, rather than add to, their timed-out attempts. No standalone diagnostic was counted. These are pytest outcomes, not distinct bugs: 1,196 MoE setup errors reported a CUDA illegal memory access and 252 attention setup errors reported a misaligned address within their respective processes. The first offending kernel was not isolated.

| Corrected upstream decision-path fixtures | Passed | Failed | Errors | Skipped |
|---|---:|---:|---:|---:|
| CSF (including MoE dispatch) | 137 | 143 | 0 | 0 |
| PLE / Engram | 68 | 24 | 0 | 1 |
| Loader | 31 | 35 | 15 | 0 |

Observed failures include Torch rejecting `numpy.uintc` CSF inputs, PLE rejecting allocator weight views, and the loader requiring a C99 `CC` or `cc`. The earlier [ticket 06](../loader/README.md) also supplied native Clang and reached the POSIX-specific file transport; lack of MSVC compiler discovery is not the only loader blocker.

These are upstream fixtures, **not** results for the real checkpoint or 31 GB table map. For those gates use [CSF parity](../csf/README.md), [PLE](../ple/README.md) and [exact read-through](../loader/README.md).

## What the pin contains

The candidate is the [public 0.7.5 wheel and release commit](../baseline-and-candidate-pins.md#flashinfer), not a private Windows wheel, locally patched source or the current `main`. The separate `b12x` import name is intentional: [upstream's compatibility initializer](https://github.com/flashinfer-ai/flashinfer/blob/9aa920602276537b27e017a762a71e3437fc7f0d/flashinfer/experimental/b12x/__init__.py) forwards to it. Importing the `flashinfer.experimental` spelling first also executes `flashinfer/__init__.py`.

| Upstream work | Bearing on this run (2026-11-22 UTC) |
|---|---|
| [#8300](https://github.com/flashinfer-ai/flashinfer/pull/8300), [#8714](https://github.com/flashinfer-ai/flashinfer/pull/8714) | Both merged and in the pin. MSVC non-cluster norm header path, optional POSIX imports/directory sync, Windows descriptor locking via Portalocker. #8300 reported norm, compile-pool and calibration tests on **GB300**; it explicitly excluded b12x plan runtime compilation. Neither PR ports checkpoint disk I/O. |
| [#5237](https://github.com/flashinfer-ai/flashinfer/pull/5237) | Closed unmerged. The release already accepts major 12 in `moe_utils.py`. An architecture filter is not a compiled or executed kernel. |
| [#8431](https://github.com/flashinfer-ai/flashinfer/pull/8431), [#9462](https://github.com/flashinfer-ai/flashinfer/pull/9462) | Real native ARM64 MSVC JIT/AOT work and a CUDA 13.4 Windows wheel/JIT-cache driver on main. Neither merge commit is an ancestor of this release; the driver is not in the release tree. These changes are reasons to evaluate an explicit mainline pin separately, not evidence about this wheel. |
| [#9415](https://github.com/flashinfer-ai/flashinfer/pull/9415), [#9461](https://github.com/flashinfer-ai/flashinfer/pull/9461), [#9466](https://github.com/flashinfer-ai/flashinfer/pull/9466) | Merged Windows COFF cubin embedding, POSIX-only test guards and Windows test-runner process control. The evaluation uses upstream pytest directly, not the sharding runner to launch a fleet. |
| [#9691](https://github.com/flashinfer-ai/flashinfer/pull/9691), [#9735](https://github.com/flashinfer-ai/flashinfer/pull/9735), [#9477](https://github.com/flashinfer-ai/flashinfer/pull/9477) | Open at inspection: CAKE JIT lookup of loaded NVRTC, BatchAttention/CAKE MSVC bindings, and the W4A16 cuBLASLt test oracle. None is a verified workaround for either [PLE](../ple/README.md) or [checkpoint I/O](../loader/README.md). |

## Replay environment

Use a short new directory outside all checkouts, a native ARM64 PowerShell 7 session with VS 2022 ARM64-host/ARM64-target MSVC and SDK `10.0.22621.0`, the [ticket 01 CUDA 13.4.3 toolkit](../baseline-replay/), and exclusive access to CUDA device 0. No WSL, serving installation, checkpoint, table map or proprietary library is a prerequisite. Run from the root of the evaluation checkout. Install the pinned wheel **last** so a rejected dependency resolution is never mistaken for a normal install.

```powershell
$Ticket = (Resolve-Path .scratch/open-source-replacement-evaluation/windows-build).Path
$Root = (Get-Location).Path
$Work = Read-Host 'New short absolute directory outside Git checkouts'
New-Item -Type Directory -ErrorAction Stop $Work | Out-Null
Set-Location $Work
uv venv --python 3.13.18 venv
$Py = (Resolve-Path venv/Scripts/python.exe).Path
$Wheel = 'flashinfer_python-0.7.5-py3-none-any.whl'
$Pin = '9aa920602276537b27e017a762a71e3437fc7f0d'
$File = (Invoke-RestMethod https://pypi.org/pypi/flashinfer-python/0.7.5/json).urls | Where-Object filename -eq $Wheel
Invoke-WebRequest $File.url -OutFile $Wheel
if ((Get-FileHash $Wheel).Hash -ne 'f7f3ba5c7e6b437734e9687d59ce6f5258642d5ac17c3ffbda78e290fe650ec3') { throw 'Wrong public wheel' }
# Standard installability arm: a dependency resolver failure here is evidence.
uv pip install --dry-run --python $Py --index-strategy unsafe-best-match -r "$Ticket/../ple/requirements-win-arm64.txt" 'flashinfer-python[b12x]==0.7.5'
# Partial diagnostic environment. No dependency stubs, source edits, or host/serving site-packages.
uv pip install --python $Py --index-strategy unsafe-best-match --link-mode copy -r "$Ticket/requirements-win-arm64.txt"
if ($LASTEXITCODE) { throw 'Diagnostic dependencies unavailable' }
uv pip install --python $Py --no-deps --link-mode copy $Wheel
if ($LASTEXITCODE) { throw 'Wheel install failed' }
$env:CUDA_PATH = $env:CUDA_HOME = (Resolve-Path (Read-Host 'CUDA 13.4.3 toolkit root')).Path
$env:Path = "$(Split-Path $Py);$env:CUDA_PATH/bin;$env:CUDA_PATH/bin/arm64;$env:Path"
$env:CUDA_VISIBLE_DEVICES = '0'; $env:MAX_JOBS = '2'; $env:PYTHONNOUSERSITE = '1'
$env:FLASHINFER_WORKSPACE_BASE = $env:XDG_CACHE_HOME = "$Work/cache"
$env:TORCH_EXTENSIONS_DIR = "$Work/cache/torch"; $env:TRITON_CACHE_DIR = "$Work/cache/triton"
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
& $Py -EsB "$Root/benchmarks/evaluation/run.py" --check windows-build --windows-wheel $Wheel --windows-evidence details.json > report.json
$LASTEXITCODE # import adapter only; stock pytest and dependency resolution are separate observations
```

To reproduce the **compile-only** #8300 header check in the same ARM64 developer shell:

```powershell
$Include = (Resolve-Path venv/Lib/site-packages/flashinfer/data/include).Path
[IO.File]::WriteAllText("$PWD/norm-header.cu", "#include <algorithm>`n#include <flashinfer/norm/ln_silu_headers.cuh>`n")
& "$env:CUDA_HOME/bin/nvcc.exe" -std=c++17 -arch=sm_121 -I $Include -c norm-header.cu -o norm-header.obj
if ($LASTEXITCODE) { throw 'Norm header compilation failed' }
Get-FileHash norm-header.obj
```

This compiled the release header with nvcc 13.4.92 and native MSVC 19.44.35230. Two defaulted `__device__` annotations produced warnings. The resulting ARM64 host object had SHA-256 `ddaa962579862fc7d3cd50ac523685a17394c53d8e3e6af44212d855acee6d5a` in this run; paths and timestamps can change that digest. No norm kernel was linked or launched by this check.

## Public tests

In the same session, fetch the **release tests and their helpers** (not main) and run [the replay driver](upstream_tests.py). The output directory must be new. Test output, tracebacks, per-group JUnit XML where pytest reached collection, module origins, exclusions and counts stay under it. The checkout comes *after* the installed wheel on the import path. No upstream source or test is patched.

```powershell
git init -q upstream
git -C upstream remote add origin https://github.com/flashinfer-ai/flashinfer.git
git -C upstream fetch --no-tags --depth 1 --filter=blob:none origin $Pin
git -C upstream sparse-checkout init --cone
git -C upstream sparse-checkout set tests flashinfer scripts/test_sharding benchmarks/experimental/b12x
git -C upstream -c core.longpaths=true checkout -q --detach FETCH_HEAD
if ($LASTEXITCODE -or (git -C upstream rev-parse HEAD) -ne $Pin) { throw 'Wrong test checkout' }
& $Py -IB "$Ticket/upstream_tests.py" upstream "$Work/pytest-receipt" --standalone-if-conftest-blocked --group-timeout 300
# If long groups reach the watchdog, replay only those groups into a new directory.
$Slow = @((Get-Content "$Work/pytest-receipt/summary.json" -Raw | ConvertFrom-Json).stock | Where-Object status -eq timeout)
if ($Slow) {
    $SelectGroups = foreach ($Group in $Slow) { '--group'; $Group.name }
    & $Py -IB "$Ticket/upstream_tests.py" upstream "$Work/pytest-extended" --group-timeout 3600 @SelectGroups
}
```

The stock invocation retains upstream's top-level `tests/conftest.py`. If that file cannot load, the focused diagnostic uses `--confcutdir` to retain local fixtures but omit the failing global configuration. Those cases execute unchanged upstream test bodies; **none count as stock-suite passes**. A startup error with no JUnit is not a test failure count. See `summary.json` for the explicit multi-device exclusions.
