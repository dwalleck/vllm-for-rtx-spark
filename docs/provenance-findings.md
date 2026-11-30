# Provenance findings for vllm-for-rtx-spark

Investigation date: 14 November 2026. Scope: where the code and binaries in this repository come from, who owns them, and what would be needed to rebuild the project on verifiable sources.

A diagram of the supply chain is at https://claude.ai/artifact/N3vNngJepM3ZGEE3uRpqg5 (private page).

## Summary

- Most of the stack traces to public, licensed repositories: vLLM, b12x, FlashInfer, and a handful of pinned commits from other projects.
- A large share reaches this repository only by way of one Docker image, `myllmbox/qwen38-flash-next-vllm:v5.3.1`, whose build source is not published.
- Four pieces derive from closed binaries with no published source and no stated licence: the Marlin CSF GPU object, the depth library, the table library, and the loader. Three of those were reconstructed here by disassembly.
- The b12x kernel source (438 files) is byte-identical to a public Apache-2.0 commit, so myllmbox did not modify it.
- No evidence of leaked private NVIDIA code was found. One NVIDIA licence concern exists: a runtime shim that cites disassembly of NVIDIA's CuTe DSL wrappers.
- Several attribution gaps exist, the largest being FlashInfer and its KDA kernels, which are vendored without their licence or notice files.
- The b12x code already in this repository contains open modules covering the same function as the closed table library. That is the most promising route to replacing the reverse-engineered code, and it has not been tested.
- The recommended first step is an output baseline and diff harness, so that every later source swap can be checked. The full sequence is under "Revised order of work".

## How this was checked

| Check | Method |
|---|---|
| Repository contents | Read the manifests, lock file, notices, requirements and source headers in this working tree |
| Upstream repositories | Public GitHub API and raw file fetches |
| Docker image | Pulled only the manifest and config blob from Docker Hub (not the 10 GB of layers) and read the recorded build history |
| Base image identity | Compared layer digests against the official `vllm/vllm-openai:v0.32.0` arm64 manifest |
| b12x identity | Cloned the archived repository, hashed all 438 local files, and scored upstream commits by exact blob match |
| Forum thread | Read all 14 posts through the forum's JSON endpoint |

Not done: the image layers were not downloaded, no binary was inspected or rebuilt, the test suite was not run, and no performance measurement was taken.

## The chain of projects and people

### Timeline

| Date | Event |
|---|---|
| 12 May 2026 | `NVlabs/kda` created |
| 28 May 2026 | `humanfia` GitHub organisation created |
| 1 Sep 2026 | `myllmbox/qwen38-flash-next-recipe` created |
| 13 Sep 2026 | b12x commit `05d2c43b` merged (the snapshot used here) |
| 22 Sep 2026 | FlashInfer v0.7 announcement post |
| 6 Oct 2026 | Last code commit to `local-inference-lab/b12x`; development moves to FlashInfer |
| 23 Oct 2026 | myllmbox v5.3.1 commit and image build |
| 27 Oct 2026 | First commit here, and the announcement on NVIDIA's RTX Spark forum |
| 4 Nov 2026 | Latest commit in this repository's history (24 commits in nine days) |
| 5 Nov 2026 | Fused FP8 kernel posted to the forum thread |

### Who is who

| Name | What it is | Role here |
|---|---|---|
| `vllm-project/vllm` | Upstream inference engine, Apache-2.0 | Base, version 0.32.0 |
| `local-inference-lab/b12x` | Community kernel project, Apache-2.0, archived. One account (`lukealonso`) has 1,126 commits, `voipmonitor` 220 | Source of the b12x kernels |
| `flashinfer-ai/flashinfer` | Kernel library, Apache-2.0. Four of six public members list NVIDIA as their company | Vendored at 0.7.0.post1; now the home of b12x |
| `NVlabs/kda` | NVIDIA Research's "Kernel Design Agents" project | Source of the Kimi Delta Attention kernels inside FlashInfer |
| `humanfia` | Organisation with the bio "We build the flow around the agents" | Original author of those kernels; the cited repositories are no longer public |
| `myllmbox` | GitHub organisation with no public members. One account (`bilikaz`, display name "vr8vr8") has 33 of 34 commits on the recipe repository | Patches, the b12x snapshot, and the closed binaries |
| `Alssndr0` | Outside contributor to myllmbox | Two-stage draft head, Apache-2.0 per the myllmbox README |
| `Monash-Neurology-AI-inference-lab` | Forum user Michael Valente's organisation | Fused FP8 kernel, Apache-2.0 |
| `devjeonghwan` | Owner of this repository | Windows ARM64 port and the reconstructed native sources |

## The myllmbox image

The recipe repository at v5.3.1 is 282 KB: a README, `recipe.yaml`, four shell scripts and two small patches. It contains no kernels, no CUDA source and no Dockerfile. `recipe.yaml` points at the Docker image.

What the image metadata shows:

- The pinned digest `sha256:ed5df971…` in `sources.lock.json` matches the `v5.3.1` tag on Docker Hub.
- The first 40 layers are byte-identical to the official `vllm/vllm-openai:v0.32.0` arm64 image.
- myllmbox adds 9 layers totalling about 9.8 MB, built 23 October 2026.
- Those layers copy from a private build context: `/src/overlays-rssm032/`, about 20 scripts under `/src/patches/`, `docker/b12x/`, `docker/draft/`.
- `libmbx_loader.so`, `libmbx_mtp.so` and `libmbx_marlin_csf.so` are copied in prebuilt. The two PLE libraries come from a build stage with no published source.

What the myllmbox README says about licensing: "Kit scripts and image patches: MIT. The table library is distributed in binary form inside the image." It lists the loader, the Marlin MoE kernel and the depth library as binaries. GitHub detects no licence file on the recipe repository.

The upstream recipe runs the image with `--security-opt seccomp=unconfined`, "required by the image's table reader". Upstream has since published v5.4 (27 October 2026); this repository pins v5.3.1.

## How the port was assembled

The author's stated goal was a native Windows ARM64 version of the myllmbox recipe: "based on vLLM 0.32.0 and myllmbox's v5.3.1 recipe". The work reached this repository by four routes, which carry different risks.

| Route | What came this way | Disassembly involved |
|---|---|---|
| Built from upstream source | vLLM 0.32.0, the pinned third-party commits, the fused FP8 kernel | No |
| Unpacked from the image and copied | b12x source, the patched Python, the draft-head basis file, the `vllm-kernels` tree | No; these are readable files |
| Extracted from a binary and carried unchanged | The Marlin CSF GPU object, taken out of `libmbx_marlin_csf.so` | No; GPU code does not depend on the operating system, so only the host wrapper was rebuilt |
| Reconstructed from compiled libraries | `mbx_mtp.cpp`, `nvme.cpp`, `async.cpp` (from myllmbox's Linux libraries) and the CuTe runtime shim (from NVIDIA's CuTe DSL 4.8.1 wrappers) | Yes |

Two steps sit behind this one. Before the port, myllmbox made changes to the Apache-2.0 Marlin kernel and shipped them only as a binary, alongside its own binary-only loader, depth library and table library. The scripts that apply myllmbox's Python patches are also private, although the patched result is readable inside the image.

Two points here are inference. Authorship of the closed binaries is attributed to `bilikaz` because he has 33 of the 34 commits on the recipe repository and the organisation lists no public members; nothing in the image names an author. The `vllm-kernels` tree most likely came from the official vLLM base layers, since myllmbox's own layers total only 9.8 MB, but that was not traced.

About the port's author: of his 117 public pull requests, the Windows ARM64 ones start in July 2025 and continue through November 2026, mostly in `bytedeco/javacpp` and `javacpp-presets`, with others against `openjdk/jextract`. This repository has 24 commits over nine days, all by him, with no AI co-author trailers and no agent configuration files. The myllmbox v5.3.1 commit carries a "Co-Authored-By: Claude" trailer.

## Component provenance

### Clean: public source, licence known

| Component | Source | Notes |
|---|---|---|
| vLLM 0.32.0 | `vllm-project/vllm` | Built from upstream and patched locally |
| b12x kernel source | `local-inference-lab/b12x` at `05d2c43b35c81e18743b9e30e377fde1d49e2a8c` | All 438 files byte-identical; see below |
| Fused FP8 kernel | `Monash-Neurology-AI-inference-lab/rtx-spark-fp8-kernel` at `b2de7164` | `NOTICE` names holder, source, revision, licence and changes |
| Backported vLLM pull requests | Recorded in `sources.lock.json` | Includes one closed, unmerged pull request, labelled as such |
| Windows compatibility, DFlash2, HC upmix | SystemPanic/vllm-windows, sglang, z-lab/dflash, Strata | Commits pinned |
| harmony, llguidance, tiktoken | Source vendored under `third_party/` | ARM64 `.pyd` builds committed alongside |
| PyTorch, torchvision, flash-attn | NVIDIA's official wheels | flash-attn is the only dependency pinned by hash |

### Arrives through the image, licence stated by upstream

| Component | Stated terms | Concern |
|---|---|---|
| Recipe runtime patches | MIT per the myllmbox README | The patch scripts themselves are not public; content was taken from the image |
| Two-stage draft head and `qwen3.8-head2.basis.pt` | Apache-2.0 per the myllmbox README | No public repository for it was located |
| `third_party/vllm-kernels/` | Mixed per-file notices | Described here as "recovered from the pinned recipe image", not taken from source repositories |

### Derived from closed binaries

| Component in this repository | Upstream binary | What was done |
|---|---|---|
| `assets/native/marlin_csf.sm121a.cubin` | `libmbx_marlin_csf.so` | GPU object extracted and carried unchanged; no source |
| `src/runtime/depth/mbx_mtp.cpp` | `libmbx_mtp.so` | "Recovered from the pinned original AArch64 libmbx_mtp.so" |
| `src/runtime/ple/native/nvme.cpp`, `async.cpp` | `libmbx_ple_nvme.so`, `libmbx_ple_async.so` | "Format/MD5 admission recovered from original ELF" |
| Loader support | `libmbx_loader.so` | Binary-only upstream |
| `src/kernels/cute/host/cuda_runtime_shim.cpp` | NVIDIA CuTe DSL 4.8.1 wrappers | Cites an "exact original disassembly constant" |

The Marlin piece is mixed ownership. The base is Apache-2.0 Marlin code that ships in vLLM (headers credit Elias Frantar and Neural Magic); myllmbox's modifications to it are unpublished. Apache-2.0 permits binary-only distribution.

For the depth library, table library and loader, upstream's MIT grant does not name them, so no licence covers reverse engineering or redistributing derived code. Correctness of the reconstructed sources rests on this repository's tests, since there is no upstream source to compare against.

## b12x in detail

- All 438 files under `src/kernels/cute/device/b12x/` match `local-inference-lab/b12x` at commit `05d2c43b` (13 September 2026, merge of pull request #363).
- Of the commits scored (the newest 700, the eight with a full path match, and the seven neighbours of the match), this is the only full match.
- Four upstream files are absent locally, all documentation.
- The commit is on upstream `master`, 152 commits behind the final tip; 495 files under `b12x/` changed between the two.
- No release tag points at the commit, which suggests a plain checkout of `master` on that day.
- No b12x fork exists under the myllmbox, bilikaz, Alssndr0 or devjeonghwan accounts. A private fork or a fork synced to the same commit cannot be ruled out, and would be indistinguishable by content.
- `sources.lock.json` has no b12x entry. `assets/kernels/b12x.json` describes the source as "myllmbox v5.3.1 original b12x".

Not checked: whether the committed `assets/kernels/lib/b12x.dll` was built from these files.

## FlashInfer and the KDA kernels

"KDA" has two meanings in this chain. NVlabs' project is "Kernel Design Agents", an agent-driven workflow for writing CUDA kernels. The kernels it produced implement "Kimi Delta Attention". The release name "kda-for-kda" combines the two.

- FlashInfer's `LICENSE.kda-for-kda.txt` is the standard MIT licence with the holder "KDA Team".
- FlashInfer's `NOTICE` credits three sets of KDA kernels to `humanfia/kda-for-kda-release` and `NVlabs/kda` (branch `260927-kda-for-kda`).
- `humanfia/kda-for-kda-release` returns 404. The NVlabs branch README names `humanfia/kda-for-kda` and `humanfia/kda-tirx` as its sources; neither is in humanfia's public list. The NVlabs branch is the earliest copy still public.
- The NVlabs README reports speedups of roughly 2.8 to 2.9 times, measured with the project's own internal judge on a B300.
- The FlashInfer v0.7 post (22 September 2026) describes an `experimental` path for landing kernels sooner, "including agent-assisted contributions". Experimental features may graduate, keep incubating or be removed. b12x now lives under that path.

In this repository:

- 354 KDA kernel files are vendored under `third_party/flashinfer-native/vendor/csrc/kda/`, plus Python modules under `third_party/python/flashinfer/kda_kernels/`.
- No FlashInfer `LICENSE` or `NOTICE` is vendored. "KDA Team" appears nowhere. 249 of the 354 files carry no copyright or licence text.
- `THIRD_PARTY_NOTICES.md` does not mention FlashInfer.
- The build scripts never mention KDA, and the served model uses the GDN kernels, so these files may be unused. The native build was not traced to confirm.

**Corrected on 29 November 2026.** The vendored FlashInfer is commit `946200de` (29 September 2026). The "kda-for-kda" release, with `LICENSE.kda-for-kda.txt` and the `NOTICE` credits to humanfia and NVlabs, landed in FlashInfer one day later (PR #5665, commit `6811376a`, 30 September 2026). The 354 vendored KDA files are therefore FlashInfer's earlier Apache-2.0 KDA kernels, and the MIT "KDA Team" licence does not apply to anything in this repository. The gaps in the list above are closed; see "Attribution work done" below.

## Is private NVIDIA code leaking?

Nothing found points to it. Every NVIDIA-linked component traces to something NVIDIA or its staff published: FlashInfer, NVlabs/kda, CUTLASS, and the official wheels. A search for confidentiality markers returned only the CuTe DSL licence and false positives.

Two caveats:

- The CuTe DSL licence bundled at `assets/kernels/licenses/NVIDIA-CuTe-DSL-4.8.1.txt` forbids reverse engineering its binary components (clause 2.3). The runtime shim's reference to disassembly may conflict with that. This is a licence question, not a leak.
- The closed myllmbox binaries were not inspected, so their contents are unverified.

The summary post from an NVIDIA staff account in the forum thread was produced by a summarising agent and should not be read as review or approval.

## Other gaps found

- Neither `assets/native/manifest.json` nor `assets/kernels/manifest.json` records a hash for the committed binaries, and `scripts/build_native_assets.py` strips the hash from the manifest.
- `requirements/runtime.txt` pins about 95 packages by version without hashes; `watchfiles` is a bare URL with no hash.
- `qwen3.8-head2.basis.pt` is a pickle-format file. The two `torch.load` calls found use `weights_only=True`.

## Forum thread

The project was announced at https://forums.developer.nvidia.com/t/native-vllm-for-rtx-spark-on-windows-arm64-w-qwen3-8-flash-next-fp4-local/387069 on 27 October 2026.

- The author describes it as "based on vLLM 0.32.0 and myllmbox's v5.3.1 recipe", targeting `nvidia/Qwen3.8-Flash-Next-FP4-Local`.
- Reported speed: 53.2 tokens/s on SPEED-Bench, later 70.44 after an update. One user confirmed 52 to 53 before the update.
- Post 13 reports Gemma 4 12B at about 146 records per minute as shipped against 200 on WSL2, rising to about 230 with two fixes, one being the fused FP8 kernel. The poster states the work and write-up were done by Claude.
- The thread does not mention the closed binaries, the disassembly, or licensing.

All performance figures are self-reported or from single users.

## Rebuilding with clean provenance

### Why rebuild

The port solves a real problem: running this model natively on RTX Spark under Windows on ARM. It was built quickly by one person, and parts of it cannot be attributed, licensed or maintained as they stand. The purpose of a rebuild is to keep the working result while making every piece traceable to an author and a licence, so that the project can be maintained and credited properly. It is not to reproduce the closed pieces by another route.

That purpose sets three working rules:

- No disassembly. Any piece that exists only as a closed binary is replaced with open code, licensed from its author, or dropped.
- Every file records where it came from: repository, commit and licence, in the style of `src/kernels/fp8_fused/NOTICE`.
- Authors are credited by name and asked where their terms are unclear, starting with myllmbox and the author of this port.

### Cutting out the middle

myllmbox's image is the main intermediary. Most of what passes through it was written by others and can be taken from them directly.

| Component | Currently arrives via | Direct source |
|---|---|---|
| b12x kernels | myllmbox image | `local-inference-lab/b12x` at `05d2c43b`, or FlashInfer's maintained copy |
| vLLM backports (RecoverSSM #58863, M-RoPE fix #62409 and others) | myllmbox patch scripts | The original vLLM pull requests, cited by number in the myllmbox README |
| Marlin kernel | myllmbox's closed binary | vLLM's own Marlin source, Apache-2.0 |
| Two-stage draft head | myllmbox image | Its credited author, `Alssndr0`; no public repository was located, so this may need a request |
| `third_party/vllm-kernels` | "Recovered from the image" | The projects named in the file headers, or vLLM's own kernel packages |
| KDA kernels | humanfia, then NVlabs, then FlashInfer | FlashInfer alone, or removed if confirmed unused |
| FlashInfer | Vendored copy in this repository | A pinned FlashInfer release |

What myllmbox originated, and so cannot be obtained elsewhere:

- Its changes to Marlin for compressed expert scales. Building from vLLM's Marlin loses them.
- The table library, depth library and loader.
- The integration work: which patches to combine, the quantization configurations and the tuning. The patched Python is MIT per the myllmbox README and can be kept with attribution.

Other intermediaries: humanfia no longer matters, since its repositories are gone and its work reaches this project through NVlabs and FlashInfer. The author of this port is an intermediary only for the vendored copies; the Windows ARM64 port itself is original work to build on and credit.

The clean result has four direct upstreams (vLLM, FlashInfer with b12x, the fused FP8 kernel, and the smaller pinned projects) plus the Windows port layer, with myllmbox as an attributed source of MIT-licensed patches. The cost is the closed features, whose value in speed is unmeasured.

### What can be sourced directly

| Piece | Clean source | Effort |
|---|---|---|
| b12x | Pin `05d2c43b` now; later move to `flashinfer-python[b12x]` (imports stay `b12x`) | None to pin, medium to upgrade |
| FlashInfer | Pinned release (0.7.4 is current) with its `LICENSE`, `NOTICE` and `licenses/` | Low |
| `flashinfer_sampling.dll` | Same sources, built from a pinned tag | Low |
| vLLM and backports | Already upstream | None |
| myllmbox Python patches, draft head | Usable with attribution under the stated MIT and Apache-2.0 terms | Low |

### What must be replaced or licensed

- The CSF cubin: rebuild from vLLM's Marlin source, losing myllmbox's unpublished changes.
- The depth library, table library and loader: clean-room rewrite, permission from the author, or an open replacement.
- The CuTe runtime shim: rewrite against the documented CUDA API.

### The open replacement worth testing

The b12x copy already in this repository includes `sequence/ple`, `ple_hash`, `ple_embedding`, `engram` (with NVMe prefetch), `mtp_feedback` and `loader/_ple_reader.c`, all Apache-2.0. These cover the same function as the closed table library and possibly the depth library. Compatibility is unverified: the reconstructed `nvme.cpp` describes its own file format and checksum admission, which may differ.

FlashInfer also has an experimental `qwen_3_8_block` module for this model family, which was not examined.

### Obstacles to moving onto FlashInfer's b12x

- The local tree has `policy/` and `integration/vllm/`, which FlashInfer's tree lacks; FlashInfer adds `preparation/` and `_compat/`.
- This repository compiles b12x ahead of time into Windows ARM64 DLLs with CuTe DSL 4.8.1. FlashInfer's b12x extra listed CuTe DSL 4.7.1 and runtime compilation at its merge commit.
- FlashInfer 0.7.4 on PyPI is a pure-Python wheel plus source, with no Windows ARM64 native build. Upstream landed Windows fixes in November 2026.
- The path is experimental and moving quickly: three releases in two weeks.

### Suggested order

Superseded by "Revised order of work" under the 28 November 2026 section below. Kept for the record.

1. Add b12x at `05d2c43b` to `sources.lock.json`. No code change is needed.
2. Replace the vendored FlashInfer with a pinned release and carry its notices; add FlashInfer and KDA to `THIRD_PARTY_NOTICES.md`.
3. Record hashes for every committed binary and stop stripping them from the manifest.
4. Test whether b12x's PLE and loader modules can replace the closed table library.
5. Ask the myllmbox author to publish or license the remaining closed sources.
6. Move b12x to FlashInfer's maintained copy.

## Follow-up validation (14 November 2026)

The original scope above stopped at manifests and upstream checks. The follow-up pulled the myllmbox delta only and inspected the binaries and the real FP4-Local checkpoint.

- **Image inventory.** The 9 myllmbox layers total 9,801,336 bytes; the first 40 layer digests match `vllm/vllm-openai:v0.32.0` arm64 exactly. The delta contains **five Cython modules** (`mbx_csf`, `mbx_depth`, `mbx_loader`, `mbx_marlin_csf`, `mbx_proxy`) and **five native libraries**, not four artifacts. `mbx_proxy` is an optional HTTP/SSE proxy. `libmbx_marlin_csf.so` is not stripped; its `.nv_fatbin` contains the SM121a cubin carried in `assets/native/`.
- **CSF.** The FP4-Local checkpoint has 73,728 NVFP4 expert projections (147,456 fixed/exception tensors). All 73,728 fixed/exception shapes match the packed weight geometry; there are no `csf32` and no visual-layer CSF tensors. Ten real projections from layers 0, 1, 2 and 47 (down/gate/up) decode byte-for-byte identically to the image's `mbx_csf.decode_fixed_np`. The port's codec-0/layout-0 is sufficient for this checkpoint.
- **PLE.** A pre-existing 31,207,772,160-byte map in the port's cache (`map-9745478ddb83`) passes `mbx_t_ok2`, and 13 rows spanning shards 0, 1, 127, shard boundaries and random IDs match the source tensors byte-for-byte. The table reader is validated on the real 28.8 GB table.
- **Depth.** The image's `libmbx_mtp.so` and the port's `mbx_mtp.dll` agree on 109/109 test vectors, including thresholds, NaN, clamping and batch averaging.
- **Loader.** The native loader is a content-addressed NVFP4/FP8 cache, not a plain reader. Cache entries use the `MBXC` v1 48-byte header; q4 is NVFP4 (packed codes, per-row FP8 scales, global scale), q8 is per-row FP8 E4M3. The shipped recipe sets `MBX_LOADER_PREPARE=0` and passes an empty activation tag, so mode 0 exact read-through is used; the q4 cache path is dormant. The three activation tags remain unrecovered.
- **Ablation.** Disabling the CSF kernel is possible and correct; it costs low-single-digit throughput at concurrency 1 and under 1% at concurrency 16. `MBX_PLE_ASYNC=0` fails at PLE attach because the Windows bridge requires the NVMe+async C ABI. `mtp_depth.mode=off` now selects fixed-K operation and bypasses the native depth policy; a K=3 fixed-K server captured graphs and answered a completion on 15 November. Dynamic K=3 still fails vLLM's dynamic speculative schedule. PLE remains structural; depth is optional only as fixed K.
- **GPU.** A running 0.2.0 server on the FP4-Local checkpoint (`gpu-96gb-draft-kv-bf16.yaml`) answered a completion in about one second, exercising the end-to-end Windows path.
- **New attribution gaps.** `vllm_fp8_hybrid.py` credits azampatti/Saren (MIT) and `mbx_opt_quant.py`/`mbx_draft_head2.py` credit Alssndr0 (Apache-2.0); neither was in the original notices. The five RecoverSSM files are absent from pinned vLLM 0.32.0 but carry vLLM SPDX headers; they adapt open, unmerged PR #58863 (head `3694757f` at investigation), so the image's sha256-checked base files are the only pinned record. These notices are now added to `THIRD_PARTY_NOTICES.md` and `sources.lock.json`.

The original "Not done" line above remains the scope of the first pass; this section supersedes it for the components covered.

## Input from the optimization and memory research notes (28 November 2026)

Two research notes were reviewed against the findings above and the follow-up validation:

- Splash optimization ideas: https://gist.github.com/dwalleck/42ef54e4b483514dd960f107770e907d
- RTX Spark memory research: https://gist.github.com/dwalleck/755f9fe97d233c1f3ec9609d48058f18

They do not change the goal of an attributable, open replacement. They change the order of work and add a second reason for some substitutions. The repository files they cite all exist. Their proposals are hypotheses to benchmark, as the notes say, and their agent-run figures are one or two runs per configuration.

Splash is `incoai/splash`, an inference engine for Apple silicon, Apache-2.0 with a `THIRD_PARTY_NOTICES` file (checked 28 November 2026). The same organisation publishes the DFlash2 draft model this repository's experimental configuration uses (`incoai/Qwen3.8-Flash-Next-DFlash2`).

### What changes the direction

**Output-level quality gates come first.** The Splash note proposes a retained baseline (token IDs and a logits dump for a fixed prompt set at temperature 0 and a fixed seed) and a job that fails on token mismatch or on mean and p99 KL beyond thresholds, with a noise-floor run so the thresholds mean something.

- The follow-up validation and the rebuild plan compare components byte-for-byte (decoded projections, table rows, tensor hashes, depth test vectors). Those checks prove a replacement reads the same data. They do not prove the served model produces the same output.
- The existing tests are contract tests; none compares served output against a baseline.
- The rebuild plan asks for greedy quality "on a small fixed prompt set" only in the Basalt step. The same gate should apply to every substitution, including the FlashInfer ones.

**DFlash2 is an open route to dynamic speculation.** The follow-up found that depth is optional only as fixed K: `mtp_depth.mode=off` works, and the dynamic policy would need a replacement. The Splash note's first speed item is making DFlash2 the production decode path in place of FAST MTP. DFlash2's sources are the open ones (z-lab/dflash, sglang, vLLM), and its configuration already carries per-batch-size speculation settings. If DFlash2 wins on the benchmarks, the reconstructed depth library is not needed and no replacement policy has to be written for MTP. Not confirmed: the recipe sets `MBX_DEPTH_LIB` unconditionally, so the DFlash2 path may still load `mbx_mtp.dll`.

**The MoE question is about open Marlin, not the closed part.** The memory note describes `moe_backend: marlin` as stock vLLM and guesses the MoE group-GEMM is the least tuned part and the likeliest prefill bottleneck. All seven Qwen configurations set `moe_backend: marlin`, and the port also wires in the closed CSF cubin (`src/optimizations/backends.py`, `src/recipes/qwen3_8/helpers/mbx_marlin_csf.py`). The follow-up ablation measured the CSF kernel at low single digits of throughput at concurrency 1 and under 1% at 16. So the closed piece contributes little, and the note's hypothesis applies to the open Marlin path that remains when CSF is off. An open MoE kernel (b12x has `moe/fused_moe`; FlashInfer has its own) is a performance experiment, separate from the provenance work.

**The measurements rank the closed pieces**, and agree with the follow-up ablation. The memory note reports single-stream decode at about 60 tokens/s on an RTX Spark N1X, near the bandwidth ceiling for a 273 GB/s part, so kernel tuning buys little for decode.

| Closed piece | Standing | Evidence |
|---|---|---|
| Table library | Structural; must be replaced, not dropped | Follow-up: `MBX_PLE_ASYNC=0` fails at attach. The table is 28.8 GB in the FP4-Local checkpoint (the note's 95.37 GiB figure is the BF16 table in another engine) and is read from NVMe |
| Depth library | Optional as fixed K; substitutable for dynamic depth | Follow-up: fixed K serves. Note: speculation is the 2.5 to 3 times lever, and DFlash2 is an open route to it |
| Marlin CSF | Droppable | Follow-up ablation: low single digits at concurrency 1 |
| Loader | Likely replaceable by a plain reader | Follow-up: the shipped recipe uses exact read-through; the quantizing cache is dormant |

### Additional improvements to investigate

- **Windows commit charge.** Every GPU allocation consumes system commit; the note cites NVIDIA's confirmation. The rebuild plan already measures commit headroom per phase. The addition is a loader check that fails with a clear message when peak commit will not fit the page file.
- **A byte budget.** Measure bytes read per decode step against measured bandwidth before any kernel work, and measure the bandwidth on this part instead of assuming DGX Spark's 273 GB/s.
- **No double copies.** The note flags `load-format: mbx` and the table cache as places where a host-side copy may sit beside the device copy. Check this while replacing the loader and the table library.
- **A precision ledger.** Print and report which precision path produced each benchmark number.
- **Reply-state caching** for multi-turn agent use, where the note expects the largest gain in time to first token.
- **Cost-aware verification width and active-row pruning** for speculation, including MoE routing cost.
- **Smaller experiments:** L2 cache persistence for hot experts, right-sizing the roughly 40 CUDA-graph capture sizes, and finding the concurrency knee.

### Cautions

- **Port ideas from Splash with attribution.** Its licence permits reuse, and the note advises against translating its Metal code. Any code or close adaptation taken from it needs the Apache-2.0 notice and its `THIRD_PARTY_NOTICES` checked, in the style of `src/kernels/fp8_fused/NOTICE`.
- **Verification width must come from the previous cycle.** Choosing how many rows to verify from the current draft's draws moves sampled output off the target distribution. Speculation work must keep that separation, and the quality gates should test it.
- **Benchmarks state their limits.** The comparisons in the notes mix engines, quantizations and checkpoints, and say so.

### Revised order of work

This supersedes the earlier "Suggested order" and fits around the steps in `docs/open-source-rebuild-plan.md`; it does not replace that plan's gate.

1. **Build the output baseline and diff harness.** Fixed prompts, temperature 0, fixed seed; token IDs and logits; a noise-floor run; hashes of weights and committed binaries. Add it to the plan's Baseline section.
2. **Finish the changes that alter no behaviour**, checked by step 1:
   - add b12x at `05d2c43b` to `sources.lock.json`;
   - replace the vendored FlashInfer with a pinned release and carry its `LICENSE`, `NOTICE` and `licenses/`;
   - add FlashInfer and KDA to `THIRD_PARTY_NOTICES.md` (the Alssndr0, azampatti and RecoverSSM notices were added in the follow-up);
   - record hashes for every committed binary and stop stripping them from the manifest.
3. **Turn the CSF kernel off** and drop the cubin, since the ablation shows the cost is small. Confirm with step 1.
4. **Run the rebuild plan's steps 1 to 3** (FlashInfer spike, Basalt bake-off, decision gate), with the output gate applied to each substitution.
5. **Benchmark DFlash2 against FAST MTP** at fixed K and with DFlash2's own per-batch settings. If DFlash2 wins, retire the depth library.
6. **Replace the table library and the loader** with the pieces that passed step 4, checking for double copies.
7. **Rewrite the CuTe runtime shim** against the documented CUDA API.
8. **Ask the myllmbox author** to publish or license any closed source still needed.
9. **Then the performance work** from the notes: open MoE kernel, byte budget, speculation policy, reply-state caching.

## Attribution work done (29 November 2026)

These changes alter no runtime behaviour. They are uncommitted in the working tree.

**Verified**

- The vendored FlashInfer matches upstream commit `946200de1ae94fc93fdd0926f0a13afd1fa7f0f1` (0.7.0.post1) by git blob hash:
  - `third_party/flashinfer-native/vendor/csrc`: 1790 of 1790 files identical (a subset of upstream's 1849);
  - `third_party/flashinfer-native/vendor/include`: 255 of 255 identical;
  - `third_party/python/flashinfer`: 1070 identical, 3 modified, the rest wheel-layout `data/` and build metadata;
  - `src/kernels/cute/device/flashinfer/gdn_kernels`: 7 of 7 identical.
- The three modified files are `gdn_kernels/delta_rule_dsl/delta_rule_sm120.py` and `varlen_helper.py` (the CuTe DSL definitions replaced by a host API over the precompiled kernels) and `jit/sampling.py` (a Windows branch). None carried a change notice, which Apache-2.0 section 4(b) requires.

**Changed**

- `sources.lock.json`: new `b12x` and `flashinfer` entries with commits and the verification counts, and a `committed_binaries` entry with SHA-256, size and last-changed commit for the seven native files and four kernel libraries.
- FlashInfer's `LICENSE`, `NOTICE` and `licenses/` from the pinned commit added to `third_party/flashinfer-native/` and `third_party/python/flashinfer/`.
- Change-notice headers added to the three modified FlashInfer files.
- `src/kernels/cute/device/NOTICE` added, covering b12x and the FlashInfer GDN kernels.
- `THIRD_PARTY_NOTICES.md`: the b12x line now gives the repository and commit; FlashInfer and its KDA kernels are added.
- Git identity: the repository-level `user.name`/`user.email` override naming the upstream author was removed, and the two local depth commits were re-authored. The previous state is kept on the branch `backup/pre-identity-fix-20261129`.

**Not done**

- The hashes are in `sources.lock.json`, not the asset manifests. `scripts/build_native_assets.py` still strips hashes from `assets/native/manifest.json` on install, and tests compare manifest records exactly; changing that is a behaviour change left for later.
- The hashes identify the shipped binaries. They do not show that a rebuild reproduces them.
- FlashInfer was not replaced by a pinned release install; the vendored copy is now pinned and attributed in place.
- No fork exists yet and nothing was pushed.

## Open questions

- How much of the measured performance comes from the closed pieces? Partial answer in the follow-up: CSF is low single digits; PLE remains structural. Depth can now be disabled for fixed-K operation, but the dynamic policy's contribution still requires a replacement policy and a separate comparison.
- Do the committed DLLs match a rebuild from the source in this repository?
- Does the `mbx/v0.30` branch of `myllmbox/vllm` hold earlier source for the patches?
- Can b12x's PLE modules read the tables that the closed library reads?
- What do the closed myllmbox binaries contain? (Loader, depth and PLE are characterized in the follow-up; the Marlin CSF device code remains SASS.)
- Is the vendored KDA code compiled or reachable at all?
- Does the DFlash2 path run without `mbx_mtp.dll`?
- Does a replacement that matches byte-for-byte also match on served output? The output baseline in the revised order answers this.
- With CSF off, how far is the open Marlin MoE path from an open fused MoE kernel on prefill?
