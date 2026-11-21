# 06: Loader read-through validation

**What to build:** A compatibility proof for the public loader's exact read-through mode. A maintainer can see that representative weights load with matching hashes and that the closed loader and queue-based cache are unnecessary.

**Blocked by:** 01, 02.

**Status:** ready-for-agent

- [ ] Load a representative tensor set through the public loader in read-through mode.
- [ ] Compare tensor hashes with the port's reader.
- [ ] Demonstrate that the queue-based loader cache is not required.
- [ ] Run the read-through path on Windows ARM64.
- [ ] Confirm no closed loader library or closed Cython module is loaded.
- [ ] Record the exact loader mode and candidate pin in the evidence.
