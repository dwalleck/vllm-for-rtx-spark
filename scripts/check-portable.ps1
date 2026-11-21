[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$repoRoot = Split-Path -Parent $PSScriptRoot
$uvRun = @('--directory', $repoRoot, 'run', '--no-project', '--isolated', '--managed-python',
    '--python', '3.13', '--no-build')

# Offline CLI and unit contracts only; no serving or benchmark workloads.
& uv @uvRun --with-requirements benchmarks/requirements.txt python -m unittest discover -s benchmarks/tests -v
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# Lint the benchmark CLIs and their contract tests, not the native or vendored tree.
& uv @uvRun --with 'ruff==0.14.14' ruff check --config pyproject.toml benchmarks/evaluation benchmarks/throughput benchmarks/tests
exit $LASTEXITCODE
