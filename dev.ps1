param(
    [Parameter(Position = 0)]
    [ValidateSet('up', 'down', 'logs', 'status', 'config', 'restart')]
    [string]$Action = 'up',

    [Parameter(Position = 1)]
    [string]$Service,

    [switch]$Gpu,
    [switch]$NoMonitoring,
    [switch]$NoFrontend,
    [switch]$ExternalRedis,
    [switch]$Build
)

$ErrorActionPreference = 'Stop'
$device = if ($Gpu) { 'gpu' } else { 'cpu' }
$api = if ($Gpu) { 'api-gpu' } else { 'api-cpu' }

function Write-WindowsExporterDiagnostics {
    param([string[]]$ComposeOptions)

    # Compose co the ghi canh bao ra stderr ngay ca khi config hop le.
    $ErrorActionPreference = 'Continue'
    try {
        $json = & docker compose @ComposeOptions config --format json prometheus 2>$null
        if ($LASTEXITCODE -ne 0) { throw 'Compose config failed' }
        $prometheus = ($json -join "`n" | ConvertFrom-Json -ErrorAction Stop).services.prometheus
    } catch {
        Write-Host '[WARN] Docker Compose config: chay .\dev.ps1 config de kiem tra cau hinh.' -ForegroundColor Yellow
        return
    }
    $configMount = $prometheus.volumes | Where-Object { $_.target -eq '/etc/prometheus/prometheus.yml' }
    if ($configMount.source -notmatch '(^|[\\/])prometheus-windows\.yml$') {
        return
    }

    $httpOptions = @{ UseBasicParsing = $true; TimeoutSec = 2; MaximumRedirection = 0; ErrorAction = 'Stop' }
    if ($PSVersionTable.PSVersion -ge [version]'7.4') {
        $httpOptions.OperationTimeoutSeconds = 2
    }
    try {
        $response = Invoke-WebRequest -Uri 'http://127.0.0.1:9182/health' @httpOptions
        if ($response.StatusCode -ne 200) { throw 'Exporter health failed' }
        Write-Host '[OK] windows_exporter HTTP: http://127.0.0.1:9182/health'
    } catch {
        Write-Host '[WARN] windows_exporter HTTP: kiem tra .\scripts\setup-windows-exporter.ps1 -Action Status.' -ForegroundColor Yellow
    }

    $address = & docker compose @ComposeOptions port prometheus 9090 2>$null
    if ($LASTEXITCODE -ne 0 -or $address -notmatch '^127\.0\.0\.1:[0-9]+$') {
        Write-Host '[WARN] Prometheus port: kiem tra .\dev.ps1 logs prometheus.' -ForegroundColor Yellow
        return
    }

    $metricGroups = [ordered]@{
        'CPU/RAM' = @('windows_cpu_time_total', 'windows_memory_committed_bytes', 'windows_memory_commit_limit')
        'GPU' = @('windows_gpu_engine_time_seconds', 'windows_gpu_adapter_memory_dedicated_bytes')
    }
    $metricNames = ($metricGroups['CPU/RAM'] + $metricGroups['GPU']) -join '|'
    $labels = 'job="windows",instance="host.docker.internal:9182"'
    $query = @"
up{$labels} or count by (__name__) ({$labels,__name__=~"$metricNames"})
"@
    try {
        $result = Invoke-RestMethod -Uri "http://$address/api/v1/query" `
            -Body @{ query = $query; timeout = '2s' } @httpOptions
        if ($result.status -ne 'success' -or $result.data.resultType -ne 'vector') {
            throw 'Prometheus query failed'
        }
    } catch {
        Write-Host "[WARN] Prometheus API: kiem tra http://$address/-/ready." -ForegroundColor Yellow
        return
    }

    $series = $result.data.result
    $scrape = $series | Where-Object { $_.metric.__name__ -eq 'up' }
    if (-not $scrape) {
        Write-Host "[WARN] Prometheus scrape: chua co mau up; doi mot chu ky scrape (15s), kiem tra http://$address/targets va chay lai status." -ForegroundColor Yellow
        return
    }
    if ($scrape.value[1] -eq '0') {
        Write-Host "[WARN] Prometheus scrape: up=0; kiem tra http://$address/targets va ket noi host.docker.internal:9182." -ForegroundColor Yellow
        return
    }
    if ($scrape.value[1] -ne '1') {
        Write-Host "[WARN] Prometheus scrape: mau up khong hop le; kiem tra http://$address/targets." -ForegroundColor Yellow
        return
    }
    Write-Host '[OK] Prometheus scrape: windows up=1'

    $present = foreach ($sample in $series) { $sample.metric.__name__ }
    foreach ($group in $metricGroups.Keys) {
        $missing = $metricGroups[$group] | Where-Object { $_ -cnotin $present }
        if ($missing) {
            Write-Host "[WARN] Prometheus ${group}: thieu $($missing -join ', '); kiem tra collectors va bo dem Windows." -ForegroundColor Yellow
        } else {
            Write-Host "[OK] Prometheus ${group} metrics"
        }
    }
}

# Dung duong dan tuyet doi de lenh chay duoc tu moi thu muc.
Push-Location $PSScriptRoot
try {
    if ($Action -eq 'down') {
        # Bat tat ca profile app de "down" dung ca service da chay truoc do;
        # --remove-orphans dung Prometheus/Grafana cua cung Compose project.
        # Khong can mat khau Grafana de dung stack.
        $composeArgs = @('-f', 'docker-compose.yaml',
            '--profile', 'cpu', '--profile', 'gpu', '--profile', 'frontend',
            '--profile', 'redis', '--profile', 'pipeline', '--profile', 'pipeline-gpu',
            'down', '--remove-orphans')
    } else {
        $composeArgs = @('-f', 'docker-compose.yaml')
        if (-not $NoMonitoring) {
            $composeArgs += @('-f', 'docker-compose.observability.yaml')
        }
        $composeArgs += @('--profile', $device)
        if (-not $NoFrontend) {
            $composeArgs += @('--profile', 'frontend')
        }
        if (-not $NoMonitoring) {
            $composeArgs += @('--profile', 'monitoring')
        }
        $composeOptions = $composeArgs

        switch ($Action) {
            'up' {
                $composeArgs += @('up', '-d')
                if ($Build) {
                    $composeArgs += '--build'
                }
                if ($ExternalRedis) {
                    $composeArgs += @('--no-deps', $api)
                    if (-not $NoFrontend) {
                        $composeArgs += 'frontend'
                    }
                    if (-not $NoMonitoring) {
                        $composeArgs += @('prometheus', 'grafana')
                    }
                }
            }
            'logs' {
                $composeArgs += @('logs', '-f')
                if ($Service) {
                    $composeArgs += $Service
                }
            }
            'restart' {
                $composeArgs += @('restart', $(if ($Service) { $Service } else { $api }))
            }
            'status' { $composeArgs += 'ps' }
            'config' { $composeArgs += @('config', '--services') }
        }
    }

    & docker compose @composeArgs
    $code = $LASTEXITCODE

    if ($code -eq 0 -and $Action -in @('up', 'status') -and -not $NoMonitoring) {
        Write-WindowsExporterDiagnostics -ComposeOptions $composeOptions
    }
} finally {
    Pop-Location
}
exit $code
