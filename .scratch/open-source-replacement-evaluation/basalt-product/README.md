# Ticket 10: Basalt as a vLLM replacement

**Reference arm — no paired quality result.** The pinned vLLM wheel and model inputs verified. Windows reported 109,381,263,360 bytes of pre-launch headroom. The launcher required 117,384,798,208 (historical **post-ready** charge plus 2 GiB) and stopped before starting the model. Both owned jobs drained; there was no HTTP result on this arm. Independent review of ticket 03’s 203 samples found the lowest headroom **before** readiness. The replay command now requires 117,711,728,640 bytes (historical peak observed charge plus 2 GiB); at the recorded headroom it would also refuse, short by 8,330,465,280 bytes. No page-file or carveout change was made.

**Throughput gate — unmeasured, not 0 tok/s.** The unchanged client requested streamed token IDs. Basalt returned HTTP 200, text, `[DONE]` and usage of 32 generated tokens, but zero token IDs. The first mixed/c1 warmup failed the count contract; the runner stopped before any of the eight cells. Ticket 03's vLLM retry has 16 valid exact-count windows but zero eligible for the full-output comparison (140/148 responses hit the cap). No matched prefill/decode ratio or 10% verdict follows. The final Basalt replay's separate single-request diagnostic reported 32 cached + 7 newly processed prompt tokens (37.7 ms prefill), 32 generated tokens (346.5 ms decode), and 458 ms client wall time. It is **not** the throughput benchmark.

**Quality — candidate only.** On the first completed eight-answer set all replies were HTTP 200 with `finish_reason: stop`. Against the pinned rubrics: capitals, boiling, stable deduplication, SQL zero-count customers, the inventory JSON, the schedule JSON and the order-delay note passed. The bicycle explanation said one must pedal “much faster to move the same distance”: this confuses cadence with pedal revolutions per unit distance unless speed is held constant. **7/8 under strict independent grading**. Python and SQL were inspected, not executed. No token-by-token comparison or vLLM equivalence claim.

**Product behavior.** The final run reproduced all eight answers and completed 19 probes. Chat and ordinary SSE worked. With `tool_choice: auto`, the model selected `lookup_parcel`, supplied the requested typed arguments and consumed the returned `LIME-592` code. It recalled `MINT-7462` from the original user turn despite a distractor. A 4,256-token prompt plus 16 output tokens got HTTP 400 against the configured 4,096-token context, not silent truncation. Legacy `/v1/completions` returned 404. Stream usage appeared on the finish-choice chunk, not on a separate usage-only chunk. This is partial OpenAI compatibility, not drop-in parity.

**Memory and artifact identity.** Across 50 final samples, commit headroom went from 100.65 GiB before load to 16.00 GiB at ready and reached a minimum of 15.61 GiB during product checks. GPU 0 framebuffer usage at those points was 3,685, 75,409 and 75,430 MiB, respectively, of 98,304 MiB; these device-wide readings exclude shared GPU memory. All 24,576 expert slots were reported resident on the GPU at ready. No known closed myllmbox filename appeared in the 1,302 checkout or 1,476 private-venv entries, the ready/post-client native and Python module inventories, or the server’s Python import/open audit. This does not exclude renamed files, transient native loads or untraced CUDA driver loads. The owned server job drained to zero.

Residency comes from the native log, not the slot capacity alone: `pre-filled 24576 of 24576 slots` and `2.65 GiB of experts in RAM (page-locked), 24576 in the GPU cache` (raw `engine.log` SHA-256 `8380014dcefd43460768585ed6bf530e0f929498aad1f65b1f021d397e30382b`).

[Compressed observations](observations.json.gz) contain the requests, responses, benchmark failure, model and wheel pins, inventories, telemetry and original SHA-256s (gzip SHA-256 `41a2db22ab335cd9a55d43e407ea772063fffbda83f49fbe5f69084809af7cda`). Final raw Basalt report `4f56fef9037449bf2cf72b1571ef78bdbcf2ab85636cbbfefc9426886d298e0d`; blocked vLLM report `764c7ed28b0dec2636eb6e9aa321809ad3e71630d07b4a01fffb9f9e83276cfc`. `passed: true` in the final Basalt wrapper means **evidence collection** succeeded, not that Basalt passed the replacement gate.

## Repeat the comparison

Reserve the single GPU; run one engine at a time on loopback. Do not change the Windows page file or GPU carveout between arms. Use the [09 native build and pack verification](../basalt-serve/README.md) for Basalt and the [01 clean wheel and checkpoint](../baseline-and-candidate-pins.md) for vLLM. `$ClientPython` is a native Python interpreter with `benchmarks/requirements.txt` installed; the HTTP client does not import either serving engine. Use new evidence directories outside the evaluation worktree. Keep the full responses, server logs, process inventories and timestamped memory readings there.

```powershell
& "$ServerEnv/Scripts/python.exe" -IB -X utf8 "$Ticket09/smoke.py" `
  --source "$Build/src" --engine "$Build/src/bin/basalt.exe" --build-receipt "$Build/build-receipt.json" `
  --cuda-root $CudaRoot --pack "$PackDir/Qwen3.8-FN-NVFP4-DQ6_K.basalt" `
  --product-python $ClientPython --output $NewBasaltEvidence
```

The Basalt test uses all eight supported slots, `--slot-full-context --max-context 4096 --kv int8 --vision off`. This is not the vLLM scheduler or cache configuration: that arm permits 16 sequences, 409,600 tokens, and uses an 18,000,000,000-byte FP8 KV budget. Concurrency in the benchmark is the **client** count, not a claim about equally many active engine slots. The pack digest is computed before launch and may warm the filesystem cache. The collector verifies live PID, executable and model identity, and samples system commit and GPU 0 framebuffer throughout the HTTP clients. No prompt, stream, token-count or route shim is applied. A runner failure is a result, not permission to replace exact timed token IDs with `usage`, words, characters or server counters.

For the quality reference, release Basalt's lease first, then reserve the GPU again. On the measured host, run with the already provisioned ticket 03 inputs:

```powershell
& "$HOME/sb03/serve/Scripts/python.exe" -IB -X utf8 "$Ticket10/vllm_reference.py" --output $NewVllmEvidence
```

This launcher uses the verified ticket 03 wheel, checkpoint revision, dynamic-depth profile and existing compile caches. It checks that pre-launch headroom covers the previously observed commit charge plus the 2 GiB safety margin; it does not lower the floor or reconfigure the host. A pre-launch stop means there is no paired quality result. Both arms use the same [eight prompts, decoding settings and scoring criteria](quality.json), pinned before scoring at `10f52cb47a49d1086e40d3fdc84796f504bb6d7a`. A response collected or a JSON schema accepted is not by itself an acceptable answer.

## Redistribution boundary

No engine binary, checkpoint, or third-party implementation is included in this receipt. For the measured revision:

- [Basalt MIT](https://github.com/yanmindi/basalt-arm-sm121/blob/2ec7a844f9d83cda0fa579801f85cd8898a12bec/LICENSE): copyright © 2026 Jesús Gulfo; retain copyright and permission notice with copies or substantial portions. On-disk SHA-256 `93e7240a1399b9cea1a65918ea14baea87d4f1fea60262afaaefca081a80df15`.
- Carry the complete [THIRD_PARTY_LICENSES](https://github.com/yanmindi/basalt-arm-sm121/blob/2ec7a844f9d83cda0fa579801f85cd8898a12bec/THIRD_PARTY_LICENSES) for distributed engine components (local SHA-256 `9a7f32ba41713cc88bfac34d906e850e92224a9ecb634664f79a93903ac07202`). MIT notices include Strata, Project Maya, ggml/llama.cpp, gguf-py, stb_image and DeepSeek chat encoding. Infernix adapted kernels and ninfer attribution are covered by the bundled Apache-2.0 terms; retain notices, supply the licence, mark modifications and carry applicable NOTICE attributions. The FFmpeg entry describes optional runtime-loaded video libraries, not bundled FFmpeg; review LGPL/GPL obligations for the actual video distribution.
- The [model publisher’s separate Qwen Community License 1.0](https://huggingface.co/jesdga/Qwen3.8-Flash-Next-Basalt/raw/fc721830e519ab52012d372e89b90d9a7df30ff2/LICENSE) is **not MIT**. Include the Qwen copyright and permission notice with copies/substantial portions. Commercial products or services above 100 million monthly active users **or** US$20 million monthly revenue must prominently display the respective model name. Licensees or affiliates conducting a Model as a Service or AI Work Assistant business need a separate licence before commercial use, subject to the stated internal-use exception. A local evaluation is not clearance to redistribute weights or offer an endpoint.
