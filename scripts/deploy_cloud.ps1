param(
    [switch]$SkipTests,
    [switch]$BackendOnly,
    [switch]$FrontendOnly
)

$ErrorActionPreference = "Stop"

if ($BackendOnly -and $FrontendOnly) {
    Write-Host "[deploy_cloud] Cannot set both -BackendOnly and -FrontendOnly." -ForegroundColor Red
    exit 1
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
$CloudDir = Join-Path $RepoRoot "_cloud_server_ref"
$BackendPatchName = "rpa_full_patch.tar.gz"
$BackendPatchPath = Join-Path $CloudDir $BackendPatchName
$FrontendPatchName = "frontend_dist.tar.gz"
$FrontendPatchPath = Join-Path $RepoRoot $FrontendPatchName
$DistDir = Join-Path $RepoRoot "dist"
$RemoteHost = "ubuntu@159.75.137.33"
$RemoteBackendDir = "/home/ubuntu/netdisk_server"
$RemoteWebDir = "/var/www/netdisk"

$DeployFrontend = -not $BackendOnly
$DeployBackend = -not $FrontendOnly

Push-Location $RepoRoot
try {
    if ($DeployBackend -and (-not $SkipTests)) {
        Write-Host "[deploy_cloud] 1/5 Running Python unit tests..." -ForegroundColor Cyan
        python -m unittest discover -s "_cloud_server_ref/tests" -p "test_*.py" -v
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[deploy_cloud] Unit tests failed (exit $LASTEXITCODE). Deployment aborted!" -ForegroundColor Red
            exit 1
        }
    } else {
        Write-Host "[deploy_cloud] 1/5 Skipping Python unit tests." -ForegroundColor Yellow
    }

    if ($DeployFrontend) {
        Write-Host "[deploy_cloud] 2/5 Building frontend production bundle (npm run build)..." -ForegroundColor Cyan
        if (Test-Path (Join-Path $DistDir "assets")) {
            Remove-Item -Recurse -Force (Join-Path $DistDir "assets")
        }
        npm run build
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[deploy_cloud] npm run build failed (exit $LASTEXITCODE)." -ForegroundColor Red
            exit 1
        }
        if (-not (Test-Path (Join-Path $DistDir "index.html"))) {
            Write-Host "[deploy_cloud] dist/index.html missing after build." -ForegroundColor Red
            exit 1
        }
        if (Test-Path $FrontendPatchPath) {
            Remove-Item -Force $FrontendPatchPath
        }
        Write-Host "[deploy_cloud] 3/5 Packing & uploading frontend dist/ to ${RemoteHost}:${RemoteWebDir}..." -ForegroundColor Cyan
        Push-Location $DistDir
        try {
            tar -czf "..\$FrontendPatchName" --exclude="DCM_RemoteAgent.exe" --exclude="DCM_RemoteAgent.zip" .
        }
        finally {
            Pop-Location
        }
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[deploy_cloud] Frontend tar failed (exit $LASTEXITCODE)." -ForegroundColor Red
            exit 1
        }
        scp $FrontendPatchName "${RemoteHost}:/tmp/${FrontendPatchName}"
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[deploy_cloud] Frontend scp failed (exit $LASTEXITCODE)." -ForegroundColor Red
            exit 1
        }
        $WebCmd = "sudo mkdir -p $RemoteWebDir && sudo rm -rf $RemoteWebDir/assets && sudo tar --no-same-owner -xzf /tmp/$FrontendPatchName -C $RemoteWebDir && sudo chown -R www-data:www-data $RemoteWebDir && rm -f /tmp/$FrontendPatchName && ls -la $RemoteWebDir/index.html"
        ssh $RemoteHost $WebCmd
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[deploy_cloud] Remote frontend extraction failed (exit $LASTEXITCODE)." -ForegroundColor Red
            exit 1
        }
        if (Test-Path $FrontendPatchPath) {
            Remove-Item -Force $FrontendPatchPath
        }
    }

    if ($DeployBackend) {
        Set-Location $CloudDir
        if (Test-Path $BackendPatchPath) {
            Remove-Item -Force $BackendPatchPath
        }

        Write-Host "[deploy_cloud] 4/5 Packing & uploading backend app/rpa and app/routers/rpa.py..." -ForegroundColor Cyan
        tar -czf $BackendPatchName --exclude=__pycache__ --exclude=*.pyc app/rpa app/routers/rpa.py
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[deploy_cloud] Backend tar failed (exit $LASTEXITCODE)." -ForegroundColor Red
            exit 1
        }

        scp $BackendPatchName "${RemoteHost}:${RemoteBackendDir}/"
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[deploy_cloud] Backend scp failed (exit $LASTEXITCODE)." -ForegroundColor Red
            exit 1
        }

        Write-Host "[deploy_cloud] 5/5 Extracting backend, restarting netdisk & verifying health..." -ForegroundColor Cyan
        $RemoteCmd = "cd $RemoteBackendDir && tar -xzf $BackendPatchName && rm -f $BackendPatchName && sudo systemctl restart netdisk && sleep 3 && sudo systemctl is-active netdisk && curl -sS -i http://127.0.0.1:8000/api/health"
        ssh $RemoteHost $RemoteCmd
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[deploy_cloud] Remote restart or health check failed (exit $LASTEXITCODE)." -ForegroundColor Red
            exit 1
        }

        if (Test-Path $BackendPatchPath) {
            Remove-Item -Force $BackendPatchPath
        }
    }

    Write-Host "[deploy_cloud] Checking public HTTPS entry https://www.dacsmy.online:8443/ ..." -ForegroundColor Cyan
    $HttpCode = curl.exe -sk -o NUL -w "%{http_code}" https://www.dacsmy.online:8443/
    Write-Host "[deploy_cloud] Public HTTPS HTTP status: $HttpCode" -ForegroundColor Green
    Write-Host "[deploy_cloud] Full-stack cloud deployment completed successfully!" -ForegroundColor Green
}
finally {
    Pop-Location
}
