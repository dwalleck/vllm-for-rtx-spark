# Development

Each project release supports one pinned vLLM revision. This release uses vLLM 0.32.0 at `5df63a7203cdb9328d824a27b682e77c7b9928be`. A later project release can update vLLM after integration and validation.

Change `PROJECT_VERSION` in `src/version.py` for a project release. Its wheel version is derived as `<vllm version>+rtx_spark.<project version>`.

## vLLM sources

`patches/vllm/manifest.json` specifies the upstream commit, build requirements, ordered patch filenames, and file/folder copy rules. `sources.lock.json` records third-party provenance. Each release has one vLLM revision.

```text
patches/vllm/             manifest.json and *.patch
src/runtime/vllm/         adapter
src/recipes/              model integration and helpers
src/kernels/              maintained kernel sources and providers
third_party/vllm-kernels/ external kernel sources
```

Patch filenames are relative to `patches/vllm/`. Copy sources are relative to the project repository root; destinations are relative to the assembled vLLM source tree. Files, folders, and empty files are supported; an unexpected existing destination fails.

`scripts/apply_source_changes.py` provides `apply_source_changes(source, manifest_path, source_root=...)`. Library build scripts call it with an explicit manifest after preparing an isolated Git source tree. It applies ordered patches and copy rules; fetching, compilation and build order remain with the caller. It does not discover other manifests.

Keep maintained code in `src/` by role. It is packaged under `vllm._rtx_spark` without separate copy rules. External source bundles belong in `third_party/`.

A maintained kernel compiled into a vLLM extension can also use a copy rule, for example `src/kernels/example/native` to `csrc/rtx_spark/example`. Add the corresponding CMake change as a patch; copying a source does not compile it.

For a vLLM update, port the patches and adapter to the new pinned revision and check the copied dependencies. Use a fresh prepared source directory after changes.

`scripts/export_vllm_changes.py` is a developer tool: it exports changes from an already ported source tree into a new staging directory, preserving repository-relative patch and copy-input paths. It does not port upstream automatically or export the maintained `src/` package. `scripts/build_native_assets.py` builds native support assets; `scripts/load_source_package.py` loads the checkout's private package for tools and tests.

## Models and architectures

Add a package under `src/recipes/` with `prepare(args, options)`, `validate(config, options)`, and an `OPTIONS` tuple. Optional `matches(args)` and `ARCHITECTURES` identify its recipe. Add its lazy module entry to `register_builtin_models()` in `src/recipes/__init__.py`.

For an architecture already supported by vLLM, use its existing implementation. A new implementation can expose `MODEL_CLASSES = {"ArchitectureName": "package.module:ModelClass"}`; the plugin registers these lazy paths with vLLM's ModelRegistry. Model implementations and helpers belong in their recipe package.

`register_model()` provides the same interface for registration from Python. Follow registration of new architecture classes with the idempotent plugin `register()` call. Keep recipe metadata CPU-only and model implementations lazy.

Use package-relative imports within helpers and fully qualified imports from vLLM. Recipe helper directories are not added to `sys.path`.

An explicit `rtx_spark.model` takes priority; multiple automatic matches fail. Preparation fixes the recipe for that engine, including no match, and final configuration validates the same choice. Automatically selected names are copied into the engine's options for workers. The vLLM hook passes its original EngineArgs to final validation; selection is not process-global.

Keep private selection state on EngineArgs. Do not add undeclared attributes to VllmConfig: MTP clones it with vLLM's strict config replacement utility.

## Optimization options

Declare a setting once in the recipe's `OPTIONS`. Reusable definitions belong in `src/optimizations/`; a recipe includes them when supported.

```python
from vllm._rtx_spark.optimizations import Option

def apply_setting(args, value):
    ...  # Connect to the supported implementation.

OPTIONS = (Option("setting", int, 7, apply=apply_setting),)
```

The runtime resolves defaults, validates types and optional `validate(args, value)` callbacks, prepares the recipe, and calls `apply(args, value)`. Final engine configuration is checked without reapplying callbacks.

```yaml
additional-config:
  rtx_spark:
    model: model-name
    optimizations:
      setting: 7
```

Flat option keys remain supported. Conflicting flat and nested values are rejected. Model-specific defaults stay in the recipe.

## Kernels and checks

CuTe and CSF providers remain under `src/kernels/`. Preserve tensor layouts, workspace, stream, and lifetime contracts when replacing them. Asset metadata retains filenames, ABI requirements and launch symbols; repeated file integrity hashes are not required.

A provider registration module exposes `register()`, which only registers CPU metadata through `cute.register_runtime()`, `csf.register_csf_provider()` or `cute.builder.register_provider()`. It must not load native libraries, model weights or execute kernels during registration.

List shipped modules in `kernels.providers.PROVIDER_MODULES`, or declare a packaged module before starting workers:

```python
from vllm._rtx_spark.kernels.providers import register_provider_module

register_provider_module("vllm._rtx_spark.kernels.example_provider")
```

The example requires an implemented module. The common startup path runs each declared module once per process and passes programmatic declarations to Windows spawn workers through the environment. Provider lookups and kernel builds use the same initialization. Direct registration of a callback in the parent alone does not make it available to workers.

### Portable checks

From the repository root, run this on any supported PowerShell platform with uv:

```powershell
pwsh -NoProfile -File scripts/check.ps1 -Mode Portable
```

Portable checks do not require a native vLLM/Torch installation, CUDA Toolkit, or GPU.

### Native CPU contracts

On Windows ARM64, use an existing runtime environment with native CPython 3.13,
the vLLM wheel and its runtime dependencies (including the manifest's NVIDIA
Torch build). The checker resolves Python with `uv python find`, checks its
architecture and prerequisites before discovery, and does not install Python
or heavy runtime dependencies. Use the active or repository virtual environment,
or pass its interpreter explicitly:

```powershell
pwsh -NoProfile -File scripts/check.ps1
pwsh -NoProfile -File scripts/check.ps1 -Mode Native -RuntimePython .venv/Scripts/python.exe
```

Native runs the portable checks as well as all `tests/*_test.py` contracts. It
excludes exactly `yarn_rope_contract_test.py` from checkout discovery and runs
that file in its own isolated process against the installed vLLM wheel. Leave
normal GPU visibility available for that process: vLLM discovers its platform,
but RoPE uses CPU tensors and asserts CUDA has not been initialized. The other
tests run with `CUDA_VISIBLE_DEVICES=-1`; no model loads or GPU benchmarks run.
Source-extracted cases still report their existing skips when `--site`,
`--baseline`, or `VLLM_RTX_SPARK_SOURCE_DIR` inputs are not supplied. Run the
relevant test files directly with their documented inputs to cover those cases.
Check a fresh composed source tree after changing patches or copy rules.

### Native build preflight

Before compiling the vLLM extensions, check the selected toolkit without a
build environment, source preparation, or compilation:

```powershell
pwsh -NoProfile -File scripts/check.ps1 -Mode BuildPreflight
pwsh -NoProfile -File scripts/check.ps1 -Mode BuildPreflight -CudaRoot '<CUDA Toolkit root>'
```

This uses the same check as `scripts/build_vllm.py build`: run `nvcc --version`
from the explicit toolkit root (`-CudaRoot` here, `--cuda-root` in the Python
builder), otherwise use `CUDA_PATH`, then `nvcc.exe` on `PATH`. The compiler
must match `platform.cuda_toolkit` in `patches/vllm/manifest.json`: the release
pins nvcc **13.4.92**, supplied by CUDA Toolkit **13.4.3**. A `13.4` release
label or the older `13.4.59` compiler is insufficient. To select the same
toolkit for `scripts/build-vllm.ps1`, set `CUDA_PATH` to its root before invoking
the build. CMake receives the verified toolkit and compiler; use a fresh build
directory if its cache names a different compiler. The historical baseline
replay pins are unchanged. Compilation and GPU validation are separate steps.

## Windows ARM64 tool compatibility

These checks ran on the RTX Spark N1X (`sm_121`) on 2026-11-21. They establish what worked on this workstation, not what every Windows ARM64 installation provides.

### CUDA kernels

| Tool | Verified on the N1X | Setup or limit |
|---|---|---|
| CUDA Toolkit 13.4.1 (`nvcc` 13.4.59) | Compiled an `sm_121` kernel with ARM64 MSVC; it ran and returned `42`. | User installation: `%LOCALAPPDATA%\Programs\NVIDIA\CUDA\v13.4` (`CUDA_PATH`). |
| Compute Sanitizer 2026.3.0 | `memcheck` ran the kernel and reported `ERROR SUMMARY: 0 errors`. | The WDDM debugger interface had to be enabled once. `racecheck`, `initcheck` and `synccheck` were not verified. |
| Nsight Systems 2026.3.2 (`nsys`) | Captured a CUDA timeline; `nsys stats` reported the kernel launch. | Use for activity and timing across launches. PyTorch's Kineto/CUPTI profiler also captured a named kernel. |
| Nsight Compute 2026.3.0 (`ncu`) | Collected SM cycles and GPU duration from a **non-elevated** shell. | Use for per-kernel counters. The NVIDIA driver on this host allows counter access to all local users. |

The two driver permissions are independent. If Compute Sanitizer cannot initialize the WDDM debugger, the toolkit supplies `%CUDA_PATH%\compute-sanitizer\EnableDebuggerInterface.bat` for an administrator to run once. If `ncu` reports [`ERR_NVGPUCTRPERM`](https://developer.nvidia.com/ERR_NVGPUCTRPERM), an elevated capture works without granting counters to other users. For routine non-elevated captures, the NVIDIA App setting is **System → Advanced → Developer → Manage GPU Performance Counters → Allow access to all users**.

### Native host C/C++

| Tool | Verified on Windows ARM64 | Setup or limit |
|---|---|---|
| VS 2022 17.14.45 / MSVC 19.44, CMake 4.4.5, Ninja 1.13.2 | Both Ninja and the Visual Studio `-A ARM64` generator built ARM64 PE executables that ran. | This is the normal build toolchain; the ASan toolset below is separate. |
| clang-tidy 23.1.5 | Analyzed a C sample. | Installed in `C:\msys64\clangarm64\bin`, off the default `PATH`. |
| libFuzzer 23.1.5 | A native harness completed 1,000 runs; coverage grew from 2 to 5 and the corpus retained 4 inputs. | Use Clang targeting `aarch64-pc-windows-msvc`, `/MD`, `lld-link` and `%LOCALAPPDATA%\Programs\libFuzzer\23.1.5-arm64\clang_rt.fuzzer.lib`. MSVC `link.exe` produced a coverage table this runtime rejected. |
| AddressSanitizer (ASan), MSVC 14.52 | Clean control exited `0`; a deliberately poisoned byte produced a symbolized `use-after-poison` report. | From `cmd.exe`, run `call "%LOCALAPPDATA%\Programs\MSVC-ASan-14.52-arm64\arm64-asan-env.cmd"`, then build with `cl /Zi /MD /fsanitize=address`. |
| UndefinedBehaviorSanitizer (UBSan), LLVM-MinGW 23.1.6 | Signed overflow reported the source line and exited `1`; a separate `vptr` check caught an invalid C++ downcast. | Use the compiler under `%LOCALAPPDATA%\Programs\UBSan\llvm-mingw-20261117-ucrt-aarch64\bin` with `-fsanitize=undefined -fno-sanitize-recover=undefined`. `vptr` is opt-in. Do not mix MinGW and MSVC C++ objects. |
| libFuzzer + ASan + UBSan, MSVC ABI | A single ARM64 executable initialized coverage, checked ASan shadow state and reported signed overflow. | Verified with fixed inputs, not a fuzz campaign. This configuration used the MSVC 14.52 sanitizer libraries, not MinGW C++ libraries. |
| ThreadSanitizer (TSan) | **Skipped; not a project prerequisite.** Both installed Clang drivers rejected `-fsanitize=thread` for their Windows ARM64 targets. | [LLVM lists Linux AArch64, not Windows](https://clang.llvm.org/docs/ThreadSanitizer.html#supported-platforms). TSan checks CPU-thread races, not CUDA shared-memory hazards. |

The ASan toolset is a user-local installation, not a VS 2022 component. Its downloaded Visual Studio catalog did not match the stable channel's advertised checksum; all 572 installed toolset files were independently matched against 11 packages with valid Microsoft signatures.
