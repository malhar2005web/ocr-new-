$ErrorActionPreference = "Stop"

Write-Host "Checking Ollama installation for offline Vision LLM fallback (qwen3-vl:2b)..." -ForegroundColor Cyan

$ollamaCmd = Get-Command ollama -ErrorAction SilentlyContinue
if (-not $ollamaCmd) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Host "Installing Ollama via winget..." -ForegroundColor Yellow
        winget install --id Ollama.Ollama -e --accept-package-agreements --accept-source-agreements
        $env:PATH = "$env:LOCALAPPDATA\Programs\Ollama;$env:PATH"
    } else {
        Write-Host "Please install Ollama once from: https://ollama.com/download/windows" -ForegroundColor Red
        exit 1
    }
}

Write-Host "Pulling local Vision LLM model: qwen3-vl:2b (one-time download, ~1.9 GB)..." -ForegroundColor Cyan
ollama pull qwen3-vl:2b

if ($LASTEXITCODE -ne 0) {
    throw "Failed to pull qwen3-vl:2b via Ollama."
}

Write-Host "Done! Local Vision LLM fallback (qwen3-vl:2b) is ready for 100% offline use." -ForegroundColor Green
