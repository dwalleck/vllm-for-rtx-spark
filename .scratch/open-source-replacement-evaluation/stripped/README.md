# Ticket 08: stripped-artifact proof

## What is stripped

This checks **the three evaluation adapters**, not a vLLM install or a serving process. [run.ps1](run.ps1) exports 12 allowlisted harness sources and the two port oracle helpers (`raw_reader.py` and `csf_codec.py`) with `git archive`. It does not copy `assets/native`, a port wheel, recipe modules, a populated kernel cache, or site-packages from the serving environment. The private venv contains fresh physical copies of public dependencies, including the original FlashInfer wheel. Model shards and the existing PLE map are data inputs, not Python import roots. Nothing is removed from the user's installations.

The known closed identities include `mbx_mtp.dll`, `mbx_original_csf_native_host.dll`, `mbx_ple_{async,nvme}.dll`, the Marlin CSF cubin, and the five Cython module names `mbx_csf`, `mbx_depth`, `mbx_loader`, `mbx_marlin_csf` and `mbx_proxy` (including ABI-tagged extensions). See the [artifact provenance](../../../docs/provenance-findings.md). [controls.py](controls.py) uses an inert cubin-named marker and an inert loaded Python module to exercise the real rejection paths. The controls run in a disposable process; neither marker is present in the measurement.

**Scope of the claim:** absence by construction and inspection of the evaluation's file and module search paths. This is not a machine-wide access-control policy, proof against arbitrary renamed binaries, a driver-level trace of device module loads, or an assertion that two endpoint inventories see every transient native load. A public call that stops before producing data can show where execution got to without the closed artifacts; it cannot prove independence of the unexecuted path. The prior [Linux CSF file-open trace](../csf/README.md) and [Linux host-value control](../loader/README.md) are not counted as Windows successes.

## Replay

Use a fresh ARM64 PowerShell 7.4+ process, Git, uv with native CPython 3.13.18, MSVC 14.44 ARM64 host and target / Windows SDK 10.0.22621.0, [CUDA toolkit 13.4.3](../baseline-replay/), and native Clang for the PLE and loader C code. Reserve CUDA device 0 and the full-map I/O slot. From this repository root:

```powershell
$Proof = Read-Host 'New short absolute directory outside any checkout'
New-Item -Type Directory -ErrorAction Stop $Proof | Out-Null
$Ticket = (Resolve-Path .scratch/open-source-replacement-evaluation/stripped).Path
$Model = Read-Host 'Local Flash-Next checkpoint directory with original index/shard paths'
$Map = Read-Host 'Existing packed PLE map (31,207,772,160 bytes)'
$Cuda = Read-Host 'CUDA 13.4.3 toolkit root'
$VS = Read-Host 'Visual Studio 2022 installation root'
$CC = Read-Host 'Absolute path to native clang.exe'
uv venv --python 3.13.18 "$Proof/venv"
$Py = (Resolve-Path "$Proof/venv/Scripts/python.exe").Path
uv pip install --python $Py --link-mode copy --index-strategy unsafe-best-match -r "$Ticket/../windows-build/requirements-win-arm64.txt"
if ($LASTEXITCODE) { throw 'Public diagnostic dependencies unavailable' }
$Name = 'flashinfer_python-0.7.5-py3-none-any.whl'
$Release = Invoke-RestMethod https://pypi.org/pypi/flashinfer-python/0.7.5/json
Invoke-WebRequest ($Release.urls | Where-Object filename -eq $Name).url -OutFile "$Proof/$Name"
if ((Get-FileHash "$Proof/$Name").Hash -ne 'f7f3ba5c7e6b437734e9687d59ce6f5258642d5ac17c3ffbda78e290fe650ec3') { throw 'Wrong candidate wheel' }
uv pip install --python $Py --no-deps --link-mode copy "$Proof/$Name"
if ($LASTEXITCODE) { throw 'Wheel install failed' }
pwsh -NoProfile -File "$Ticket/run.ps1" -Proof $Proof -Model $Model -Map $Map -CudaRoot $Cuda -CCompiler $CC -VisualStudio $VS
$LASTEXITCODE
```

`--no-deps` here is deliberate: [ticket 07](../windows-build/README.md) records the two unavailable NCCL dependencies and the exact public diagnostic environment. No missing dependency is replaced with a stub. Give each run new `tree` and `work` directories. A check exit of `1` is not automatically a contamination finding: inspect `work/report.json`, `work/stripped.json`, and each adapter's details for the reason. Exit `3` is inconclusive. Keep `work` for raw paths, inventories, errors, per-projection and per-row evidence; it is not needed as input to another run.
