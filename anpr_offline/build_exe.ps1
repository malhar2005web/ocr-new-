$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir
$DistDir = Join-Path $ScriptDir "dist"
$BuildDir = Join-Path $ScriptDir "build"
$SpecFile = Join-Path $ScriptDir "PCS_ANPR_Service.spec"

Write-Host "Building standalone offline PCS_ANPR_Service.exe..." -ForegroundColor Cyan
Set-Location $RepoRoot

py -m PyInstaller --noconfirm --clean `
    --distpath $DistDir `
    --workpath $BuildDir `
    $SpecFile

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed with exit code $LASTEXITCODE"
}

$ExePath = Join-Path $DistDir "PCS_ANPR_Service\PCS_ANPR_Service.exe"
if (-not (Test-Path $ExePath)) {
    throw "Expected EXE not found at $ExePath"
}

Write-Host "Build completed successfully: $ExePath" -ForegroundColor Green
