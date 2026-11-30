# Open-source replacement evaluation

Status: ready-for-agent

## Problem Statement

The Windows ARM64 vLLM port currently depends on four closed myllmbox artifacts: the loader support, the PLE table library, the depth policy, and the Marlin CSF GPU object. The provenance work found public leads — FlashInfer's b12x tree and the Basalt ARM64 fork — but did not prove whether either is compatible with the real checkpoint, the real table map, or the Windows serving path.

Without a timeboxed, reproducible evaluation, the project risks weeks of integration on a path that cannot replace the closed artifacts, or switching to a different engine without enough evidence.

## Solution

Run a five-working-day decision spike with three outcomes:

1. **FlashInfer integration**, if the public b12x CSF, PLE/Engram and loader paths pass the compatibility and Windows checks.
2. **Basalt alternative**, if FlashInfer fails and the Basalt ARM64 fork passes the build, serving, quality and performance checks.
3. **Phased open rebuild**, if neither passes or the evidence is inconclusive after a bounded extension.

The spike produces evidence and a decision memo. It does not implement the replacement.

## User Stories

1. As a maintainer, I want a reproducible decision on FlashInfer versus Basalt, so that I do not commit weeks to the wrong path.
2. As a maintainer, I want the FlashInfer release and Basalt fork pinned to exact versions, so that the result can be repeated.
3. As a maintainer, I want the current vLLM port measured from a clean source build, so that the comparison is not distorted by an installed environment.
4. As a maintainer, I want a fresh dynamic-K7 baseline, so that the performance gate is current.
5. As a maintainer, I want the first open depth default to be fixed K=3, so that the replacement is measured rather than speculative.
6. As a maintainer, I want the public NVFP4-CSF decode compared byte-for-byte with the port's decode on ten real projections, so that a format mismatch is caught before integration.
7. As a maintainer, I want a CSF mismatch to be a hard failure unless it has a documented codec or layout explanation, so that numerical drift is not mistaken for compatibility.
8. As a maintainer, I want the existing 31 GB table map read by the public Engram/PLE path, so that the structural closed table library has a credible replacement.
9. As a maintainer, I want the table map's metadata, sampled rows and full streaming checksum checked, so that a sampled pass does not hide corruption.
10. As a maintainer, I want the public loader read-through path compared with the port's tensor reader by hash, so that weight loading is proven equivalent.
11. As a maintainer, I want the queue-based loader cache kept out of scope, so that the evaluation covers only the shipped read-through mode.
12. As a maintainer, I want the evaluation to run with closed DLLs, the CSF cubin and the closed Cython modules absent, so that the result proves independence rather than assuming it.
13. As a maintainer, I want the process module list checked, so that a hidden closed artifact is visible.
14. As a maintainer, I want the public paths to build or import on Windows ARM64, so that a Linux-only result is not treated as a replacement.
15. As a maintainer, I want the Basalt fork pinned to a commit and a model-pack digest, so that its bake-off is reproducible.
16. As a maintainer, I want Basalt quality judged by acceptable answer equivalence on a fixed prompt set, not exact token equality, so that a different quantization is not rejected for the wrong reason.
17. As a maintainer, I want Basalt's API, tool calls and context behaviour checked, so that a faster engine does not silently lose product features.
18. As a maintainer, I want the open path rejected if its mean throughput is more than 5% below dynamic K7, or if any measured cell is more than 10% below, so that a major regression is not accepted silently.
19. As a maintainer, I want Basalt accepted only if it is within 10% of the vLLM baseline, so that a fallback is not materially slower.
20. As a maintainer, I want one bounded two-day extension only when a named acceptance test has progressed, so that the spike does not drift.
21. As a maintainer, I want an inconclusive result to fall back to the phased open rebuild or the shorter remaining path, so that uncertainty does not become a default integration.
22. As a decision owner, I want a decision memo with pins, commands, hashes, performance conditions, licence changes and blockers, so that I can review the gate.
23. As a future maintainer, I want an ADR after the gate, so that the chosen path and its rejected alternatives are recorded.
24. As a licensing reviewer, I want copied or adapted FlashInfer and Basalt code to carry the correct notices and revisions, so that the open path is attributable.

## Implementation Decisions

- This is a decision-only spike. Do not integrate FlashInfer or Basalt into the serving path until the gate passes.
- Preserve the vLLM port as the primary path. Basalt is a fallback, not the default.
- Allow direct copying or adaptation of MIT and Apache-2.0 code with notices; this is an open-source integration, not a clean-room implementation.
- Exclude disassembly-derived reconstructed sources from the ship path. They may be used only as test oracles.
- The no-closed-artifact proof includes native libraries, the CSF cubin, and the closed Cython modules.
- Pin FlashInfer to the stable 0.7.5 release, or a specific commit only when a required Windows fix is absent from the tag.
- Pin Basalt to a specific commit on the ARM64 fork's `n1x` branch and a specific model-pack digest.
- Use fixed K=3 as the first open depth default; keep other depths as configuration, not gate defaults.
- CSF scope is decode only. The encoder and the q4 loader cache are out of scope.
- The existing table map is the primary PLE target. Regeneration is a later branch, not part of the five-day gate.
- The public PLE path must read the existing map; metadata, 13 representative rows and a full streaming checksum are required.
- The public loader path is exact read-through only; tensor hashes are compared against the port's reader.
- The evaluation uses one new seam: an evaluation harness with a JSON result contract and adapters for CSF, PLE, loader and the stripped-install proof.
- Performance and Basalt serving use the existing HTTP server and benchmark runner as the external seam.
- The performance gate compares against a fresh dynamic-K7 baseline: no more than 5% mean regression across the eight benchmark cells, and no cell worse than 10%.
- Basalt acceptance requires a Windows ARM64 build, Flash-Next serving, the same API/tool/context checks, acceptable equivalence on a fixed eight-prompt set, no closed dependency, and speed within 10% of the vLLM baseline.
- The timebox is five working days: three for FlashInfer, two for Basalt. A single two-day extension is allowed only when a named acceptance test has changed state or a blocker has a concrete bounded next experiment with new evidence.
- If the same blocker appears at two consecutive reviews with no new evidence, stop.
- At stop, choose the path with fewer estimated remaining engineer-days to a closed-artifact-free release, including integration and validation. If the estimates are within one day, prefer the vLLM-preserving path.
- One integrator owns the decision memo. Heavy GPU work is serialized on the single RTX Spark; independent CPU checks may run in parallel.
- The decision memo records pins, commands, hashes, map checksum, benchmark conditions, licence/notice changes, and remaining blockers.
- An ADR is written after the gate, not before.

## Testing Decisions

- Test external behaviour at the evaluation harness boundary, not adapter internals.
- The harness contract is a JSON report with pass/fail per check, evidence hashes, pinned versions and error details.
- CSF: decode at least ten real projections from layers 0, 1, 2 and 47; codec 0/layout 0; compare byte-for-byte with the port decoder; repeat once for stability. Any mismatch fails unless a documented codec/layout difference explains it.
- PLE: read the existing map; validate metadata and shard bounds; compare 13 representative rows against source tensors; stream the full map through a checksum. A sampled-only pass is insufficient.
- Loader: read a representative tensor set through the public read-through path; compare hashes with the port reader; confirm no queue-based cache is required.
- Windows: build or import the public b12x path on Windows ARM64; record the Windows-related fixes and any open blockers.
- Closed-artifact proof: launch the evaluation path from a separate tree with the closed DLLs, CSF cubin and closed Cython modules absent; enumerate the loaded modules and fail if a closed artifact appears.
- Performance: use the existing HTTP benchmark runner and the eight-cell workload set at concurrency 1 and 16; take a fresh dynamic-K7 baseline; compare the open candidate and Basalt under the same conditions.
- Basalt: use the existing OpenAI-compatible API; check tools, context and greedy/equivalence prompts; record speed and quality against the vLLM baseline.
- Prior art: the existing HTTP benchmark runner and server API tests define the external measurement style; the evaluation harness should follow the same black-box, JSON-result pattern rather than test adapter internals.

## Out of Scope

- Integrating either candidate into the serving path.
- Clean-room implementation or claims.
- CSF encoding or compression.
- The queue-based loader cache.
- Regenerating the 31 GB table map.
- A production release, packaging or installation changes.
- Dynamic draft-depth policy replacement.
- Modifying Basalt's engine or FlashInfer upstream.
- Exact token equality between Basalt and the vLLM checkpoint.
- The post-gate ADR and integration work.

## Further Notes

- The evaluation runs on one RTX Spark; model loads, map reads and benchmarks serialize. Parallel agents may work on adapters and evidence preparation, but not run heavy GPU tests concurrently.
- The baseline is a clean build from the current source tree with a recorded manifest; the installed 0.2.0 environment is only a sanity check.
- The no-closed proof at this stage is at the harness and adapter boundary. Full serving-path proof is an integration acceptance criterion, not a gate requirement for a decision-only spike.
- A passing CSF check proves format compatibility, not Marlin performance or integration. That remains an integration risk.
- A passing PLE check proves reader compatibility, not the full prefill/decode performance of the public path.
- The decision memo and the eventual ADR must use the project glossary terms: CSF, Marlin CSF, b12x NVFP4-CSF, PLE, table library, Engram, table map and closed artifact.
