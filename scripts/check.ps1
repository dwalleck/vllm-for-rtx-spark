[CmdletBinding()]
param(
    [ValidateSet('Native', 'Portable', 'BuildPreflight')][string]$Mode = 'Native',
    [string]$RuntimePython,
    [string]$CudaRoot
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$portable = Join-Path $PSScriptRoot 'check-portable.ps1'
if ($Mode -eq 'Portable') {
    & $portable
    exit $LASTEXITCODE
}

if (-not $IsWindows) { throw 'Native and BuildPreflight checks require Windows. Use -Mode Portable here.' }
$root = Split-Path $PSScriptRoot -Parent
$manifest = Get-Content -LiteralPath (Join-Path $root 'patches/vllm/manifest.json') -Raw | ConvertFrom-Json
$request = $manifest.platform.python
if ($RuntimePython) { $request = (Resolve-Path -LiteralPath $RuntimePython).Path }
$uv = (Get-Command uv -CommandType Application | Select-Object -First 1).Source
Push-Location $root
try {
    $python = & $uv python find --no-python-downloads $request
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $python = (Resolve-Path -LiteralPath $python).Path
} finally {
    Pop-Location
}

if ($Mode -eq 'BuildPreflight') {
    $arguments = @((Join-Path $PSScriptRoot 'build_vllm.py'), 'preflight')
    if ($CudaRoot) { $arguments += @('--cuda-root', $CudaRoot) }
    & $python -I -B @arguments
    exit $LASTEXITCODE
}

& $python -I -B (Join-Path $PSScriptRoot 'check_native.py')
$nativeExit = $LASTEXITCODE
& $portable
$portableExit = $LASTEXITCODE
if ($nativeExit -ne 0) { exit $nativeExit }
exit $portableExit
