$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir
$DistDir = Join-Path $ScriptDir "dist"
$BuildDir = Join-Path $ScriptDir "build"
$SpecFile = Join-Path $ScriptDir "PCS_ANPR.spec"
$CSharpFile = Join-Path $ScriptDir "csharp\PCS.Anpr\AnprClient.cs"

Write-Host "1/2 Building single-file offline PCS_ANPR.exe (Pure ONNX + RapidOCR)..." -ForegroundColor Cyan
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

Write-Host "2/2 Building AnyCPU C# wrapper PCS.Anpr.dll (offline Roslyn compiler)..." -ForegroundColor Cyan
$FxDir = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319"
$RoslynCsc = Get-ChildItem "C:\Program Files\dotnet\sdk\*\Roslyn\bincore\csc.dll" | Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
$DllPath = Join-Path $DistDir "PCS.Anpr.dll"
$XmlPath = Join-Path $DistDir "PCS.Anpr.xml"

if ($RoslynCsc) {
    dotnet exec $RoslynCsc `
        /target:library /platform:anycpu /optimize+ `
        /out:"$DllPath" `
        /doc:"$XmlPath" `
        /r:"$FxDir\mscorlib.dll" `
        /r:"$FxDir\System.dll" `
        /r:"$FxDir\System.Core.dll" `
        /r:"$FxDir\System.Runtime.Serialization.dll" `
        /r:"$FxDir\System.Xml.dll" `
        "$CSharpFile"
} else {
    & "$FxDir\csc.exe" `
        /nologo /target:library /platform:anycpu /optimize+ `
        /out:"$DllPath" `
        /doc:"$XmlPath" `
        /r:"$FxDir\mscorlib.dll" `
        /r:"$FxDir\System.dll" `
        /r:"$FxDir\System.Core.dll" `
        /r:"$FxDir\System.Runtime.Serialization.dll" `
        /r:"$FxDir\System.Xml.dll" `
        "$CSharpFile"
}

if ($LASTEXITCODE -ne 0 -or -not (Test-Path $DllPath)) {
    throw "C# DLL build failed with exit code $LASTEXITCODE"
}

Write-Host "Build completed successfully:" -ForegroundColor Green
Write-Host "  EXE: $ExePath" -ForegroundColor Green
Write-Host "  DLL: $DllPath" -ForegroundColor Green
