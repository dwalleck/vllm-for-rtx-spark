# 04: CSF byte comparison

**What to build:** A compatibility proof for the public b12x NVFP4-CSF decoder against the port's decoder. A maintainer can see whether the public format is byte-identical on real checkpoint data, without loading Marlin CSF or its cubin.

**Blocked by:** 01, 02.

**Status:** resolved

- [x] Decode ten real projections from layers 0, 1, 2 and 47 with codec 0/layout 0.
- [x] Compare the public b12x NVFP4-CSF output with the port decoder byte-for-byte.
- [x] Run the comparison twice and confirm stability.
- [x] Record fixed/exceptions geometry, 128-row alignment, scale hashes and the candidate pin.
- [x] Confirm no Marlin CSF library or CSF cubin is loaded.
- [x] Fail the check on any byte mismatch unless a documented codec or layout difference explains it.

## Comments

2026-11-21: [Reproduction, receipts and scope](../csf/README.md). All ten real expert projections matched; two independent CUDA processes each ran two passes, with identical scale digests. File-open traces found no closed Marlin CSF library or cubin. Independent review reproduced all ten oracle digests from the checkpoint; `83c364357f` addresses the review finding on standard HF blob symlinks. This is a format pass only, not native Windows build, serving, or performance evidence.
