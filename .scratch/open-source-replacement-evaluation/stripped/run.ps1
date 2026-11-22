# Run in a new native ARM64 PowerShell 7 process, from the evaluation checkout.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Proof,
    [Parameter(Mandatory)][string]$Model,
    [Parameter(Mandatory)][string]$Map,
    [Parameter(Mandatory)][string]$CudaRoot,
    [Parameter(Mandatory)][string]$CCompiler,
    [Parameter(Mandatory)][string]$VisualStudio,
    [string]$SourceCommit = 'HEAD'
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$Proof = (Resolve-Path -LiteralPath $Proof).Path
if ((git -C $Proof rev-parse --is-inside-work-tree 2>$null) -eq 'true') { throw 'Use a proof directory outside all Git worktrees' }
$Model = (Resolve-Path -LiteralPath $Model).Path
$Map = (Resolve-Path -LiteralPath $Map).Path
$CudaRoot = (Resolve-Path -LiteralPath $CudaRoot).Path
$cc = (Resolve-Path -LiteralPath $CCompiler).Path
$py = (Resolve-Path "$Proof/venv/Scripts/python.exe").Path
$wheel = (Resolve-Path "$Proof/flashinfer_python-0.7.5-py3-none-any.whl").Path
if ((Get-FileHash $wheel).Hash -ne 'f7f3ba5c7e6b437734e9687d59ce6f5258642d5ac17c3ffbda78e290fe650ec3') { throw 'Incorrect FlashInfer release wheel' }
$tree = "$Proof/tree"; $work = "$Proof/work"
foreach ($dir in @($tree,$work)) {
    if (Test-Path $dir) {
        if ((Get-Item -LiteralPath $dir).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Refusing redirected output: $dir" }
        if (Get-ChildItem -Force -LiteralPath $dir) { throw "Expected new or empty directory: $dir" }
    } else { New-Item -ItemType Directory -Path $dir | Out-Null }
}
$paths = @('run','csf_check','csf_inputs','csf_candidate','ple_check','ple_inputs','ple_candidate','loader_check','loader_oracle','loader_candidate','stripped_check','stripped_inventory') | ForEach-Object { "benchmarks/evaluation/$_.py" }
$paths += @('src/recipes/qwen3_8/helpers/raw_reader.py','src/recipes/qwen3_8/helpers/csf_codec.py')
$sha = git rev-parse --verify "$SourceCommit^{commit}"
if ($LASTEXITCODE) { throw 'Unknown measurement commit' }
$tar = "$work/source.tar"
git archive --format=tar -o $tar $sha -- @paths
if ($LASTEXITCODE) { throw 'Source export failed' }
tar -xf $tar -C $tree
if ($LASTEXITCODE) { throw 'Source extraction failed' }
Remove-Item -LiteralPath $tar
$sha | Set-Content -Encoding ascii "$work/source-commit.txt"
$controls = (Resolve-Path "$PSScriptRoot/controls.py").Path
Import-Module "$VisualStudio/Common7/Tools/Microsoft.VisualStudio.DevShell.dll"
Enter-VsDevShell -VsInstallPath $VisualStudio -SkipAutomaticLocation -DevCmdArguments '-arch=arm64 -host_arch=arm64 -vcvars_ver=14.44 -winsdk=10.0.22621.0' | Out-Null
if ($env:VSCMD_ARG_HOST_ARCH -ne 'arm64' -or $env:VSCMD_ARG_TGT_ARCH -ne 'arm64') { throw 'Expected native ARM64 host and target' }
$cl = (Get-Command cl.exe -CommandType Application | Select-Object -First 1).Source
foreach ($e in @(Get-ChildItem Env: | Where-Object Name -Match '^(MBX|PYTHON|FLASHINFER|TRITON|B12X|CUTLASS|CUTE_|TORCH_|VLLM|VIRTUAL_ENV|CUDA_CACHE|CUDACXX|CUDAHOSTCXX|NVCC|CXX$)')) { Remove-Item "Env:$($e.Name)" }
# Native C/CUDA compilation uses MSVC and Windows SDK headers/libraries, not CLR metadata.
Remove-Item Env:LIBPATH, Env:CPATH, Env:C_INCLUDE_PATH, Env:CPLUS_INCLUDE_PATH, Env:PKG_CONFIG_PATH, Env:PKG_CONFIG_LIBDIR, Env:CMAKE_PREFIX_PATH, Env:TMPDIR -ErrorAction SilentlyContinue
$env:INCLUDE = @($env:INCLUDE -split ';' | Where-Object { $_ -and ($_.StartsWith($env:VCToolsInstallDir, 'OrdinalIgnoreCase') -or $_.StartsWith($env:WindowsSdkDir, 'OrdinalIgnoreCase')) }) -join ';'
$env:Path = @((Split-Path $py),(Split-Path $cl),"$CudaRoot/bin","$CudaRoot/bin/arm64",(Split-Path $cc),"$env:SystemRoot/System32",$env:SystemRoot) -join ';'
$env:CUDA_HOME = $env:CUDA_PATH = $CudaRoot
# The upstream C99 builder parses CC with POSIX shlex, even on Windows.
$env:CC = $cc.Replace('\', '/')
$env:CUDA_VISIBLE_DEVICES = '0'; $env:MAX_JOBS = '2'; $env:MBX_LOADER_PREPARE = '0'
$env:TEMP = $env:TMP = "$work/tmp"
$env:XDG_CACHE_HOME = "$work/cache"; $env:FLASHINFER_WORKSPACE_BASE = "$work/flashinfer"
$env:TRITON_CACHE_DIR = "$work/triton"; $env:TORCH_EXTENSIONS_DIR = "$work/extensions"; $env:CUDA_CACHE_PATH = "$work/cuda-cache"; $env:CUTE_DSL_CACHE_DIR = "$work/cute-cache"
foreach ($dir in @($env:TEMP,$env:XDG_CACHE_HOME,$env:FLASHINFER_WORKSPACE_BASE,$env:TRITON_CACHE_DIR,$env:TORCH_EXTENSIONS_DIR,$env:CUDA_CACHE_PATH,$env:CUTE_DSL_CACHE_DIR)) { New-Item -Type Directory -Path $dir | Out-Null }
Set-Location -LiteralPath $work
$entry = (Resolve-Path "$tree/benchmarks/evaluation/run.py").Path
# -I excludes the script directory; add only the exact exported siblings needed by run.py.
$launch = 'import runpy,sys; from pathlib import Path; sys.argv.pop(0); sys.path.insert(0,str(Path(sys.argv[0]).parent)); runpy.run_path(sys.argv[0],run_name="__main__")'
& $py -IB -X utf8 $controls $tree $wheel > "$work/controls.json"
if ($LASTEXITCODE) { throw 'Stripped proof contamination controls did not reject both sentinels' }
& $py -IB -X utf8 -c $launch $entry --check stripped-artifacts --stripped-model $Model --stripped-map $Map --stripped-wheel $wheel --stripped-evidence "$work/stripped.json" > "$work/report.json" 2> "$work/stderr.log"
exit $LASTEXITCODE
