# Ticket 03: dynamic-K7 baseline conditions

## Retry: eight throughput cells measured; full-output gate not met

On 2026-11-21 the same verified wheel, profile, checkpoint and pagefile policy passed `/health`, model identification and a real completion. Existing cache directories were reused. The worker confirmed dynamic K=3–7. The runner exited 0 with `completed_benchmark_with_output_ceiling_truncation`. All 16 windows had valid token counts and their individual result files matched the recorded SHA-256s. Each window had at least one output hit the 512-token ceiling, so none was full-output eligible. The receipt extractor rejected the report. These rates describe the capped workload; they are not a full-output comparison or a quality pass.

| Workload | Concurrency 1, tok/s | Concurrency 16, aggregate tok/s |
|---|---:|---:|
| Mixed | 68.025 | 224.475 |
| Code | 62.375 | 308.125 |
| Structured | 49.200 | 248.975 |
| Prose | 43.650 | 230.075 |

Rates are the arithmetic mean of two 20-second windows per cell. The 203 startup samples used the same counters as attempt 1. Windows commit limit at all three points below was 135,821,451,264 bytes. The post-KV sample was taken after server readiness.

| Sample (UTC) | Committed bytes | Headroom bytes | GPU 0 framebuffer used (MiB of 98,304) |
|---|---:|---:|---:|
| Pre-launch 15:19:18.503 | 15,398,359,040 | 120,423,092,224 | 1,392 |
| Lowest observed startup headroom 15:26:13.040 | 130,962,604,032 | 4,858,847,232 | 94,779 |
| Post-KV 15:26:19.275 | 130,635,673,600 | 5,185,777,664 | 94,779 |

External evidence: `evidence/03-run-20261121T151916Z/`. SHA-256: `benchmark/result.json` = `185e60bbe774196b36da4216e0ded54300ea7fb5309b7f017a3645a17a826582`; `memory.csv` = `7898101f0a115598bd6179918c8ef7e5df4e321af3b3c7ccb41a8ffa4415a4cd`; `server.log` = `603da8cb97ee867fc3b25dce752e6edfc92c1b85e23d00e7fecd89d6536a9b2a`; `attempt.json` = `5e4706fd408144bda9df34076b6884997be3967f06658f084f324dd86d3bf1f3`.

## First attempt: blocked during warmup (2026-11-21)

**No eligible throughput baseline.** The isolated `58e51e75bbe45792a6590eb0c3eba80d087fa14345e43409f9a0683378ada7de` wheel loaded the pinned model. The worker logged dynamic depth 3–7, 71.35 GiB for model loading, a 16.76 GiB KV reservation, and capacity of 959,473 tokens with a 409,600-token request limit. The last logged phase was Qwen GDN Triton kernel warmup. Before `/health` succeeded the driver stopped its server tree because sampled Windows system commit headroom fell below its 2 GiB safety floor. This was a **driver safety stop**, not an observed CUDA OOM or proof the model cannot serve. No completion, post-readiness sample or benchmark result exists (0/8 cells). The ticket stays open.

| Sample (UTC) | Windows committed bytes | Windows commit limit bytes | Headroom bytes | GPU 0 framebuffer used (MiB of 98,304) |
|---|---:|---:|---:|---:|
| Pre-launch 07:58:06.460 | 30,658,093,056 | 135,821,451,264 | 105,163,358,208 | 1,763 |
| Lowest observed during startup 08:04:13.074 | 138,009,673,728 | 138,071,674,880 | 62,001,152 | 79,668 |
| Last before teardown 08:04:15.201 | 138,092,687,360 | 139,154,771,968 | 1,062,084,608 | 95,486 |

Driver 621.14, Windows ARM64 10.0.28000, Performance power plan. Pagefile policy was unchanged (98,304 MiB initial, 131,072 MiB maximum; 98,304 MiB allocated at preflight). The observed commit limit increased during startup. The GPU metric excludes shared memory and measures the whole device, not just vLLM. The minimum is from 178 discrete samples, not inferred from the final sample.

External evidence under `evidence/03-run-20261121T075804Z` in the run archive:

| Artifact | SHA-256 |
|---|---|
| `memory.csv` | `303263a0c5edf34dd54de8c261f6943b6701721cc51c2083009034c8530dae1b` |
| `server.log` | `7330f91e87f06a9cdffebe9b311a83446605859ab498670b8830f3b88b99822e` |
| `attempt.json` | `f0e27e3a4b2606838f20277a964e39f20d3a4e415f8e19f3a37240a96accaff9` |

## Reproduction

Use the clean wheel and source revision in [the historical build receipt](../baseline-replay/historical-build.json), not a release wheel or the installed 0.2.0 serving environment. Verify its SHA-256 before installation. In a new native CPython 3.13.18 environment, use `uv pip install --python <env-python> --only-binary :all: --extra-index-url https://pypi.nvidia.com/nvtorch_oot/ --index-strategy unsafe-best-match -r requirements/runtime.txt -r requirements/runtime-vendor.txt <verified-wheel>` and `uv pip check --python <env-python>`. Use those requirements from the pinned port tree. The 03 run installed the 99 pinned dependencies plus the clean wheel. The benchmark client is a separate process with `benchmarks/requirements.txt` installed.

On native Windows ARM64 select the ticket 01 MSVC, SDK and CUDA toolkit in the server process environment. Set `CUDA_HOME` and `CUDA_PATH` to that toolkit, `VLLM_CUDART_SO_PATH` to the serving environment's `Lib/site-packages/torch/lib/cudart64_13.dll`, and put the server `Scripts`, Torch `lib`, toolkit `bin` and `bin/arm64` on `PATH`. Use separate, initially empty vLLM, Triton, FlashInfer and TorchInductor cache roots (`VLLM_RTX_SPARK_CACHE`, `VLLM_CACHE_ROOT`, `TRITON_CACHE_DIR`, `FLASHINFER_WORKSPACE_BASE`, `TORCHINDUCTOR_CACHE_DIR`). Set `MBX_PLE_NVME_DIR` to the existing NVMe cache containing `map-9745478ddb83` (31,207,772,160 bytes), not a newly generated map. Redirect `MBX_DEPTH_STATS` and `MBX_DEPTH_STEPTIME` into the new evidence directory. Leave model, KV, depth and pagefile settings unchanged.

Reserve GPU 0 and loopback port 8000. Before launching, run `sample-memory.ps1 -OutputCsv <new.csv> -StopFile <new-stop-path>` in a separate PowerShell process. Wait for a data row. It captures Windows committed bytes and commit limit together, then GPU 0 dedicated framebuffer usage via `nvidia-smi`; shared GPU memory is not included. Headroom GiB = `(commit_limit_bytes - committed_bytes) / 2^30`. Preserve UTC launch/readiness times. Report the last pre-launch row, the minimum observed headroom during startup, and the first sample after readiness; if startup fails, report the failure phase and last row instead. Create the stop file to end sampling. Sampling is discrete and cannot establish an instantaneous peak.

Follow the [pinned launch and eight-cell benchmark commands](../baseline-and-candidate-pins.md#single-gpu-baseline-and-benchmark-replay-not-run). Keep the server on the pinned local model (`HF_HUB_OFFLINE=1`) and ticket 01 port tree with `CUDA_VISIBLE_DEVICES=0`. Require `/health`, the expected ID from `/v1/models`, and a nonempty real completion before `--execute`. Use a new output directory. Preserve the raw client results, server log and telemetry outside Git; stop only the server and workers owned by the run. For a completed measurement, run `python extract-receipt.py <results-directory>` with the client interpreter. The runner distinguishes token-rate validity from eligibility for full-output comparison; a capped or failed run is not an unqualified baseline.
