# Baseline and candidate pins

Evidence date: 2026-11-21. This is ticket 01 evidence, not a serving or throughput result. The [portable replay inputs](baseline-replay/) are committed here. `01-*` filenames mentioned below identify the original run's external logs, not replay prerequisites.

## Baseline source manifest

| Input | Immutable identity |
|---|---|
| Windows ARM64 port snapshot | `39953840fc8d4ff751996cf4a99882089e600d70`, Git tree `a787318951afd48b84b43cd35c8d608d8ddfc2ab` |
| Common ancestor of the port snapshot and cached `origin/main` | `a333935f01a21e4a0fabf257cbefc4286f031fd6` (`git merge-base`) |
| Cached `origin/main` at kickoff | `8b8a427a4022603df01a625d7dd0c9fb590e9e93`, on a separate line of history; not fetched or merged for this build |
| Snapshot ancestry from the common ancestor | `a333935f01a21e4a0fabf257cbefc4286f031fd6` → `1a82ca43158f6ded4360c4cf84d9f0dede1c1780` (fixed-K off mode) → `efbfd32d1f166c4c16807be3dbedc77dd14467a4` (tests of both helper copies) → `39953840fc8d4ff751996cf4a99882089e600d70` (captured working-tree inputs) |
| vLLM upstream | [`v0.32.0` source commit](https://github.com/vllm-project/vllm/commit/5df63a7203cdb9328d824a27b682e77c7b9928be) `5df63a7203cdb9328d824a27b682e77c7b9928be` |
| Patch/copy manifest and vendor provenance | `patches/vllm/manifest.json` (Git blob `ca4360eef50adf0085dc84866a03a40a8f8e2ef1`); `sources.lock.json` (Git blob `724f80b4fb777ed5604a785091531198ae52b7aa`) |
| Registered recipe for `qwen3.8-flash-next` | `src/recipes/qwen3_8/` (Git tree `26f73b186390b7749971776af5b1daac47384263`), `assets/recipes/qwen3_8/` |
| Previously untracked recipe preserved by the snapshot | `src/recipes/qwen3_8_flash_next/` (Git tree `e01ae2dfbbab844af4e10ba5a50e2c9d4142bd5c`), `assets/recipes/qwen3_8_flash_next/` |

`src/recipes/__init__.py` still registers `qwen3_8`. Both copies are included in the wheel payload by the build script; the preserved `qwen3_8_flash_next` copy is **not** selected by the baseline profile. The two asset directories have identical Git trees (`974051413176041888f97ee9c6398880821bfa14`): `mtp-depth.json` and the 2,623,109-byte `qwen3.8-head2.basis.pt` (SHA-256 `6b1bac6c2524487559ceb61adc274e29f8c30ed73b61d7fa1ec369c85f920544`). No Gemma or FP8 experiment was added to the snapshot. Reconstruct the full 11,059-entry input manifest with `git ls-tree -r 39953840fc8d4ff751996cf4a99882089e600d70`; the captured listing is `01-port-tree.txt` (SHA-256 `baa1858b87c81ba06f9011de49a1592abb3e09d6b0ee4e5f7a25730663dc24b2`, UTF-8 Windows line endings), with overlay paths in `snapshot-paths.txt`. The clean upstream preparation fetched directly from vLLM and applied the manifest's 11 patches in order and six copy rules (2,041 files). See `01-source-prepare.log` and `01-upstream-source-receipt.json`.

## Clean source wheel build

The build used native PowerShell 7.7.0, uv 0.13.7, ARM64 CPython 3.13.18, VS 2022 Community 17.14.45 with native host/target ARM64 (`cl` 19.44.35230, MSVC tools 14.44.35207, Windows SDK 10.0.22621.0), and CMake 4.4.4 / Ninja 1.13.2 from the isolated Python environment. The 104 dependencies resolved from the snapshot's runtime, vendor and build requirements (not the existing serving environment); see `01-build-dependencies.log` and `01-build-environment.txt`. The environment includes torch `2.14.0+cu134`, torchvision `0.29.0+cu134`, triton-windows `3.8.0.post29` and FlashAttention `2.8.4+cu13torch2.14`. The vLLM core extensions are built in Release mode with MSVC, `121a-real` / `12.1a`, external kernels disabled, and a two-job build. The resulting wheel is expected to bundle the checked-in native/kernel assets as inputs; it is not proof that the closed artifacts were removed or rebuilt.

### Portable replay

Use native ARM64 PowerShell, Git, uv with a locally available ARM64 CPython 3.13.18, and Visual Studio 2022 with ARM64-hosted MSVC 14.44.35207 and Windows SDK 10.0.22621.0. Allow several GB of disk space and network access to GitHub, PyPI, and NVIDIA. From the repository root containing this evidence, choose an existing short directory outside Git checkouts; both paths below must be new:

```powershell
$Parent = Read-Host 'Existing short work directory outside all checkouts'
$PortWorktree = Join-Path $Parent 'spark-01-port'
$WorkDirectory = Join-Path $Parent 'spark-01-build'
$Replay = (Resolve-Path '.scratch/open-source-replacement-evaluation/baseline-replay/replay.ps1').Path
git -c core.longpaths=true worktree add --detach $PortWorktree 39953840fc8d4ff751996cf4a99882089e600d70
if ($LASTEXITCODE -ne 0) { throw 'Could not create the pinned port worktree' }
pwsh -NoProfile -File $Replay -PortWorktree $PortWorktree -WorkDirectory $WorkDirectory
```

The [replay script](baseline-replay/replay.ps1) installs the [104 resolved package pins](baseline-replay/requirements-win-arm64.txt), selects native ARM64 MSVC/SDK, and assembles CUDA 13.4.3 from the [19 pinned archives](baseline-replay/cuda-13.4.3-win-arm64.csv). A complete existing archive set can be passed with `-CudaArchiveDirectory`; files there are read-only inputs and are checked before extraction. Pass `-VisualStudioPath` to choose a specific installation. Pass `-PrepareOnly` with a separate fresh output directory to exercise toolchain and dependency setup and clean upstream source preparation without compiling. No mode requires the original run directory.

The replay normalizes the isolated Python executable to forward slashes in-process, enters the unmodified pinned `scripts/build_vllm.py` via `runpy`, and sets `CUDA_VISIBLE_DEVICES=-1`. Its `build --jobs 2` fetches upstream anew, uses separate source/build/output directories, and compiles both extensions. It checks the resolved CUTLASS commit and runs that worktree's offline `scripts/check_wheels.py` on the new wheel; logs, validation JSON and SHA-256 are written to the new work directory. Compare with the [historical receipt](baseline-replay/historical-build.json) for provenance and the observed artifact digest; path changes may change compiled bytes, so the replay records the new digest rather than claiming a byte-identical rebuild.

The portable script's `-PrepareOnly` path passed on the original ARM64 host with a new detached port worktree and new output directory: 104 packages matched the resolved set, all 19 cached CUDA archives passed integrity checks and were extracted anew, native nvcc 13.4.92 and MSVC/SDK checks passed, and the freshly prepared upstream receipt matched. Existing output and output nested in the source checkout were rejected. No second compilation or wheel was produced to verify the replay; the successful wheel below came from the recorded historical invocation.

### Historical run

The commands below describe the original run's locations and attempts. They are not portable replay inputs.

The existing user-local CUDA Toolkit was `13.4.1` (nvcc `13.4.59`), not the manifest's `13.4.92`. The first diagnostic invoked the unmodified `build_vllm.py` directly after entering the same Visual Studio environment as `scripts/build-vllm.ps1`, to pass `--build-dir` (not exposed by the PowerShell wrapper). It used `--jobs 2 --source-dir C:/Users/dwall/sb01/src --build-dir C:/Users/dwall/sb01/b --output C:/Users/dwall/sb01/dist`. It exited 1 during CMake configure at `cmake/utils.cmake:6`: `Invalid character escape '\U'` in the Windows `-DVLLM_PYTHON_EXECUTABLE` path with policy CMP0219 unset. `01-baseline-build.log` preserves the error and command.

The `-NormalizePythonPath` diagnostic used a new out-of-tree build directory (`b-forward-slashes`) and kept the source and toolchain unchanged. The entry command executes `sys.executable = pathlib.Path(sys.executable).as_posix()` in the build interpreter immediately before invoking the unmodified entrypoint with `runpy.run_path(..., run_name="__main__")`. It does not edit CMake, the upstream tree, or the port. That change allowed CMake configure with nvcc `13.4.59` and started Ninja. `01-baseline-build-forward-slashes.log` records the diagnostic ending at step 8/71 with `CONTROL_C_EXIT`. That interrupt is not a compiler defect or a wheel result.

The acceptance build uses NVIDIA's [CUDA Toolkit 13.4.3 redistributable manifest](https://developer.download.nvidia.com/compute/cuda/redist/redistrib_13.4.3.json), which pins the native Windows ARM64 nvcc and cudart at `13.4.92`. `01-assemble-cuda.ps1` assembled 19 components at `C:/Users/dwall/sb01/cuda-13.4.3` after checking each archive size and SHA-256 against that manifest. In particular, the nvcc archive SHA-256 is `8ca6e46052dba9e1a3e72d071ce83079e7edf70020f94eac54de55689b0d2141`; see `01-cuda-13.4.3-assembly.log` for all component digests. No toolkit, driver, or system settings were changed globally.

The original successful invocation was `pwsh -NoProfile -File <run>/evidence/01-build.ps1 -PinnedToolkit`. With its ARM64 VS environment and isolated CUDA root active, the script normalized `sys.executable` as above and passed `build --jobs 2 --source-dir C:/Users/dwall/sb01/src-pinned --build-dir C:/Users/dwall/sb01/b-pinned --output C:/Users/dwall/sb01/dist-pinned` to the pinned port's `scripts/build_vllm.py`. These three paths were absent when it started. `01-baseline-build-pinned.log` is the historical log.

CMake selected CUDA `13.4.92` from the isolated toolkit, ARM64 MSVC `19.44.35230.0`, the isolated Torch package, and CUTLASS [`v4.7.1` at `cb4247394dd82148787aed73e5dc7cef33cbf862`](https://github.com/NVIDIA/cutlass/commit/cb4247394dd82148787aed73e5dc7cef33cbf862) before the build script's CUTLASS compatibility adjustment. The resolved compiler paths and CMake cache settings are in `01-pinned-cmake-dependencies.txt`; `01-pinned-upstream-source-receipt.json` records the fresh source preparation.

**Passed.** The matching-toolchain build exited `0` on 2026-11-21 at 01:04:36 local time after 21m 14s. Ninja linked and installed both `_C_stable_libtorch.pyd` (71/71) and `_moe_C_stable_libtorch.pyd` (29/29), and the build receipt identified both PE machine values as `AA64` and marked them recompiled. The fresh wheel is:

- `C:/Users/dwall/sb01/dist-pinned/vllm-0.32.0+rtx_spark.0.1.3-cp313-cp313-win_arm64.whl` (80,044,960 bytes)
- SHA-256 `58e51e75bbe45792a6590eb0c3eba80d087fa14345e43409f9a0683378ada7de` (`01-wheel-sha256.txt`)
- Offline `scripts/check_wheels.py` passed ZIP CRC, RECORD, required assets and native ARM64 checks for 8,020 entries, including both new `.pyd` files (`01-wheel-check.json`, `01-wheel-check.log`). It did not install the wheel, load the libraries or use the GPU.

The wheel was built from `39953840fc8d4ff751996cf4a99882089e600d70`, not the commit that adds this evidence or a later integration tip. CMake warned that upstream expects torch 2.13 and did not find Kineto; the build used the port's pinned NVIDIA torch 2.14.0+cu134 and completed. The wheel still needs a clean serving install, health/completion smoke, and a scheduled dynamic-K7 benchmark before claiming runtime compatibility or performance.

## FlashInfer

- [Stable release `v0.7.5`](https://github.com/flashinfer-ai/flashinfer/releases/tag/v0.7.5); [signed annotated tag](https://api.github.com/repos/flashinfer-ai/flashinfer/git/tags/ea1c2bbfb8f2634757080e3349d2a3d535c66876) `ea1c2bbfb8f2634757080e3349d2a3d535c66876` peels to `9aa920602276537b27e017a762a71e3437fc7f0d`. The pinned [experimental b12x tree](https://github.com/flashinfer-ai/flashinfer/tree/9aa920602276537b27e017a762a71e3437fc7f0d/flashinfer/experimental/b12x) contains `_lib/quant/nvfp4_csf.py`, `_lib/quant/csf_routing.py`, `sequence/{engram,ple,ple_embedding,ple_hash}` and `loader/_checkpoint.py` (`01-b12x-paths.log`). This confirms source presence, not compatibility with a real checkpoint or table map.
- Release install for an isolated environment with supported dependencies: `uv pip install --python $CandidatePy 'flashinfer-python[b12x]==0.7.5'`. The [PyPI universal wheel](https://pypi.org/pypi/flashinfer-python/0.7.5/json) SHA-256 is `f7f3ba5c7e6b437734e9687d59ce6f5258642d5ac17c3ffbda78e290fe650ec3`. The wheel's `py3-none-any` tag is **not** Windows ARM64 support: the [pinned dependency list](https://github.com/flashinfer-ai/flashinfer/blob/9aa920602276537b27e017a762a71e3437fc7f0d/requirements.txt) includes `nccl4py` and `nccl-extensions`, which have no published `win_arm64` wheels on PyPI, and the b12x extra requires the native [CUTLASS DSL libraries](https://pypi.org/pypi/nvidia-cutlass-dsl-libs-cu13/4.8.1/json), whose 4.8.1 files do not include CPython 3.13 Windows ARM64. The [0.7.5 JIT-cache release assets](https://github.com/flashinfer-ai/flashinfer/releases/tag/v0.7.5) are manylinux, not a Windows ARM64 native substitute. A target-specific package/dependency and import/JIT check is still required; no install/import was performed under ticket 01.
- Windows C++ build/b12x import fix [#8300](https://github.com/flashinfer-ai/flashinfer/pull/8300) (`50d3392c13b0938c826c8c2b513d9aedc1ec02f0`) and file locking fix [#8714](https://github.com/flashinfer-ai/flashinfer/pull/8714) (`54b9f685d3ebd39fca2672dafc67a3bfc1f33370`) are ancestors of the tag's commit. [#5237](https://github.com/flashinfer-ai/flashinfer/pull/5237) closed unmerged, but the [tag's `moe_utils.py`](https://github.com/flashinfer-ai/flashinfer/blob/9aa920602276537b27e017a762a71e3437fc7f0d/flashinfer/jit/moe_utils.py) already admits major 12. These three checks do not justify a post-release source pin.
- [Apache-2.0](https://github.com/flashinfer-ai/flashinfer/blob/9aa920602276537b27e017a762a71e3437fc7f0d/LICENSE): if redistributing copied/adapted code or binaries, include the license, mark changed files, retain applicable upstream notices, and carry applicable readable [NOTICE](https://github.com/flashinfer-ai/flashinfer/blob/9aa920602276537b27e017a762a71e3437fc7f0d/NOTICE) attributions. Keep separate licenses for any included [vendored components](https://github.com/flashinfer-ai/flashinfer/tree/9aa920602276537b27e017a762a71e3437fc7f0d/licenses), including MIT/KDA where applicable. No third-party code was copied for this ticket.

## Basalt and Flash-Next pack

- [`yanmindi/basalt-arm-sm121` branch `n1x`](https://api.github.com/repos/yanmindi/basalt-arm-sm121/branches/n1x) resolved to [`2ec7a844f9d83cda0fa579801f85cd8898a12bec`](https://github.com/yanmindi/basalt-arm-sm121/commit/2ec7a844f9d83cda0fa579801f85cd8898a12bec) (tree `08ee1401029283655b3494f199bf3a1daafd015c`). Upstream [PR #450](https://github.com/jesdga95/basalt/pull/450) is closed and unmerged; do not use upstream Basalt in place of the fork. The [fork's native build notes](https://github.com/yanmindi/basalt-arm-sm121/blob/2ec7a844f9d83cda0fa579801f85cd8898a12bec/docs/arm64.md) report MSVC 19.52/VS 2026 and CUDA 13.5; they are not this run's tested Basalt toolchain. Ticket 01 did not build or serve Basalt.
- The [fork README](https://github.com/yanmindi/basalt-arm-sm121/blob/2ec7a844f9d83cda0fa579801f85cd8898a12bec/README.md) uses **`Qwen3.8-FN-NVFP4-DQ6_K.basalt`**, the Flash-Next NVFP4-expert / Q6_K-dense pack, not the 27B pack, Emerald, DQ8 or any UD variant. The [publisher snapshot](https://huggingface.co/jesdga/Qwen3.8-Flash-Next-Basalt/tree/fc721830e519ab52012d372e89b90d9a7df30ff2) is `jesdga/Qwen3.8-Flash-Next-Basalt@fc721830e519ab52012d372e89b90d9a7df30ff2`. Its [raw Git LFS pointer](https://huggingface.co/jesdga/Qwen3.8-Flash-Next-Basalt/raw/fc721830e519ab52012d372e89b90d9a7df30ff2/Qwen3.8-FN-NVFP4-DQ6_K.basalt) records **131,681,979,197 bytes** and artifact **SHA-256 `177f9b70c63ecd7efd17fc705ad85a8c8253d59e4f04dd10a001b556d15fad33`**. This is the publisher-provided file digest, not the Git blob or Xet hash. No pack bytes were downloaded or locally hashed for ticket 01.

  For the authorized Basalt run, download the pinned file and compare SHA-256 before loading:

  ```powershell
  hf download jesdga/Qwen3.8-Flash-Next-Basalt Qwen3.8-FN-NVFP4-DQ6_K.basalt --revision fc721830e519ab52012d372e89b90d9a7df30ff2 --local-dir $PackDir
  if ($LASTEXITCODE -ne 0) { throw 'Basalt pack download failed' }
  $Pack = Join-Path $PackDir 'Qwen3.8-FN-NVFP4-DQ6_K.basalt'
  if ((Get-FileHash $Pack -Algorithm SHA256).Hash -ne '177f9b70c63ecd7efd17fc705ad85a8c8253d59e4f04dd10a001b556d15fad33') { throw 'Basalt pack digest mismatch' }
  ```

- The engine's [MIT license](https://github.com/yanmindi/basalt-arm-sm121/blob/2ec7a844f9d83cda0fa579801f85cd8898a12bec/LICENSE) requires its copyright and permission notices with copies or substantial portions. Preserve applicable [third-party notices](https://github.com/yanmindi/basalt-arm-sm121/blob/2ec7a844f9d83cda0fa579801f85cd8898a12bec/THIRD_PARTY_LICENSES), including Strata/ggml MIT notices and Apache-2.0 Infernix obligations for adapted kernels. The pack is **not MIT**: its [publisher license](https://huggingface.co/jesdga/Qwen3.8-Flash-Next-Basalt/raw/fc721830e519ab52012d372e89b90d9a7df30ff2/LICENSE) is Qwen Community License 1.0. Preserve the copyright and permission notice in copies or substantial portions. The license requires prominent model-name display for qualifying commercial products/services above 100M monthly active users or US$20M monthly revenue, and a separate license for commercial use by licensees/affiliates in defined Model as a Service or AI Work Assistant businesses, with the stated private internal-use exception. Consult the exact terms before distributing the pack or offering a commercial service.

## Single-GPU baseline and benchmark replay (not run)

The actual host is an ASUS ProArt P16 H7607BA, Windows 11 Pro ARM64 (`10.0.28000`), NVIDIA RTX Spark N1X, driver `621.14`. `nvidia-smi` reports GPU index 0 at compute capability 12.1 and `98,304 MiB` dedicated memory; index 1 is an NPU, not a second CUDA GPU. Windows reports 32,742,236,160 bytes of system-visible RAM and a fixed custom `C:\pagefile.sys` policy of `98,304` initial / `131,072` maximum MiB (98,304 MiB allocated at inspection), not automatic management. Do not change these between engines. The local checkpoint junction targets [NVIDIA hub revision `b9ce18a6887e18c089fdea8509a33e63429a3300`](https://huggingface.co/nvidia/Qwen3.8-Flash-Next-FP4-Local/tree/b9ce18a6887e18c089fdea8509a33e63429a3300). The local index referenced 21 present shards; model content was not streamed, hashed or loaded. `01-host-toolchain.log`, `01-checkpoint-revision.log` and `01-model-and-depth-inventory.txt` contain the host and checkpoint evidence.

Use the snapshot's `configs/qwen3.8-flash-next/gpu-96gb-draft-kv-bf16.yaml` (SHA-256 `42089047992c063c4156afa57f92eb211c3f8a4bc275be433b49705db82f2af5`): one API server, TP=PP=1, NVMe PLE, target FP8 KV, BF16 draft KV, 18,000,000,000-byte KV budget, 409,600 configured context, 16 sequences, prefix caching, HEAD2, and dynamic MTP depth 3–7. The profile sets the min to 3 and speculative tokens cap to 7; the registered `qwen3_8` asset sets `mode: dynamic`. Do not substitute DFlash2 or fixed-K mode.

After installing the newly verified wheel and pinned runtime dependencies in `$ServeEnv`, set `$ModelPath` to the pinned local checkpoint. The historical path was `C:/models/Qwen3.8-Flash-Next-FP4-Local`. Only with the run's GPU lock and approval, start from the pinned port root:

```powershell
$env:CUDA_VISIBLE_DEVICES = '0'
& "$ServeEnv/Scripts/vllm.exe" serve $ModelPath --config configs/qwen3.8-flash-next/gpu-96gb-draft-kv-bf16.yaml
```

Confirm health, the served ID below from `/v1/models`, and a completion before measuring. In a second process, `$ClientPy` is a native ARM64 Python with `benchmarks/requirements.txt` installed and `$ResultDir` is a new directory under the run's evidence path:

```powershell
& $ClientPy benchmarks/throughput/run.py --base-url http://127.0.0.1:8000 --model Qwen/Qwen3.8-Flash-Next --workloads benchmarks/throughput/prompts.json --cases mixed,code,structured,prose --concurrency 1,16 --seconds 20 --repeats 2 --max-tokens 512 --warmups 1 --output $ResultDir --execute
```

The fixed prompt file SHA-256 is `7580738528aac523536a45c4180e11e6642c85f71a7903d01a120c2f39192133`. Run Basalt only after stopping vLLM, with explicit GPU `0`, not the publisher's two-GPU example. The [pinned Basalt config reference](https://github.com/yanmindi/basalt-arm-sm121/blob/2ec7a844f9d83cda0fa579801f85cd8898a12bec/docs/configuration/index.md#parallel-slots) allows at most eight engine slots: report the slot count and any queueing separately from the 16-client workload. Confirm that the benchmark runner's streamed token-ID and usage requirements are met before comparing throughput. Record actual context length and KV allocation for both engines. Sample Windows committed bytes and commit limit together with the same GPU memory metric on both engines at pre-load, minimum headroom during load, and after KV allocation; report GPU metric coverage and Basalt expert residency. These are planned checks, not measurements.
