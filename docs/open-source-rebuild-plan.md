# Open-source replacement evaluation plan

Status: draft for steps 1–3  
Scope: decide whether FlashInfer's b12x tree or the Basalt ARM64 fork can replace the closed myllmbox pieces or the whole serving path. This is an **open-source integration/replacement** effort, not a clean-room implementation.

## Goal

Choose the shortest attributable path that either:

1. removes the closed loader, table/PLE, depth and CSF artifacts from this vLLM port, or
2. proves that a different open engine is the better product for the RTX Spark.

Do not start the 2–4 week integration until one path passes the gate below.

## Baseline

- Local vLLM port: current `main`, plus the local depth commits.
- Serving checkpoint: `nvidia/Qwen3.8-Flash-Next-FP4-Local`.
- Closed artifacts in question:
  - `libmbx_loader.so` / loader support
  - `libmbx_ple_nvme.so`, `libmbx_ple_async.so` / table library
  - `libmbx_mtp.so` / depth policy
  - `libmbx_marlin_csf.so` / Marlin CSF GPU object
- Existing public references:
  - b12x snapshot in `src/kernels/cute/device/b12x` at `05d2c43` (13 Sep 2026)
  - FlashInfer `experimental/b12x` (Apache-2.0), stable `0.7.5` or a pinned commit
  - Basalt ARM64 fork `yanmindi/basalt-arm-sm121`, branch `n1x` (MIT); PR #450 is closed, not merged
  - Emerald is Basalt for Qwen3.8-27B only; it is not a Flash-Next path

### Windows memory measurements for both engines

Run vLLM (baseline and any FlashInfer-integrated build) and Basalt one at a time with the same GPU carveout, page-file settings and workload. Record the actual context length and KV-cache size for each run; flag differences before comparing throughput.

For each engine, start sampling before launch and continue through KV-cache initialization. Save the timestamped samples in the engine's benchmark results directory. Report three points: **before model load**, **lowest observed commit headroom during model load**, and **after KV-cache allocation**. If startup fails, keep the last sample and the failing phase rather than reporting a post-KV value.

At each point record Windows `\Memory\Committed Bytes` and `\Memory\Commit Limit` from the same sample. Report **system commit headroom** as `(Commit Limit − Committed Bytes) / 2^30` GiB. Record GPU usage alongside it using the same API for both engines; label whether it covers the dedicated carveout or dedicated plus shared memory. [GPU budget](https://docs.nvidia.com/rtx-spark/rtx-spark-porting-guide/latest/uma/umacuda.html#memory-reporting) and [Windows commit headroom](https://forums.developer.nvidia.com/t/rtx-spark-on-windows-cuda-allocations-consume-system-commit-even-with-96-gib-dedicated-gpu-memory/386453/6) are distinct: low headroom alone is not evidence of SSD spill. Check paging I/O before attributing a slowdown to paging.

## Step 1 — FlashInfer b12x spike (3 working days)

Pin a FlashInfer release or commit. Record the exact version, commit, install command and licence notice.

### A1. CSF

- Use `flashinfer/experimental/b12x/_lib/quant/nvfp4_csf.py` and `csf_routing.py`.
- Test codec `0` / layout `0`, which is the port's admitted CSF domain.
- Decode at least ten real projections from layers 0, 1, 2 and 47.
- Compare byte-for-byte with the port's decoded output (`mbx_marlin_csf.py` / the CSF codec path).
- Confirm the public path loads no `marlin_csf.sm121a.cubin` and no closed CSF library.
- Record fixed/exceptions geometry, 128-row alignment, scale values and hashes.

**Pass:** 10/10 byte-identical and the numbers are stable across a second run.

### A2. PLE / table

- Use `sequence/ple`, `ple_embedding`, `ple_hash`, `engram` and `engram/_disk.py`.
- Point the public reader at the existing table map:
  `map-9745478ddb83`, 31,207,772,160 bytes.
- Validate metadata, shard bounds, checksums and at least the same 13 rows already checked against the source tensors: shards 0, 1, 127, shard boundaries and random IDs.
- Check whether the public `DiskTable` expects the same FP8E4M3/E8M0 plane layout; if not, record the exact format delta.
- Measure open/row-read latency and peak RAM before making a performance claim.

**Pass:** row data and scales match, no closed PLE DLL is loaded, and the reader is stable on Windows ARM64.

### A3. Loader

- Use `flashinfer/experimental/b12x/loader/_checkpoint.py` with the exact read-through mode; keep the q4 cache out of scope.
- Load a representative set of tensors and compare hashes against the port's `raw_reader` output.
- Test the Windows path; record whether the loader uses O_DIRECT/GDS, bounce buffers, or a Windows-specific fallback.
- Confirm no `libmbx_loader` or MBXC q4 cache is required for the shipped path.

**Pass:** tensor hashes match and the read-through path completes on Windows ARM64.

### A4. Windows/build

- Build/import FlashInfer b12x on Windows ARM64.
- Check the current main-branch fixes: #8300 (Windows import/build), #8714 (Windows file locking), #5237 (SM121).
- Record every open/closed PR that still affects Windows.
- Run the public tests that can run without a second GPU.

**No-go:** b12x is importable only on Linux, or the public CSF/PLE paths require closed MBX libraries.

## Step 2 — Basalt/Emerald bake-off (2 working days, parallel)

Use `yanmindi/basalt-arm-sm121` branch `n1x`; treat PR #450 as unmerged and experimental. Emerald is the fallback for the 27B only, not Flash-Next.

- Build on Windows ARM64 using [the fork's N1X porting notes](https://github.com/yanmindi/basalt-arm-sm121/blob/2ec7a844f9d83cda0fa579801f85cd8898a12bec/docs/arm64.md) for the MSVC/CUDA setup. Record expert residency alongside the shared memory measurements: the author observed SSD spill on the same laptop with a smaller page file. The host fence after polling a GPU-written ring is a Basalt implementation detail, not a verified PLE requirement.
- Run the Qwen3.8-Flash-Next `.basalt` pack.
- Check:
  - OpenAI-compatible API and tool calls
  - context and memory behaviour on the N1X
  - deterministic/greedy quality against the vLLM port on a small fixed prompt set
  - decode/prefill speed against the current vLLM baseline
  - no closed myllmbox artifact loaded
- Record the MIT notice and any third-party notices from the pack/engine.

**Pass:** it builds, serves Flash-Next on Windows ARM64, produces acceptable output, and has no closed dependency.

## Step 3 — Decision gate

| FlashInfer result | Basalt result | Decision |
|---|---|---|
| CSF + PLE + loader pass | either | **FlashInfer integration**; keep vLLM port |
| One or two pass | either | **Hybrid**: use FlashInfer for passed pieces; write/choose the remaining open piece |
| CSF fails, PLE/loader pass | Basalt passes | Compare hybrid vs Basalt; prefer the one preserving the port unless performance/feature parity is clearly better |
| FlashInfer fails | Basalt passes | **Basalt alternative** if its pack/quality/API are acceptable |
| Both fail | | Phased open rebuild: fixed-K depth, CSF off, then PLE/loader research |

Record the decision in a short memo with:

- pinned FlashInfer/Basalt commits or release tags
- exact test commands
- hashes/byte-comparison results
- table-map result
- performance numbers and test conditions, with both engines' phase-by-phase commit headroom and GPU usage side by side
- licence/notice changes required
- remaining blockers

## Parallel work and resource limits

- One RTX Spark GPU. Heavy model loads, PLE map reads and benchmarks are serialized; CPU unit tests can run in parallel.
- Suggested agents:
  - **A1** CSF comparison
  - **A2** PLE/table reader
  - **A3** loader and Windows import
  - **B1** Basalt build/serve
- One integrator owns the decision and the final report.
- Use isolated worktrees for agent edits; do not let multiple agents edit the shared untracked recipe tree.
- Timebox: FlashInfer 3 days, Basalt 2 days, decision on day 4. If a test is inconclusive, record the missing evidence rather than extending the spike indefinitely.

## Artifacts

- `benchmarks/results/evaluation-flashinfer-YYYYMMDD/`
- `benchmarks/results/evaluation-basalt-YYYYMMDD/`
- `docs/evaluations/flashinfer-b12x.md`
- `docs/evaluations/basalt-arm64.md`
- `docs/evaluations/decision.md`

## Risks

- FlashInfer b12x is experimental and fast-moving; pin one release/commit.
- The public CSF format may match while the Marlin integration does not.
- The PLE map may use a different plane layout than FlashInfer's Engram reader.
- The Basalt fork is unmerged and its Windows build is not a production target.
- Both paths need licence/notice updates; this is not a clean-room claim.
