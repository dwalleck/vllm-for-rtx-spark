# Ticket 09: build only the pinned upstream Basalt server executable, without running it.
# Run with native `pwsh -NoProfile -File` and a new work directory outside Git checkouts.
# Supply an existing CUDA toolkit; the pinned upstream tools/port/fetch_cuda.py can
# assemble it with `windows-arm64 <cuda-dir> --version 13.5.0` (no driver install).
# For a registered toolchain, install VS 2026 Build Tools with the MSVC 14.52 ARM64
# host/target tools, CMake/Ninja, and an ARM64 SDK at a new --installPath alongside VS 2022:
# https://learn.microsoft.com/en-us/visualstudio/releases/2026/release-history
# https://learn.microsoft.com/en-us/visualstudio/install/install-visual-studio-versions-side-by-side
# For unpackaged MSVC use the prepared VC/Tools/MSVC/<version> path beside the
# original Microsoft VC/Auxiliary/Build scripts. See README for the pinned package.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$WorkDirectory,
    [Parameter(Mandatory)][string]$CudaRoot,
    [string]$SourceCheckout,
    [string]$VisualStudioPath,
    [string]$MsvcToolsetRoot,
    [string]$WindowsSdkRoot = "${env:ProgramFiles(x86)}/Windows Kits/10",
    [ValidatePattern('^10\.0\.\d+\.0$')][string]$WindowsSdkVersion = '10.0.22621.0',
    [string]$CMakePath,
    [string]$NinjaPath,
    [ValidateRange(1, 64)][int]$Jobs = 2,
    [switch]$DiagnosticVs2022
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if (-not $IsWindows -or [System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'Arm64') {
    throw 'Run with native ARM64 PowerShell on Windows.'
}
if ($MsvcToolsetRoot -and ($VisualStudioPath -or $DiagnosticVs2022)) {
    throw 'An unpackaged MSVC 14.52 toolset is separate from -VisualStudioPath and -DiagnosticVs2022.'
}

$repository = 'https://github.com/yanmindi/basalt-arm-sm121.git'
$commit = '2ec7a844f9d83cda0fa579801f85cd8898a12bec'
$tree = '08ee1401029283655b3494f199bf3a1daafd015c'
$pack = [ordered]@{
    repository = 'jesdga/Qwen3.8-Flash-Next-Basalt'
    revision = 'fc721830e519ab52012d372e89b90d9a7df30ff2'
    filename = 'Qwen3.8-FN-NVFP4-DQ6_K.basalt'
    bytes = 131681979197L
    sha256 = '177f9b70c63ecd7efd17fc705ad85a8c8253d59e4f04dd10a001b556d15fad33'
    lfs_pointer = 'https://huggingface.co/jesdga/Qwen3.8-Flash-Next-Basalt/raw/fc721830e519ab52012d372e89b90d9a7df30ff2/Qwen3.8-FN-NVFP4-DQ6_K.basalt'
    verified_on_disk = $false
}

function Get-PeMachine([string]$Path) {
    $reader = [IO.BinaryReader]::new([IO.File]::OpenRead($Path))
    try {
        if ($reader.ReadUInt16() -ne 0x5a4d) { throw "Missing DOS header: $Path" }
        $reader.BaseStream.Position = 0x3c
        $reader.BaseStream.Position = $reader.ReadUInt32()
        if ($reader.ReadUInt32() -ne 0x4550) { throw "Missing PE signature: $Path" }
        '{0:X4}' -f $reader.ReadUInt16()
    } finally {
        $reader.Dispose()
    }
}

function Get-NativeArm64Tool([string]$Path) {
    $file = (Get-Item -LiteralPath $Path).FullName
    if ((Get-PeMachine $file) -ne 'AA64') { throw "Expected a native ARM64 executable: $file" }
    $file
}

function Invoke-Git([string[]]$Arguments) {
    $result = & $git -c core.autocrlf=false -c core.longpaths=true @Arguments 2>&1
    $code = $LASTEXITCODE
    if ($code -ne 0) { throw "Git exited ${code}: $($Arguments -join ' ')`n$($result -join "`n")" }
    $result
}

function Assert-PinnedCheckout([string]$Path, [switch]$TrackedOnly) {
    $top = Invoke-Git @('-C', $Path, 'rev-parse', '--show-toplevel')
    if ([IO.Path]::GetFullPath($top) -ne $Path) { throw "Not a checkout root: $Path" }
    $head = Invoke-Git @('-C', $Path, 'rev-parse', 'HEAD', 'HEAD^{tree}')
    if ($head[0] -ne $commit -or $head[1] -ne $tree) { throw "Checkout $Path does not match $commit (tree $tree)." }
    $flags = if ($TrackedOnly) { '--untracked-files=no' } else { '--untracked-files=all', '--ignored=matching' }
    $changes = Invoke-Git (@('-C', $Path, 'status', '--porcelain=v1') + $flags)
    if ($changes) { throw "Checkout $Path is not clean:`n$($changes -join "`n")" }
    [ordered]@{ commit = $head[0]; tree = $head[1] }
}

function Invoke-CmakeStep([string]$Step, [string[]]$Arguments) {
    $file = Join-Path $work "$Step.log"
    $command = [ordered]@{ executable = $cmake; arguments = $Arguments; log = $file; exit_code = $null }
    $receipt.commands[$Step] = $command
    ('{0} {1}' -f $cmake, ($Arguments | ConvertTo-Json -Compress)) | Set-Content -LiteralPath $file
    & $cmake @Arguments 2>&1 | Tee-Object -FilePath $file -Append | ForEach-Object { Write-Host "$_" }
    $command.exit_code = $LASTEXITCODE
    "Exit code: $($command.exit_code)" | Add-Content -LiteralPath $file
    if ($command.exit_code -ne 0) { throw "CMake $Step exited $($command.exit_code); see $file." }
}

$work = [IO.Path]::GetFullPath($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WorkDirectory)).TrimEnd('\', '/')
$parent = Get-Item -LiteralPath (Split-Path -Parent $work)
if ($parent -isnot [IO.DirectoryInfo]) { throw 'WorkDirectory must have an existing filesystem parent.' }
for ($ancestor = $parent; $ancestor; $ancestor = $ancestor.Parent) {
    if (($ancestor.Attributes -band [IO.FileAttributes]::ReparsePoint) -or (Test-Path -LiteralPath "$($ancestor.FullName)/.git")) {
        throw 'WorkDirectory must be outside Git checkouts and must not pass through junctions or symlinks.'
    }
}
# No -Force: even an existing empty directory is not reusable.
$work = (New-Item -ItemType Directory -Path $work).FullName
$src = Join-Path $work 'src'
$build = Join-Path $work 'build'
$receiptPath = Join-Path $work 'build-receipt.json'
$receipt = [ordered]@{
    status = 'failed'
    started_utc = [DateTime]::UtcNow.ToString('o')
    source = [ordered]@{ repository = $repository; branch_at_pin = 'n1x'; pin = $commit; expected_tree = $tree; path = $src }
    model_pack_pin = $pack
    toolchain = [ordered]@{}
    commands = [ordered]@{}
    artifact = $null
}

# Use process-local variables only; restore them when invoked from an existing shell.
$environment = @{}
function Set-BuildEnvironment([string]$Name, $Value) {
    $environment[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
    Set-Item -LiteralPath "Env:$Name" -Value $Value
}

try {
    $git = (Get-Command git.exe -CommandType Application | Select-Object -First 1).Source
    $windows = Get-Item -LiteralPath $WindowsSdkRoot
    $cuda = (Get-Item -LiteralPath $CudaRoot).FullName
    $series, $toolSeries, $nvccVersion, $cudaRelease, $vsRange = if ($DiagnosticVs2022) {
        '19.44', '14.44', '13.4.92', '13.4.3', '[17.14,17.15)'
    } else {
        '19.52', '14.52', '13.5.37', '13.5.0', '[18.0,19.0)'
    }
    $mode = if ($MsvcToolsetRoot) { 'unpackaged-msvc-14.52' } elseif ($DiagnosticVs2022) { 'vs2022-diagnostic' } else { 'vs2026-registered' }
    $vs = $null
    $instance = $null
    $receipt.toolchain = [ordered]@{
        mode = $mode; host_os = [Environment]::OSVersion.VersionString; host_arch = 'ARM64'; cuda_root = $cuda
        required_msvc_series = $series; required_nvcc_version = $nvccVersion; windows_sdk_version = $WindowsSdkVersion
        cuda_redist_manifest = "https://developer.download.nvidia.com/compute/cuda/redist/redistrib_$cudaRelease.json"
    }
    if (-not $MsvcToolsetRoot) {
        $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
        if ($VisualStudioPath) { $vs = (Get-Item -LiteralPath $VisualStudioPath).FullName }
        $instances = & $vswhere -products '*' -prerelease -version $vsRange -format json -utf8 | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0) { throw "vswhere failed for $vsRange." }
        foreach ($candidate in $instances) {
            if ($vs -and $candidate.installationPath -ne $vs) { continue }
            if (-not (Test-Path -LiteralPath "$($candidate.installationPath)/VC/Tools/MSVC" -PathType Container)) { continue }
            $toolsets = Get-ChildItem -Path "$($candidate.installationPath)/VC/Tools/MSVC/$toolSeries.*" -Directory |
                Where-Object { Test-Path -LiteralPath "$($_.FullName)/bin/Hostarm64/arm64/cl.exe" } |
                Sort-Object { [version]$_.Name } -Descending
            if ($toolsets) {
                $instance = $candidate
                $MsvcToolsetRoot = @($toolsets)[0].FullName
                break
            }
        }
        if (-not $instance) { throw "No registered VS $vsRange instance with native ARM64 MSVC $toolSeries. See the side-by-side installation guidance above." }
        $vs = $instance.installationPath
        $receipt.toolchain.visual_studio_path = $vs
        $receipt.toolchain.visual_studio_version = $instance.installationVersion
    }
    $toolsetDirectory = Get-Item -LiteralPath $MsvcToolsetRoot
    $toolset = $toolsetDirectory.FullName
    $vc = $toolsetDirectory.Parent.Parent.Parent.FullName
    $msvcBin = Join-Path $toolset 'bin/Hostarm64/arm64'
    $cl = Get-NativeArm64Tool (Join-Path $msvcBin 'cl.exe')
    $link = Get-NativeArm64Tool (Join-Path $msvcBin 'link.exe')
    $msvcVersion = (Get-Item -LiteralPath $cl).VersionInfo.FileVersion
    $receipt.toolchain.msvc = [ordered]@{ path = $cl; version = $msvcVersion; toolset = $toolset; linker = $link }
    if (-not $msvcVersion.StartsWith("$series.") -or $DiagnosticVs2022 -and $msvcVersion -ne '19.44.35230.0') {
        throw "Unexpected MSVC $msvcVersion for $mode. Expected $series."
    }
    if (-not $vs) {
        # nvcc recognizes the Windows toolchain by looking for these adjacent files,
        # even with --use-local-env. Check the original payload, not dummy markers.
        $vcvars = [ordered]@{
            'vcvarsall.bat' = '693b4a30c7379e84d2675101a8d47178cf62f45df2e2f09be5c206107e9c9ca2'
            'vcvarsarm64.bat' = 'fc3ce9d63ca0cc9a7c285806ebc9e999a372a2eb19038d6e19ce89d413c1b32b'
        }
        foreach ($name in $vcvars.Keys) {
            $file = "$vc/Auxiliary/Build/$name"
            if (-not (Test-Path -LiteralPath $file -PathType Leaf) -or (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $vcvars[$name]) {
                throw "Unpackaged MSVC needs the original Microsoft.VisualCpp.Tools.VCVars 14.52.37029 payload at $vc/Auxiliary/Build; missing or mismatched $name."
            }
        }
        $receipt.toolchain.msvc.vcvars = $vcvars
    }
    $sdk = $windows.FullName
    $sdkBin = Join-Path $sdk "bin/$WindowsSdkVersion/arm64"
    $rc = Get-NativeArm64Tool (Join-Path $sdkBin 'rc.exe')
    $mt = Get-NativeArm64Tool (Join-Path $sdkBin 'mt.exe')
    $include = @("$toolset/include") + @('ucrt', 'shared', 'um', 'winrt', 'cppwinrt' | ForEach-Object { "$sdk/Include/$WindowsSdkVersion/$_" })
    $lib = @("$toolset/lib/arm64", "$sdk/Lib/$WindowsSdkVersion/ucrt/arm64", "$sdk/Lib/$WindowsSdkVersion/um/arm64")
    Get-Item -LiteralPath @("$toolset/include/vcruntime.h", "$toolset/lib/arm64/libcmt.lib", "$sdk/Lib/$WindowsSdkVersion/um/arm64/kernel32.lib", "$sdk/Lib/$WindowsSdkVersion/ucrt/arm64/ucrt.lib") | Out-Null
    $receipt.toolchain.windows_sdk_root = $sdk
    $receipt.toolchain.resource_compiler = $rc
    $receipt.toolchain.manifest_tool = $mt
    if ($vs) {
        $cmakeTools = "$vs/Common7/IDE/CommonExtensions/Microsoft/CMake"
        if (-not $CMakePath) { $CMakePath = "$cmakeTools/CMake/bin/cmake.exe" }
        if (-not $NinjaPath) { $NinjaPath = "$cmakeTools/Ninja/ninja.exe" }
    } else {
        if (-not $CMakePath) { $CMakePath = (Get-Command cmake.exe -CommandType Application | Select-Object -First 1).Source }
        if (-not $NinjaPath) { $NinjaPath = (Get-Command ninja.exe -CommandType Application | Select-Object -First 1).Source }
    }
    $cmake = Get-NativeArm64Tool $CMakePath
    $ninja = Get-NativeArm64Tool $NinjaPath
    $nvcc = Get-NativeArm64Tool "$cuda/bin/nvcc.exe"
    Get-Item -LiteralPath @("$cuda/lib/arm64/cudart.lib", "$cuda/lib/arm64/cublas.lib", "$cuda/bin/arm64/cudart64_13.dll", "$cuda/bin/arm64/cublas64_13.dll") | Out-Null
    $cmakeVersion = & $cmake --version
    if ($LASTEXITCODE -ne 0 -or $cmakeVersion[0] -notmatch '^cmake version (\d+\.\d+(?:\.\d+)?)' -or [version]$Matches[1] -lt [version]'3.24') {
        throw 'Basalt requires CMake 3.24 or newer.'
    }
    $receipt.toolchain.cmake = [ordered]@{ path = $cmake; version = $Matches[1] }
    $ninjaVersion = & $ninja --version
    if ($LASTEXITCODE -ne 0) { throw "Could not identify Ninja at $ninja." }
    $receipt.toolchain.ninja = [ordered]@{ path = $ninja; version = $ninjaVersion }
    $nvccBanner = & $nvcc --version
    $receipt.toolchain.nvcc = [ordered]@{ path = $nvcc; banner = $nvccBanner }
    if ($LASTEXITCODE -ne 0 -or ($nvccBanner -join "`n") -notmatch "\bV$([regex]::Escape($nvccVersion))\b") {
        throw "Expected native nvcc $nvccVersion for $mode."
    }

    foreach ($name in @('CL', '_CL_', 'LINK', '_LINK_', 'CC', 'CXX', 'CFLAGS', 'CXXFLAGS', 'LDFLAGS', 'CUDAFLAGS', 'CUDAARCHS', 'CUDACXX', 'CUDAHOSTCXX', 'NVCC_CCBIN', 'NVCC_APPEND_FLAGS', 'CMAKE_PREFIX_PATH', 'CMAKE_TOOLCHAIN_FILE', 'LIBPATH', 'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_CONFIG_COUNT', 'GIT_CONFIG_PARAMETERS')) {
        Set-BuildEnvironment $name $null
    }
    Set-BuildEnvironment 'PATH' "$msvcBin;$sdkBin;$cuda/bin;$cuda/bin/arm64;$env:PATH"
    Set-BuildEnvironment 'INCLUDE' ($include -join ';')
    Set-BuildEnvironment 'LIB' ($lib -join ';')
    Set-BuildEnvironment 'CUDA_PATH' $cuda
    Set-BuildEnvironment 'VCToolsInstallDir' "$toolset\"
    Set-BuildEnvironment 'VCToolsVersion' $toolsetDirectory.Name
    Set-BuildEnvironment 'VSCMD_ARG_HOST_ARCH' 'arm64'
    Set-BuildEnvironment 'VSCMD_ARG_TGT_ARCH' 'arm64'
    Set-BuildEnvironment 'WindowsSdkDir' "$sdk\"
    Set-BuildEnvironment 'WindowsSDKVersion' "$WindowsSdkVersion\"
    # CMake's preliminary CUDA compiler ID calls nvcc without CMAKE_CUDA_FLAGS.
    Set-BuildEnvironment 'NVCC_PREPEND_FLAGS' '--use-local-env'
    $receipt.toolchain.nvcc.prepend_flags = $env:NVCC_PREPEND_FLAGS
    Set-BuildEnvironment 'CUDA_VISIBLE_DEVICES' '-1'

    $fetchFrom = $repository
    if ($SourceCheckout) {
        $fetchFrom = (Get-Item -LiteralPath $SourceCheckout).FullName
        $null = Assert-PinnedCheckout $fetchFrom
        $receipt.source.seed_checkout = $fetchFrom
    }
    Invoke-Git @('init', '--quiet', '--template=', $src) | Out-Null
    Invoke-Git @('-C', $src, 'fetch', '--no-tags', '--depth=1', $fetchFrom, $commit) | Out-Null
    Invoke-Git @('-C', $src, 'checkout', '--quiet', '--detach', $commit) | Out-Null
    $receipt.source.identity = Assert-PinnedCheckout $src
    $receipt.source.clean_before_build = $true

    # The upstream wrapper picks the latest registered VS and builds all tests/tools.
    # Reuse its Release/Ninja configuration, but identify the compilers and build only
    # the upstream basalt serve target. Its upstream bin/ layout stays in the fresh clone.
    Invoke-CmakeStep 'configure' @(
        '-S', $src, '-B', $build, '-G', 'Ninja', '-DCMAKE_BUILD_TYPE=Release', '-DBUILD_TESTING=OFF',
        '-DCMAKE_CUDA_ARCHITECTURES=121', '-DCMAKE_CUDA_FLAGS:STRING=-target-dir=arm64 --use-local-env',
        "-DCMAKE_C_COMPILER:FILEPATH=$cl", "-DCMAKE_CXX_COMPILER:FILEPATH=$cl", "-DCMAKE_CUDA_HOST_COMPILER:FILEPATH=$cl",
        "-DCMAKE_CUDA_COMPILER:FILEPATH=$nvcc", "-DCMAKE_MAKE_PROGRAM:FILEPATH=$ninja", "-DCUDAToolkit_ROOT:PATH=$cuda",
        "-DCMAKE_LINKER:FILEPATH=$link", "-DCMAKE_RC_COMPILER:FILEPATH=$rc", "-DCMAKE_MT:FILEPATH=$mt"
    )
    $actual = [ordered]@{}
    foreach ($line in (Get-Content -LiteralPath "$build/CMakeCache.txt")) {
        if ($line -match '^(CMAKE_(?:C_COMPILER|CXX_COMPILER|CUDA_COMPILER|CUDA_HOST_COMPILER|CUDA_ARCHITECTURES|CUDA_FLAGS|GENERATOR|MAKE_PROGRAM|BUILD_TYPE|LINKER|RC_COMPILER|MT)|CUDAToolkit_ROOT|BASALT_MODELS|BUILD_TESTING):[^=]+=(.*)$') {
            $actual[$Matches[1]] = $Matches[2]
        }
    }
    $receipt.toolchain.configured = $actual
    $expected = [ordered]@{
        CMAKE_C_COMPILER = $cl; CMAKE_CXX_COMPILER = $cl; CMAKE_CUDA_COMPILER = $nvcc; CMAKE_CUDA_HOST_COMPILER = $cl
        CMAKE_MAKE_PROGRAM = $ninja; CUDAToolkit_ROOT = $cuda; CMAKE_LINKER = $link; CMAKE_RC_COMPILER = $rc; CMAKE_MT = $mt
    }
    foreach ($key in $expected.Keys) {
        if (-not $actual[$key] -or [IO.Path]::GetFullPath($actual[$key]) -ne $expected[$key]) { throw "CMake did not select the requested ${key}: $($actual[$key])" }
    }
    if ($actual.CMAKE_CUDA_ARCHITECTURES -ne '121' -or $actual.CMAKE_BUILD_TYPE -ne 'Release' -or $actual.CMAKE_GENERATOR -ne 'Ninja' -or
        -not (Select-String -LiteralPath "$work/configure.log" -SimpleMatch 'basalt: Arm64, NEON CPU kernels; CUDA arch 121' -Quiet)) {
        throw 'The configure log/cache did not confirm the ARM64 Release / NVIDIA compute capability 12.1 target.'
    }
    $receipt.toolchain.configured_cpu = 'ARM64 (NEON)'
    Invoke-CmakeStep 'build' @('--build', $build, '--target', 'basalt', '--parallel', [string]$Jobs)
    $null = Assert-PinnedCheckout $src -TrackedOnly
    $receipt.source.tracked_clean_after_build = $true
    $engine = Get-Item -LiteralPath "$src/bin/basalt.exe"
    $machine = Get-PeMachine $engine.FullName
    if ($machine -ne 'AA64') { throw "Built PE machine $machine, expected native ARM64 (AA64)." }
    $receipt.artifact = [ordered]@{
        path = $engine.FullName; bytes = $engine.Length; pe_machine = $machine
        sha256 = (Get-FileHash -LiteralPath $engine.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    $receipt.status = 'passed'
} catch {
    $receipt.error = $_.Exception.Message
    throw
} finally {
    foreach ($name in $environment.Keys) { Set-Item -LiteralPath "Env:$name" -Value $environment[$name] }
    $receipt.finished_utc = [DateTime]::UtcNow.ToString('o')
    $receipt | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $receiptPath -Encoding utf8
    Write-Host "Build receipt: $receiptPath"
}
