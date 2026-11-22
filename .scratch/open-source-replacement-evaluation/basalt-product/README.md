# Ticket 10: Basalt as a vLLM replacement

**Reference arm — no paired quality result.** The pinned vLLM wheel and model inputs verified. Windows reported 109,381,263,360 bytes of pre-launch headroom. The launcher required 117,384,798,208 (historical **post-ready** charge plus 2 GiB) and stopped before starting the model. Both owned jobs drained; there was no HTTP result on this arm. Independent review of ticket 03’s 203 samples found the lowest headroom **before** readiness. The replay command now requires 117,711,728,640 bytes (historical peak observed charge plus 2 GiB); at the recorded headroom it would also refuse, short by 8,330,465,280 bytes. No page-file or carveout change was made.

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
