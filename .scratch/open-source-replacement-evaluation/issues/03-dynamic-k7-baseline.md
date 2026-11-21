# 03: Fresh dynamic-K7 baseline

**What to build:** A current performance reference for the vLLM port. A maintainer can compare a candidate against the same eight workload cells and know the baseline was produced on the pinned clean build.

**Blocked by:** 01.

**Status:** ready-for-agent

- [ ] Run the existing benchmark runner on the clean baseline with dynamic K=7.
- [ ] Cover Mixed, Code, Structured and Prose at concurrency 1 and 16.
- [ ] Record the server configuration, model, commit, GPU, benchmark command and result files.
- [ ] Verify that the run completed and that the result is eligible under the benchmark's own rules.
- [ ] Publish the baseline result as evidence for the decision gate.
