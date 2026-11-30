# 04: CSF byte comparison

**What to build:** A compatibility proof for the public b12x NVFP4-CSF decoder against the port's decoder. A maintainer can see whether the public format is byte-identical on real checkpoint data, without loading Marlin CSF or its cubin.

**Blocked by:** 01, 02.

**Status:** ready-for-agent

- [ ] Decode ten real projections from layers 0, 1, 2 and 47 with codec 0/layout 0.
- [ ] Compare the public b12x NVFP4-CSF output with the port decoder byte-for-byte.
- [ ] Run the comparison twice and confirm stability.
- [ ] Record fixed/exceptions geometry, 128-row alignment, scale hashes and the candidate pin.
- [ ] Confirm no Marlin CSF library or CSF cubin is loaded.
- [ ] Fail the check on any byte mismatch unless a documented codec or layout difference explains it.
