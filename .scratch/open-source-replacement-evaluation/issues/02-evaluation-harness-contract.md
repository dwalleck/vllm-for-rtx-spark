# 02: Evaluation harness contract

**What to build:** One external seam for the evaluation. A maintainer can run the harness and receive a machine-readable report with pass/fail checks, evidence hashes, candidate pins and error details. The harness initially has no adapters; it defines the contract they must satisfy.

**Blocked by:** None (can start immediately).

**Status:** resolved

- [x] Provide a CLI with checks for CSF, PLE, loader, Windows build, stripped artifacts, baseline and Basalt.
- [x] Emit a stable JSON report with per-check status, evidence, candidate version and failure reason.
- [x] Use deterministic exit codes: all pass, check failed, and inconclusive/not run.
- [x] Test the report contract and failure paths through the CLI, not adapter internals.
- [x] Leave the adapters unimplemented; the ticket delivers only the seam and its contract.

## Comments

2026-11-21: `00687846a6` defines the contract; `48b167e6ab` addresses the Windows input and report-capture review findings. Six CLI tests, 18 benchmark tests total. A valid selection exits 3 until an adapter supplies evidence. The all-pass branch is defined, not observed against a candidate.

Full CPU regression inventory on the installed runtime: 263 tests, 57 skipped, no failures across two isolated processes. All six RoPE cases ran separately with normal device discovery; the tests assert CUDA is not initialized. Single-process discovery still has an existing checkout/installed-package alias collision. This is harness regression evidence, not a clean vLLM build or a candidate evaluation.
