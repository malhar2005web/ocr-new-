$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir
$DistDir = Join-Path $ScriptDir "dist"
$BuildDir = Join-Path $ScriptDir "build"
$SpecFile = Join-Path $ScriptDir "PCS_ANPR.spec"
$CSharpLib = Join-Path $ScriptDir "csharp\PCS.Anpr\AnprClient.cs"
$CSharpDesktop = Join-Path $ScriptDir "csharp\PCS.Anpr.Desktop\Program.cs"

Write-Host "1/3 Building single-file offline PCS_ANPR.exe (Pure ONNX + RapidOCR)..." -ForegroundColor Cyan
Set-Location $RepoRoot
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

py -m PyInstaller --noconfirm --clean `
    --distpath $DistDir `
    --workpath $BuildDir `
    $SpecFile

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed with exit code $LASTEXITCODE"
}

$ExePath = Join-Path $DistDir "PCS_ANPR.exe"
if (-not (Test-Path $ExePath)) {
    throw "Expected single EXE not found at $ExePath"
}

$FxDir = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319"
$RoslynCsc = Get-ChildItem "C:\Program Files\dotnet\sdk\*\Roslyn\bincore\csc.dll" | Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
$DllPath = Join-Path $DistDir "PCS.Anpr.dll"
$XmlPath = Join-Path $DistDir "PCS.Anpr.xml"
$DesktopExePath = Join-Path $DistDir "PCS_ANPR_App.exe"

Write-Host "2/3 Building AnyCPU C# wrapper PCS.Anpr.dll..." -ForegroundColor Cyan
dotnet exec $RoslynCsc `
    /target:library /platform:anycpu /optimize+ `
    /out:"$DllPath" `
    /doc:"$XmlPath" `
    /r:"$FxDir\mscorlib.dll" `
    /r:"$FxDir\System.dll" `
    /r:"$FxDir\System.Core.dll" `
    /r:"$FxDir\System.Runtime.Serialization.dll" `
    /r:"$FxDir\System.Xml.dll" `
    "$CSharpLib"

if ($LASTEXITCODE -ne 0 -or -not (Test-Path $DllPath)) {
    throw "C# DLL build failed with exit code $LASTEXITCODE"
}

Write-Host "3/3 Building native Windows Desktop GUI app PCS_ANPR_App.exe (no CMD, no browser)..." -ForegroundColor Cyan
dotnet exec $RoslynCsc `
    /target:winexe /platform:anycpu /optimize+ `
    /out:"$DesktopExePath" `
    /r:"$FxDir\mscorlib.dll" `
    /r:"$FxDir\System.dll" `
    /r:"$FxDir\System.Core.dll" `
    /r:"$FxDir\System.Drawing.dll" `
    /r:"$FxDir\System.Windows.Forms.dll" `
    /r:"$FxDir\System.Runtime.Serialization.dll" `
    /r:"$FxDir\System.Xml.dll" `
    /r:"$DllPath" `
    "$CSharpDesktop"

if ($LASTEXITCODE -ne 0 -or -not (Test-Path $DesktopExePath)) {
    throw "Desktop GUI EXE build failed with exit code $LASTEXITCODE"
}

Write-Host "Build completed successfully:" -ForegroundColor Green
Write-Host "  Desktop GUI App : $DesktopExePath" -ForegroundColor Green
Write-Host "  Offline Engine  : $ExePath" -ForegroundColor Green
Write-Host "  C# Wrapper DLL  : $DllPath" -ForegroundColor Green
