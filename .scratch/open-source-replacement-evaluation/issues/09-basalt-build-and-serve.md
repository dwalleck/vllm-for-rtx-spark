# 09: Basalt build and serve

**What to build:** A working Basalt ARM64 fork on Windows ARM64 serving Qwen3.8-Flash-Next. A maintainer can see that the fallback candidate builds, loads the pinned model pack and answers a request without a closed myllmbox artifact.

**Blocked by:** 01.

**Status:** resolved

- [x] Build the pinned Basalt `n1x` commit on Windows ARM64 with MSVC 19.52 and CUDA 13.5 (Release, SM121).
- [x] Load the pinned, SHA-256-verified Qwen3.8-Flash-Next `.basalt` pack.
- [x] Start the OpenAI-compatible server, confirm loaded health and model identity, and generate a real **chat** completion.
- [x] Record the build environment, source commit, executable and pack digests, and effective server configuration.
- [x] Check for known closed myllmbox identities in the source and venv, and the live server and engine inventories.
- [x] Publish [build/serve results, memory samples, module inventories and replay instructions](../basalt-serve/README.md).

## Comments

2026-11-22: Build, load and chat generation passed; the additional run-rule `POST /v1/completions` smoke **failed (HTTP 404)**. This is a measured API gap in the pinned fork, not a model-load failure. `POST /v1/chat/completions` returned `4`; both health and model listing returned 200. No known closed identity was observed within the stated scope. Independent review reconciled the build and pack hashes, live child identity, HTTP responses and all 37 memory samples. No performance or quality verdict; ticket 10 and the fresh vLLM baseline remain separate.
