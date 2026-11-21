# 08: Stripped-artifact proof

**What to build:** A proof that the evaluation path runs when the closed artifacts cannot be found. A maintainer can see the harness succeed from a separate tree with the closed DLLs, CSF cubin and closed Cython modules absent, and can inspect the loaded-module list.

**Blocked by:** 02, 04, 05, 06, 07.

**Status:** ready-for-agent

- [ ] Create a separate test tree with the closed DLLs, CSF cubin and closed Cython modules absent.
- [ ] Run the public CSF, PLE and loader adapters through the harness with those files unavailable.
- [ ] Enumerate the loaded modules and fail if a closed artifact appears.
- [ ] Record the exact removal/denial method and the module list.
- [ ] Note that this is an adapter-level proof; full serving-path proof belongs to integration.
- [ ] Publish the evidence for the decision gate.
