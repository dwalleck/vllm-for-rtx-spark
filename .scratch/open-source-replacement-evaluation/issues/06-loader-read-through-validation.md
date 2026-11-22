# 06: Loader read-through validation

**What to build:** A compatibility proof for the public loader's exact read-through mode. A maintainer can see that representative weights load with matching hashes and that the closed loader and queue-based cache are unnecessary.

**Blocked by:** 01, 02.

**Status:** resolved

- [ ] Load a representative tensor set through the public loader into CUDA weights — not achieved.
- [x] Compare tensor hashes with the port's reader — eight of eight on the separate Linux explicit-host-values control; no Windows CUDA results to compare.
- [x] Demonstrate that the queue-based MBXC loader cache is not required for the observed public CPU reads; no claim of successful Windows CUDA loading.
- [x] Run the read-through path on Windows ARM64 — attempted; public transport failed to compile before reading weights.
- [x] Confirm no closed loader library or closed Cython module appeared in the isolated process's module inventory.
- [x] Record the exact loader mode and candidate pin in the evidence.

## Comments

2026-11-22: [Results, pins and replay](../loader/README.md). Native Windows CUDA acceptance failed before the first payload. The pinned public C99 transport uses POSIX direct-I/O calls unavailable to the tested native compiler. The Linux host-value control matched all eight original tensors without a closed loader or MBXC cache. Its CPU bytes are not a CUDA pass. The representative CUDA-load box stays unchecked deliberately. No serving code or checkpoint changed.

Independent review checked the adapter and measured evidence, including the successful host-value trace; no adapter findings. Resolution records a negative native compatibility decision, not approval to integrate a loader into serving.
