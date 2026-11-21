# 01: Baseline and candidate pins

**What to build:** A reproducible baseline and an exact record of the candidate versions. The maintainer can see which source tree, FlashInfer release and Basalt commit/pack the evaluation used, without relying on a manually patched environment.

**Blocked by:** None (can start immediately).

**Status:** resolved

- [x] Record a source-tree manifest for the current port, including the untracked active recipe and the local depth commits.
- [x] Build a clean baseline from source; record the build command and environment.
- [x] Pin FlashInfer to stable `0.7.5`; record the tag, commit, install command and any Windows-specific follow-up.
- [x] Pin the Basalt ARM64 fork to a specific `n1x` commit and the Flash-Next model pack to a digest.
- [x] Record the licence and notice obligations for both candidates.
- [x] Record the one-GPU test environment and the baseline benchmark command.

## Comments

2026-11-21: [Source manifest, candidate pins, licences and benchmark command](../baseline-and-candidate-pins.md). The [wheel receipt](../baseline-replay/historical-build.json) records the clean build from `39953840fc`, including both ARM64 extensions. All 8,020 wheel entries passed offline validation. The [portable replay](../baseline-replay/replay.ps1) was verified through `-PrepareOnly`; no second wheel build is claimed. The Basalt pack SHA-256 is the publisher's pin, not a downloaded-pack verification. Serving and throughput remain untested.
