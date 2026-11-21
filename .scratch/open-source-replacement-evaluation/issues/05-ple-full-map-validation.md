# 05: PLE full-map validation

**What to build:** A compatibility proof for the public Engram/PLE path against the existing 31 GB table map. A maintainer can see whether the public reader understands the actual rows and scale planes, not a synthetic fixture.

**Blocked by:** 01, 02.

**Status:** resolved

- [ ] Open the existing table map through the public PLE/Engram path — **not achieved**, not an oracle pass.
- [x] Validate metadata, shard bounds and plane geometry.
- [x] Compare 13 representative rows against the source tensors (independent packed-map oracle, both planes).
- [x] Stream the full map through a checksum and record the result.
- [x] Run the check on Windows ARM64 and confirm no closed table library is loaded (isolated environment; parent and worker module snapshots).
- [x] Record the format delta if the public reader does not accept the map.

## Comments

2026-11-21: **Evaluation complete; candidate gate failed.** [Measured result, replay and scope](../ple/README.md). The public API returned the correct table dimensions but could not open the file on native Windows. The underlying planner also addresses interleaved rows incorrectly. The first checkbox stays unchecked deliberately: no public rows were returned. Resolution records a negative decision-spike result, not readiness to integrate FlashInfer. The table and serving path were not modified.
