# Run before model launch. The caller creates StopFile after the post-KV sample.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$OutputCsv, [Parameter(Mandatory)][string]$StopFile, [int]$GpuIndex = 0)
$ErrorActionPreference = 'Stop'
$writer = [IO.StreamWriter]::new([IO.File]::Open($OutputCsv, 'CreateNew', 'Write', 'Read'))
try {
    $writer.AutoFlush = $true
    $writer.WriteLine('utc,committed_bytes,commit_limit_bytes,headroom_bytes,gpu_used_mib,gpu_total_mib')
    while (-not (Test-Path -LiteralPath $StopFile)) {
        $sample = Get-Counter -Counter '\Memory\Committed Bytes','\Memory\Commit Limit'
        $committed, $limit = foreach ($counter in $sample.CounterSamples) {
            if ($counter.Status -notin 0,1) { throw "Invalid counter: $($counter.Path)" }
            [long]$counter.CookedValue
        }
        $gpu = & nvidia-smi -i $GpuIndex --query-gpu=memory.used,memory.total --format=csv,noheader,nounits
        if ($LASTEXITCODE -ne 0 -or $gpu -notmatch '^\s*(\d+),\s*(\d+)\s*$') { throw "Invalid GPU framebuffer counters: $gpu" }
        $writer.WriteLine(('{0},{1},{2},{3},{4},{5}' -f $sample.Timestamp.ToUniversalTime().ToString('o'), $committed, $limit, ($limit - $committed), $Matches[1], $Matches[2]))
        Start-Sleep -Milliseconds 1000
    }
} finally { $writer.Dispose() }
