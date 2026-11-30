# 09: Basalt build and serve

**What to build:** A working Basalt ARM64 fork on Windows ARM64 serving Qwen3.8-Flash-Next. A maintainer can see that the fallback candidate builds, loads the pinned model pack and answers a request without a closed myllmbox artifact.

**Blocked by:** 01.

**Status:** ready-for-agent

- [ ] Build the pinned Basalt `n1x` commit on Windows ARM64 with the documented toolchain.
- [ ] Load the pinned Qwen3.8-Flash-Next `.basalt` pack.
- [ ] Start the OpenAI-compatible server and complete a health check and a completion.
- [ ] Record the build environment, commit, pack digest and server configuration.
- [ ] Confirm no closed myllmbox artifact is loaded.
- [ ] Publish the build/serve evidence for the bake-off.
