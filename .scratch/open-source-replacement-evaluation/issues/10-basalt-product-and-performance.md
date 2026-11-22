# 10: Basalt product and performance comparison

**What to build:** A product-level bake-off between Basalt and the vLLM baseline. A maintainer can see whether Basalt preserves the API, tool calls, context behaviour and acceptable answer quality, and whether it is within the performance gate.

**Blocked by:** 09.

**Status:** needs-info

- [x] Exercise the OpenAI-compatible API, tool calls and context behaviour.
- [x] Run a fixed eight-prompt set covering facts, code, structured output and prose with deterministic settings.
- [x] Judge acceptable answer equivalence, not exact token equality across the different quantized packs.
- [ ] Measure decode and prefill under the same conditions as the fresh vLLM baseline.
- [ ] Require Basalt to be no more than 10% slower than the vLLM baseline.
- [x] Check the known closed myllmbox identities in the isolated inputs and live module inventories; record the licence/pack notices.

## Comments

2026-11-22: [Measured evidence and replay](../basalt-product/README.md). The complete Basalt collection passed; replacement acceptance did not. Chat, tool round-trip and bounded context passed; legacy text returned HTTP 404. Strict candidate-only grade: 7/8. The vLLM reference stopped at its Windows commit preflight without generating answers; paired equivalence remains unmeasured. The unchanged benchmark rejected the first Basalt warmup (0 streamed IDs vs usage of 32); 0/8 timing cells. Ticket 03 has no full-output-eligible baseline. No 10% ratio, not a measured slowdown. A reference retry needs at least 117,711,728,640 bytes of pre-launch headroom. A speed verdict also needs matching measurement support on both engines and an eligible baseline; more headroom alone cannot fix this. Leave unchecked gates and ticket 11 blocked.

2026-11-22 08:01Z: The [guarded vLLM retry and paired answers](../basalt-product/vllm-quality-retry.json) supersede the earlier quality blocker. Both engines met seven of eight rubrics and missed the same bicycle-gearing requirement. The speed gate remains unmeasured; ticket status and the ticket 11 dependency do not change.
