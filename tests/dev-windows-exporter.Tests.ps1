$ErrorActionPreference = 'Stop'
$devScript = Join-Path (Split-Path $PSScriptRoot -Parent) 'dev.ps1'

$tokens = $null
$parseErrors = $null
[System.Management.Automation.Language.Parser]::ParseFile(
    $devScript, [ref]$tokens, [ref]$parseErrors
) | Out-Null
if ($parseErrors) {
    throw ($parseErrors -join "`n")
}

$allMetrics = @(
    'up', 'windows_cpu_time_total', 'windows_memory_committed_bytes', 'windows_memory_commit_limit',
    'windows_gpu_engine_time_seconds', 'windows_gpu_adapter_memory_dedicated_bytes'
)

function docker {
    if ($args[0] -ne 'compose') {
        throw "Expected Docker Compose, received $args"
    }
    $dockerCalls.Add(($args -join ' '))
    $global:LASTEXITCODE = 0
    if ($args -contains '--format') {
        if ($case.ConfigError) {
            $global:LASTEXITCODE = 1
            return
        }
        # JSON rut gon tu Docker Compose config cho file mount do .env chon.
        return @"
{"services":{"prometheus":{"volumes":[{"type":"bind","source":"$($case.Source)","target":"/etc/prometheus/prometheus.yml"}]}}}
"@
    }
    if ($args -contains 'port') {
        if ($case.NoPort) {
            $global:LASTEXITCODE = 1
            return
        }
        return '127.0.0.1:19091'
    }
    if ($case.ComposeExit) {
        $global:LASTEXITCODE = $case.ComposeExit
    }
}

function Invoke-WebRequest {
    param($Uri, [switch]$UseBasicParsing, $TimeoutSec, $OperationTimeoutSeconds, $MaximumRedirection)
    $webCalls.Add($Uri)
    if ($Uri -ne 'http://127.0.0.1:9182/health' -or $TimeoutSec -ne 2 -or
        ($PSVersionTable.PSVersion -ge [version]'7.4' -and $OperationTimeoutSeconds -ne 2)) {
        throw "Unexpected exporter request $Uri"
    }
    if ($case.LocalError) {
        throw 'Synthetic connection failure'
    }
    return @{ StatusCode = 200 }
}

function Invoke-RestMethod {
    param($Uri, [switch]$UseBasicParsing, $TimeoutSec, $OperationTimeoutSeconds, $MaximumRedirection, $Body)
    $webCalls.Add($Uri)
    if ($Uri -ne 'http://127.0.0.1:19091/api/v1/query' -or $TimeoutSec -ne 2 -or
        ($PSVersionTable.PSVersion -ge [version]'7.4' -and $OperationTimeoutSeconds -ne 2) -or
        $Body.query -notmatch 'up\{job="windows"' -or $Body.timeout -ne '2s') {
        throw "Unexpected Prometheus request $Uri"
    }
    foreach ($name in $allMetrics) {
        if ($Body.query -notmatch [regex]::Escape($name)) {
            throw "Missing metric in query $name"
        }
    }
    if ($case.PromError) {
        throw 'Synthetic API failure'
    }
    $series = foreach ($name in $case.Metrics) {
        $value = if ($name -eq 'up' -and $case.ScrapeDown) { '0' } else { '1' }
        @{ metric = @{ __name__ = $name }; value = @(100, $value) }
    }
    return @{ status = 'success'; data = @{ resultType = 'vector'; result = @($series) } }
}

$windowsMount = 'C:\\repo\\deploy\\observability\\prometheus-windows.yml'
$cases = @(
    @{ Name = 'Windows via effective config'; Action = 'status'; Metrics = $allMetrics
        Calls = 3; Requests = 2; Expected = @('[OK] windows_exporter HTTP', '[OK] Prometheus scrape', '[OK] Prometheus CPU/RAM', '[OK] Prometheus GPU') }
    @{ Name = 'API-only config'; Source = '/repo/prometheus.yml'; Calls = 2; Requests = 0 }
    @{ Name = 'Monitoring disabled'; Flags = @{ NoMonitoring = $true }; Calls = 1; Requests = 0 }
    @{ Name = 'Compose failure'; ComposeExit = 17; Calls = 1; Requests = 0 }
    @{ Name = 'Config failure'; ConfigError = $true; Calls = 2; Requests = 0; Expected = @('[WARN] Docker Compose config') }
    @{ Name = 'Prometheus stopped'; NoPort = $true; Calls = 3; Requests = 1
        Expected = @('[OK] windows_exporter HTTP', '[WARN] Prometheus port') }
    @{ Name = 'Prometheus API unavailable'; PromError = $true; Calls = 3; Requests = 2
        Expected = @('[OK] windows_exporter HTTP', '[WARN] Prometheus API') }
    @{ Name = 'Exporter HTTP fails independently'; LocalError = $true; Metrics = $allMetrics; Calls = 3; Requests = 2
        Expected = @('[WARN] windows_exporter HTTP', '[OK] Prometheus scrape') }
    @{ Name = 'Awaiting first scrape'; Action = 'up'; Flags = @{ ExternalRedis = $true; NoFrontend = $true; Gpu = $true; Build = $true }
        Calls = 3; Requests = 2; Expected = @('[WARN] Prometheus scrape', 'chua co mau up') }
    @{ Name = 'Scrape down despite local HTTP'; Metrics = $allMetrics; ScrapeDown = $true; Calls = 3; Requests = 2
        Expected = @('[OK] windows_exporter HTTP', '[WARN] Prometheus scrape', 'up=0')
        Unexpected = @('[OK] Prometheus CPU/RAM', '[OK] Prometheus GPU') }
    @{ Name = 'Missing one RAM and GPU family'; Metrics = @('up', 'windows_cpu_time_total', 'windows_memory_committed_bytes', 'windows_gpu_engine_time_seconds')
        Calls = 3; Requests = 2
        Expected = @('[OK] Prometheus scrape', '[WARN] Prometheus CPU/RAM', 'windows_memory_commit_limit', '[WARN] Prometheus GPU', 'windows_gpu_adapter_memory_dedicated_bytes') }
    @{ Name = 'GPU optional'; Metrics = $allMetrics[0..3]; Calls = 3; Requests = 2
        Expected = @('[OK] Prometheus CPU/RAM', '[WARN] Prometheus GPU') }
)

$originalConfig = $env:PUQ_PROMETHEUS_CONFIG
try {
    $env:PUQ_PROMETHEUS_CONFIG = 'prometheus.yml'
    foreach ($case in $cases) {
        if (-not $case.Source) { $case.Source = $windowsMount }
        $flags = if ($case.Flags) { $case.Flags } else { @{} }
        $action = if ($case.Action) { $case.Action } else { 'status' }
        $dockerCalls = [System.Collections.Generic.List[string]]::new()
        $webCalls = [System.Collections.Generic.List[string]]::new()
        $output = (& $devScript $action @flags 6>&1 | Out-String)
        $exitCode = $LASTEXITCODE
        if ($dockerCalls.Count -ne $case.Calls -or $webCalls.Count -ne $case.Requests -or
            $exitCode -ne [int]$case.ComposeExit) {
            throw "$($case.Name) expected $($case.Calls) Docker calls, $($case.Requests) HTTP requests, exit $([int]$case.ComposeExit). Got $($dockerCalls.Count), $($webCalls.Count), $exitCode.`n$output"
        }
        foreach ($expected in $case.Expected) {
            if (-not $output.Contains($expected)) {
                throw "$($case.Name) missing '$expected' in output.`n$output"
            }
        }
        foreach ($unexpected in $case.Unexpected) {
            if ($output.Contains($unexpected)) {
                throw "$($case.Name) unexpectedly emitted '$unexpected'.`n$output"
            }
        }
        if ($dockerCalls.Count -gt 1 -and $dockerCalls[1] -notmatch ' -f docker-compose\.observability\.yaml .*--profile monitoring config --format json prometheus$') {
            throw "Config must use the same Compose overlay and profiles. Calls $dockerCalls"
        }
        if ($case.Flags.ExternalRedis -and $dockerCalls[0] -notmatch ' --profile gpu --profile monitoring up -d --build --no-deps api-gpu prometheus grafana$') {
            throw "GPU startup arguments changed. Calls $dockerCalls"
        }
        Write-Host "PASS $($case.Name)"
    }
} finally {
    $env:PUQ_PROMETHEUS_CONFIG = $originalConfig
}
Write-Host "PASS PowerShell parser and $($cases.Count) Windows exporter cases"
