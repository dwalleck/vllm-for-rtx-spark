# 02: Evaluation harness contract

**What to build:** One external seam for the evaluation. A maintainer can run the harness and receive a machine-readable report with pass/fail checks, evidence hashes, candidate pins and error details. The harness initially has no adapters; it defines the contract they must satisfy.

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] Provide a CLI with checks for CSF, PLE, loader, Windows build, stripped artifacts, baseline and Basalt.
- [ ] Emit a stable JSON report with per-check status, evidence, candidate version and failure reason.
- [ ] Use deterministic exit codes: all pass, check failed, and inconclusive/not run.
- [ ] Test the report contract and failure paths through the CLI, not adapter internals.
- [ ] Leave the adapters unimplemented; the ticket delivers only the seam and its contract.
