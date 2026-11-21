# RTX Spark vLLM port

Vocabulary for the Windows ARM64 vLLM port and the open-source replacement work. It is not a specification.

## Language

### Provenance and replacement

**Closed artifact**:
A component that reaches this repository in binary form or only through disassembly, with no published source or stated licence.
_Avoid_: Black box, closed source

**Open-source replacement**:
A replacement built from permissively licensed public code with its notices, or a public implementation used directly.
_Avoid_: Clean room, clean-room rewrite

**Attributable path**:
A path whose files, revisions and licences can be named and checked.
_Avoid_: Clean path

### Compression and kernels

**CSF**:
The compressed scale format: a lossless encoding of NVFP4 scale planes into fixed and exception streams, independent of the kernel that consumes it.
_Avoid_: CSF kernel, Marlin CSF

**Marlin CSF**:
The closed myllmbox Marlin kernel and GPU object that consumes CSF.
_Avoid_: CSF, the CSF format

**b12x NVFP4-CSF**:
The public FlashInfer `experimental/b12x` implementation of NVFP4-CSF decoding and scale expansion.
_Avoid_: CSF, local b12x snapshot

**Local b12x snapshot**:
The vendored `src/kernels/cute/device/b12x` copy from `local-inference-lab/b12x` at `05d2c43`.
_Avoid_: b12x, FlashInfer b12x

### PLE and tables

**PLE**:
The model's n-gram embedding lookup feature.
_Avoid_: Table, table library

**Table library**:
The closed native myllmbox reader that serves the PLE table map.
_Avoid_: PLE, Engram

**Engram**:
The public FlashInfer b12x disk-table implementation for PLE/Engram tables.
_Avoid_: Table library, PLE

**Table map**:
The prepared on-disk representation of the PLE table, including its rows and scale planes.
_Avoid_: Table, PLE table

### Evaluation

**Decision gate**:
The pass/fail checkpoint that selects FlashInfer integration, a hybrid, a Basalt alternative, or a phased open rebuild.
_Avoid_: Checkpoint, go/no-go meeting
