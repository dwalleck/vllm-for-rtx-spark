# 01: Baseline and candidate pins

**What to build:** A reproducible baseline and an exact record of the candidate versions. The maintainer can see which source tree, FlashInfer release and Basalt commit/pack the evaluation used, without relying on a manually patched environment.

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] Record a source-tree manifest for the current port, including the untracked active recipe and the local depth commits.
- [ ] Build a clean baseline from source; record the build command and environment.
- [ ] Pin FlashInfer to stable `0.7.5`; record the tag, commit, install command and any Windows-specific follow-up.
- [ ] Pin the Basalt ARM64 fork to a specific `n1x` commit and the Flash-Next model pack to a digest.
- [ ] Record the licence and notice obligations for both candidates.
- [ ] Record the one-GPU test environment and the baseline benchmark command.
