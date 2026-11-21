# Ticket 01 evidence replay; this is not the product build entrypoint.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PortWorktree,
    [Parameter(Mandatory)][string]$WorkDirectory,
    [string]$VisualStudioPath,
    [string]$CudaArchiveDirectory,
    [switch]$PrepareOnly
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$PSNativeCommandUseErrorActionPreference = $false
if (-not $IsWindows -or [System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'Arm64') {
    throw 'Run with native ARM64 PowerShell on Windows.'
}

$receipt = Get-Content -LiteralPath "$PSScriptRoot/historical-build.json" -Raw | ConvertFrom-Json
$port = (Resolve-Path -LiteralPath $PortWorktree).Path
$head = git -C $port rev-parse HEAD 'HEAD^{tree}'
if ($LASTEXITCODE -ne 0 -or $head[0] -ne $receipt.port_commit -or $head[1] -ne $receipt.port_tree) {
    throw "Port worktree must be on the historical baseline commit $($receipt.port_commit)."
}
$changes = git -C $port status --porcelain=v1 --untracked-files=all --ignored=matching
if ($LASTEXITCODE -ne 0 -or $changes) { throw 'Use a fresh port worktree without modified, untracked, or ignored files.' }

$work = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WorkDirectory)
$parent = (Get-Item -LiteralPath (Split-Path -Parent $work)).FullName
for ($ancestor = [IO.DirectoryInfo]$parent; $ancestor; $ancestor = $ancestor.Parent) {
    if (Test-Path -LiteralPath (Join-Path $ancestor.FullName '.git')) {
        throw 'WorkDirectory must be outside Git checkouts.'
    }
}
# No -Force: even an empty existing destination is not ours to reuse.
$work = (New-Item -ItemType Directory -Path $work).FullName

$python = uv --no-config python find --no-python-downloads $receipt.toolchain.python
if ($LASTEXITCODE -ne 0) { throw "uv must be able to find native CPython $($receipt.toolchain.python)." }
$python = $python.Trim()
$identity = & $python -I -c 'import platform, sysconfig; print(f"{platform.python_version()} {sysconfig.get_platform()}")'
if ($LASTEXITCODE -ne 0 -or $identity -ne "$($receipt.toolchain.python) win-arm64") { throw "Unexpected Python: $identity" }
uv --no-config venv --python $python --no-python-downloads "$work/venv"
if ($LASTEXITCODE -ne 0) { throw 'Could not create the isolated build environment.' }
$py = "$work/venv/Scripts/python.exe"
$requirements = "$PSScriptRoot/requirements-win-arm64.txt"
uv --no-config pip sync --python $py --only-binary ':all:' --strict --index-url https://pypi.org/simple --index-strategy unsafe-best-match $requirements
if ($LASTEXITCODE -ne 0) { throw 'Could not install the historical resolved dependency set.' }
$freeze = uv --no-config pip freeze --python $py
if ($LASTEXITCODE -ne 0) { throw 'Could not capture the build dependency set.' }
$freeze | Set-Content -LiteralPath "$work/dependencies.txt" -Encoding utf8
$expected = Get-Content -LiteralPath $requirements | Where-Object { $_ -and $_ -notmatch '^(#|--)' }
if (Compare-Object ($expected -replace '#sha256=.*$') ($freeze -replace '#sha256=.*$') -CaseSensitive) {
    throw 'Installed package versions or direct URLs differ from the historical environment.'
}

if (-not $VisualStudioPath) {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
    $VisualStudioPath = & $vswhere -version '[17.14,17.15)' -latest -products '*' -property installationPath
    if ($LASTEXITCODE -ne 0 -or -not $VisualStudioPath) { throw 'Install Visual Studio 2022 17.14 with ARM64 C++ tools or provide -VisualStudioPath.' }
}
Import-Module (Join-Path $VisualStudioPath 'Common7/Tools/Microsoft.VisualStudio.DevShell.dll')
Enter-VsDevShell -VsInstallPath $VisualStudioPath -SkipAutomaticLocation -DevCmdArguments '-arch=arm64 -host_arch=arm64 -vcvars_ver=14.44 -winsdk=10.0.22621.0'
$cl = (Get-Command cl.exe -CommandType Application).Source
$msvc = (Get-Item -LiteralPath $cl).VersionInfo.FileVersion
if ($env:VSCMD_ARG_HOST_ARCH -ne 'arm64' -or $env:VSCMD_ARG_TGT_ARCH -ne 'arm64' -or
    $env:VCToolsVersion -ne $receipt.toolchain.msvc_tools -or $env:WindowsSDKVersion.TrimEnd('\') -ne $receipt.toolchain.windows_sdk -or
    $msvc -notmatch '^19\.44\.35230(\b|$)') {
    throw "Unexpected MSVC/SDK: compiler $msvc, tools $env:VCToolsVersion, SDK $env:WindowsSDKVersion."
}

$cuda = (New-Item -ItemType Directory -Path "$work/cuda-13.4.3").FullName
$download = -not $CudaArchiveDirectory
if ($download) {
    $CudaArchiveDirectory = (New-Item -ItemType Directory -Path "$work/cuda-archives").FullName
} else {
    $CudaArchiveDirectory = (Resolve-Path -LiteralPath $CudaArchiveDirectory).Path
}
$archivePins = Import-Csv -LiteralPath "$PSScriptRoot/cuda-13.4.3-win-arm64.csv"
& {
    foreach ($pin in $archivePins) {
        $file = Join-Path $CudaArchiveDirectory (Split-Path -Leaf $pin.path)
        if ($download) {
            Invoke-WebRequest "https://developer.download.nvidia.com/compute/cuda/redist/$($pin.path)" -OutFile $file
        }
        if ((Get-Item -LiteralPath $file).Length -ne [long]$pin.bytes -or
            (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $pin.sha256) {
            throw "NVIDIA archive did not match the pinned length or SHA-256: $file"
        }
        $entries = tar.exe -tf $file
        $root = [IO.Path]::GetFileNameWithoutExtension($file)
        if ($LASTEXITCODE -ne 0 -or $entries[0] -ne "$root/") { throw "Unexpected NVIDIA archive layout: $file" }
        tar.exe -xf $file -C $cuda --strip-components 1 --exclude '*/LICENSE' --exclude '*/LICENSE.txt'
        if ($LASTEXITCODE -ne 0) { throw "Could not extract: $file" }
        "Verified $($pin.path) ($($pin.bytes) bytes, SHA-256 $($pin.sha256))"
    }
} | Tee-Object -FilePath "$work/cuda-archives.log"
Get-Item -LiteralPath (('cuda', 'cudart', 'cublas', 'cublasLt', 'nvrtc') | ForEach-Object { "$cuda/lib/arm64/$_.lib" }) | Out-Null
$nvcc = & "$cuda/bin/nvcc.exe" --version
if ($LASTEXITCODE -ne 0 -or ($nvcc -join "`n") -notmatch 'V13\.4\.92\b') { throw 'Expected nvcc 13.4.92.' }
$nvcc

$env:CUDA_PATH = $env:CUDA_HOME = $env:CUDAToolkit_ROOT = $cuda.Replace('\', '/')
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:PYTHONNOUSERSITE = '1'
Remove-Item Env:PYTHONPATH, Env:VLLM_CUTLASS_SRC_DIR, Env:CUDACXX, Env:CMAKE_TOOLCHAIN_FILE -ErrorAction SilentlyContinue
$env:PATH = "$work/venv/Scripts;$cuda/bin;$env:PATH"
$source = "$work/source"
$build = "$work/build"
$output = "$work/dist"
$entry = 'import pathlib, runpy, sys; sys.executable = pathlib.Path(sys.executable).as_posix(); sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name="__main__")'

Push-Location $work
try {
    if ($PrepareOnly) {
        & $py -B -u -c $entry "$port/scripts/build_vllm.py" prepare --source-dir $source 2>&1 | Tee-Object -FilePath "$work/prepare.log"
        if ($LASTEXITCODE -ne 0) { throw 'Pinned upstream source preparation failed.' }
    } else {
        & $py -B -u -c $entry "$port/scripts/build_vllm.py" build --jobs 2 --source-dir $source --build-dir $build --output $output 2>&1 | Tee-Object -FilePath "$work/build.log"
        if ($LASTEXITCODE -ne 0) { throw 'Native wheel build failed; see build.log.' }
    }
    $sourceReceipt = Get-Content -LiteralPath "$source/rtx-spark-source.json" -Raw | ConvertFrom-Json
    if ($sourceReceipt.commit -ne $receipt.source.commit -or $sourceReceipt.copy_rules -ne $receipt.source.copy_rules -or
        $sourceReceipt.copied_files -ne $receipt.source.copied_files) {
        throw 'Prepared source does not match the historical upstream receipt.'
    }
    if ($PrepareOnly) { return }

    $cutlass = git -C "$build/_deps/cutlass-src" rev-parse HEAD
    if ($LASTEXITCODE -ne 0 -or $cutlass -ne $receipt.toolchain.cutlass_commit) { throw "Unexpected resolved CUTLASS commit: $cutlass" }
    $wheel = Join-Path $output $receipt.wheel
    & $py -B "$port/scripts/check_wheels.py" $wheel --json "$work/wheel-check.json"
    if ($LASTEXITCODE -ne 0) { throw 'Offline wheel validation failed.' }
    Get-FileHash -LiteralPath $wheel -Algorithm SHA256 | Format-List | Tee-Object -FilePath "$work/wheel-sha256.txt"
} finally {
    Pop-Location
}
