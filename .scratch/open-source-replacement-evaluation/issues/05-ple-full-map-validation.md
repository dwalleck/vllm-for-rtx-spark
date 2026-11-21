# 05: PLE full-map validation

**What to build:** A compatibility proof for the public Engram/PLE path against the existing 31 GB table map. A maintainer can see whether the public reader understands the actual rows and scale planes, not a synthetic fixture.

**Blocked by:** 01, 02.

**Status:** ready-for-agent

- [ ] Open the existing table map through the public PLE/Engram path.
- [ ] Validate metadata, shard bounds and plane geometry.
- [ ] Compare 13 representative rows against the source tensors: shards 0, 1, 127, shard boundaries and random IDs.
- [ ] Stream the full map through a checksum and record the result.
- [ ] Run the check on Windows ARM64 and confirm no closed table library is loaded.
- [ ] Record the format delta if the public reader does not accept the map.
