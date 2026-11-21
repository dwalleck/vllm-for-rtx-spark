# 10: Basalt product and performance comparison

**What to build:** A product-level bake-off between Basalt and the vLLM baseline. A maintainer can see whether Basalt preserves the API, tool calls, context behaviour and acceptable answer quality, and whether it is within the performance gate.

**Blocked by:** 09.

**Status:** ready-for-agent

- [ ] Exercise the OpenAI-compatible API, tool calls and context behaviour.
- [ ] Run a fixed eight-prompt set covering facts, code, structured output and prose with deterministic settings.
- [ ] Judge acceptable answer equivalence, not exact token equality across the different quantized packs.
- [ ] Measure decode and prefill under the same conditions as the fresh vLLM baseline.
- [ ] Require Basalt to be no more than 10% slower than the vLLM baseline.
- [ ] Confirm no closed myllmbox artifact is loaded and record the licence/pack notices.
