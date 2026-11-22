# Ticket 09: Basalt build and serve on native Windows ARM64

This is a one-GPU functional smoke, not a throughput run, a vLLM integration or permission to substitute a different model. Use the [ticket 01 source and pack pins](../baseline-and-candidate-pins.md#basalt-and-flash-next-pack) and [fork's ARM64 instructions](https://github.com/yanmindi/basalt-arm-sm121/blob/2ec7a844f9d83cda0fa579801f85cd8898a12bec/docs/arm64.md).

**Measured result: native build, model load and chat generation passed. The separate legacy text-completion check failed.** Both `/health` and `/v1/models` returned 200 and identified the loaded `qwen3.8-flash-next`. `POST /v1/chat/completions` returned `4` for “What is 2 + 2? Answer briefly.” (23 prompt tokens, 2 completion tokens, stop). `POST /v1/completions` returned `404 {"error":{"message":"not found"}}`. No upstream modification or route shim. The measured `basalt.exe` was a 150,975,488-byte ARM64 PE, SHA-256 `27171915d4da389e44f18f77690c869cca23b4c12079845b80db6cd36a93df70`; the actual full-file pack digest matched the publisher pin. The server was stopped; zero owned processes remained.

No known closed myllmbox filename appeared among 1,302 checkout or 1,476 private-venv entries. The server and engine native module lists and the Python server module lists were clean at ready and after generation; the Python audit recorded no matching opens or imports. This does not trace transient native file or CUDA driver loads, or detect renamed binaries.

| Measurement (GPU 0, one slot, actual context 4,096, INT8 KV) | System commit headroom (GiB) | GPU framebuffer used (MiB of 98,304) |
|---|---:|---:|
| Before load | 90.94 | 4,310 |
| Lowest observed headroom during load | 14.82 | 74,618 |
| Ready, after KV allocation | 14.82 | 74,617 |
| After chat generation | 14.83 | 74,620 |

The Windows commit limit stayed at 135,821,451,264 bytes in those samples. Native KV/state allocations were 186,254,592 bytes for the solo slot and 4,857,344 bytes for the draft at 4,096 tokens. Framebuffer readings are device-wide, not the engine's private allocation. These are functional-smoke conditions, not benchmark settings or a speed comparison.

[Build and HTTP results](result.json) · [37 timestamped telemetry samples (gzip JSONL)](memory.jsonl.gz) · [process module snapshots (gzip JSON)](modules.json.gz). The receipt records commands, build/serve SHA-256 linkage, response bodies and scope limits. Independent raw receipt: `63b1c4b32de38920307df8f87b93687d487c6809ed1da1cfb5161bb97ce2df46` (`report.json`).

## Inputs

- Engine: `yanmindi/basalt-arm-sm121@2ec7a844f9d83cda0fa579801f85cd8898a12bec` (Git tree `08ee1401029283655b3494f199bf3a1daafd015c`), unmodified. Engine licence: MIT with its bundled third-party notices.
- Pack: `jesdga/Qwen3.8-Flash-Next-Basalt@fc721830e519ab52012d372e89b90d9a7df30ff2`, `Qwen3.8-FN-NVFP4-DQ6_K.basalt`, 131,681,979,197 bytes; publisher SHA-256 `177f9b70c63ecd7efd17fc705ad85a8c8253d59e4f04dd10a001b556d15fad33`. The Qwen Community License applies to the model, not MIT. Do not commit or redistribute the pack as part of the receipt.
- Use separate native CPython 3.13.18 environments for the downloader and server. `uv venv --python 3.13.18 $ServerEnv`, then `uv pip install --python "$ServerEnv/Scripts/python.exe" --only-binary :all: --link-mode copy -r "$Source/requirements.txt"`. Both `--python` references must point to the fresh ARM64 interpreter, not the Microsoft Store alias or the vLLM runtime.
- Fetch only the named pack with `hf download jesdga/Qwen3.8-Flash-Next-Basalt Qwen3.8-FN-NVFP4-DQ6_K.basalt --revision fc721830e519ab52012d372e89b90d9a7df30ff2 --local-dir $PackDir`. A successful range request or a Git LFS pointer is **not** a verified pack download.
- For native CUDA 13.5.0, run `& "$ServerEnv/Scripts/python.exe" "$Source/tools/port/fetch_cuda.py" windows-arm64 $CudaRoot --version 13.5.0`. This resolves the fork's required components from NVIDIA's manifest and checks their SHA-256 before unpacking. It does not install a driver.

## Native build environment

The test host already had the full MSVC 14.52.37025 ARM64-host/ARM64-target tool binaries (`cl` 19.52.37029.0) and Windows SDK 10.0.22621.0. Only VS 2022 was *registered*. Use the VS 2026 Build Tools ARM64 installation on a new host, or an unpackaged copy of the same Microsoft toolset. Do not substitute the default `cl` selected by the older IDE. CMake 4.4.4 and Ninja 1.13.2 were native ARM64 executables; the server target was `basalt`, Release, SM121, `BUILD_TESTING=OFF`. No engine sources were patched.

For an unpackaged compiler, nvcc 13.5.37 rejected a bare `VC/Tools/MSVC/14.52.37025` layout with `Host compiler targets unsupported OS` even though `cl` itself ran. In a **new private directory**, expose that toolset at `VC/Tools/MSVC/14.52.37025` and the authentic `VC/Auxiliary/Build` metadata from Microsoft's [14.52.37029 VCVars package](https://download.visualstudio.microsoft.com/download/pr/aad09a18-fd5d-45d3-91e5-9fc87e932d9f/840b83a36292f9aed8850e22e31fadfad061fdfe505f31347233463c2d3b35a1/Microsoft.VisualCpp.Tools.VCVars.vsix) (SHA-256 `840b83a36292f9aed8850e22e31fadfad061fdfe505f31347233463c2d3b35a1`). Extract the `Contents/` prefix into the private root; the [VS developer-shell VC metadata](https://download.visualstudio.microsoft.com/download/pr/4aa37a90-1dc9-4507-9e7b-49134341b6c4/cb03da485bb3989f8740175f75e271c7f568c4085800046c094a70abc7161d84/payload.vsix) used alongside it has SHA-256 `cb03da485bb3989f8740175f75e271c7f568c4085800046c094a70abc7161d84`. Use that private `cl.exe` path as the CUDA host compiler. A directory junction to the real toolset suffices; no empty batch files, edits to installed files or system-wide installs are needed. The stock compiler plus original metadata configured successfully.

From the evaluation checkout, in native PowerShell, set `$Ticket` to this directory and `$CudaRoot` to the toolkit root. For a registered VS 2026 toolset:

```powershell
& "$Ticket/build.ps1" -WorkDirectory $NewWorkDirectory -CudaRoot $CudaRoot
```

For the unpackaged toolset, additionally pass `-MsvcToolsetRoot "$PrivateVs/VC/Tools/MSVC/14.52.37025" -CMakePath $Arm64CMakeExe -NinjaPath $Arm64NinjaExe`. Use a new output directory. The `build-receipt.json` identifies the actual executable and compiler. Building the binary is not a model-load result.

With the GPU slot reserved, no other model server running, and a fresh `$EvidenceDir` outside both checkouts, run from a shell with `git.exe` and `nvidia-smi.exe` on `PATH`:

```powershell
& "$ServerEnv/Scripts/python.exe" -IB -X utf8 "$Ticket/smoke.py" `
  --source "$NewWorkDirectory/src" --engine "$NewWorkDirectory/src/bin/basalt.exe" `
  --build-receipt "$NewWorkDirectory/build-receipt.json" --cuda-root $CudaRoot `
  --pack "$PackDir/Qwen3.8-FN-NVFP4-DQ6_K.basalt" --output $EvidenceDir
```

The collector checks the build receipt against the actual executable and hashes the entire pack before launch. It starts the upstream `serve.server` entry point and its native `basalt.exe --serve` child on loopback, GPU 0, one slot, `--max-context 4096 --kv int8 --vision off`. It records the effective settings separately. A process-owned Windows job handles server cleanup; the system page file and GPU carveout are not changed. See `report.json` for per-check verdicts even when the exit status is nonzero.

## What counts

Verify `/health` is loaded, `/v1/models` names the launched model, and make an actual request. Record the exact route. A successful `/v1/chat/completions` response does not establish that `/v1/completions`, a separate run-rule smoke check, works. Conversely, a failure of the text route is not a model-load failure or a demonstrated failure of [the benchmark client](../../../benchmarks/throughput/run.py), which uses the chat route. Record system commit headroom and GPU 0 carveout use separately; no page-file, firmware or driver changes between engines. No ticket 10 quality or performance claims.
