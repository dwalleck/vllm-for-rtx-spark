# 08: Stripped-artifact proof

**What to build:** A proof that the evaluation path runs when the closed artifacts cannot be found. A maintainer can see the harness succeed from a separate tree with the closed DLLs, CSF cubin and closed Cython modules absent, and can inspect the loaded-module list.

**Blocked by:** 02, 04, 05, 06, 07.

**Status:** resolved

- [x] Export a separate tree without the closed DLLs, CSF cubin or closed Cython modules.
- [x] Run all three real public adapter attempts from that tree on Windows ARM64.
- [x] Enumerate native and Python modules, including the nested PLE worker; exercise the closed-identity and foreign-search-root controls.
- [x] Publish the [removal method, inventories and replay](../stripped/README.md).
- [x] Limit the result to adapter-level execution; no serving process was tested.
- [x] Publish the [machine-readable decision evidence](../stripped/result.json).

## Comments

Measured source `604156995f9ddfc2c32d8d7eda4fd884120b7a97`. Isolation passed for all four processes. CSF returned 20 byte-identical outputs over ten projections. PLE and loader failed to build the pinned public transport before returning any data. Resolution records the negative three-adapter compatibility decision, not approval to replace the serving stack. Independent review verified the 14 exported files, all 17 child receipts, prior-ticket comparisons and the distinction between an unfamiliar DLL search path and a closed identity.
