# 07: FlashInfer Windows build/import

**What to build:** Evidence that the pinned FlashInfer b12x path can build or import on Windows ARM64. A maintainer can see the exact Windows-specific fixes, successes and remaining blockers before treating the public path as a candidate.

**Blocked by:** 01.

**Status:** resolved

- [x] Build or import the pinned FlashInfer b12x path on Windows ARM64.
- [x] Record the compiler, CUDA toolkit, Python and architecture used.
- [x] Run the public tests that do not require another GPU.
- [x] Record Windows-related fixes and open blockers, including the relevant upstream pull requests.
- [x] Confirm that the import path does not require a closed MBX library.
- [x] Publish the build/import evidence for the decision gate.

## Comments

Resolved as an **import pass, not a drop-in runtime pass**. All seven release-wheel probes passed; observed process inventories were clear of known closed MBX modules. Native calibration and CUDA graph replay worked. Normal dependency resolution and the wider public suite did not pass. [Replay and upstream fixes](../windows-build/README.md) · [machine-readable result for 34 stock test groups](../windows-build/result.json).
