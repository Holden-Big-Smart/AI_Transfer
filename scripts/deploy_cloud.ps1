param(
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$CloudDir = Join-Path $RepoRoot "_cloud_server_ref"
$PatchName = "rpa_full_patch.tar.gz"
$PatchPath = Join-Path $CloudDir $PatchName
$RemoteHost = "ubuntu@159.75.137.33"
$RemoteDir = "/home/ubuntu/netdisk_server"

Push-Location $RepoRoot
try {
    if (-not $SkipTests) {
        Write-Host "[deploy_cloud] 1/4 Running Python unit tests..." -ForegroundColor Cyan
        python -m unittest discover -s "_cloud_server_ref/tests" -p "test_*.py" -v
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[deploy_cloud] Unit tests failed (exit $LASTEXITCODE). Deployment aborted!" -ForegroundColor Red
            exit 1
        }
    } else {
        Write-Host "[deploy_cloud] Skipping unit tests (-SkipTests)." -ForegroundColor Yellow
    }

    Set-Location $CloudDir
    if (Test-Path $PatchPath) {
        Remove-Item -Force $PatchPath
    }

    Write-Host "[deploy_cloud] 2/4 Packing app/rpa and app/routers/rpa.py..." -ForegroundColor Cyan
    tar -czf $PatchName --exclude=__pycache__ --exclude=*.pyc app/rpa app/routers/rpa.py
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[deploy_cloud] tar failed (exit $LASTEXITCODE)." -ForegroundColor Red
        exit 1
    }

    Write-Host "[deploy_cloud] 3/4 Uploading $PatchName to ${RemoteHost}:${RemoteDir}/..." -ForegroundColor Cyan
    scp $PatchName "${RemoteHost}:${RemoteDir}/"
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[deploy_cloud] scp failed (exit $LASTEXITCODE)." -ForegroundColor Red
        exit 1
    }

    Write-Host "[deploy_cloud] 4/4 Extracting and restarting netdisk service..." -ForegroundColor Cyan
    $RemoteCmd = "cd $RemoteDir && tar -xzf $PatchName && rm -f $PatchName && sudo systemctl restart netdisk && sleep 3 && sudo systemctl is-active netdisk && curl -sS -i http://127.0.0.1:8000/api/health"
    ssh $RemoteHost $RemoteCmd
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[deploy_cloud] Remote restart or health check failed (exit $LASTEXITCODE)." -ForegroundColor Red
        exit 1
    }

    if (Test-Path $PatchPath) {
        Remove-Item -Force $PatchPath
    }
    Write-Host "[deploy_cloud] Cloud deployment completed and health check passed!" -ForegroundColor Green
}
finally {
    Pop-Location
}
