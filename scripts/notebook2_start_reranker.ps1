$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root "backend\.venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $Python)) {
    throw "backend\.venv Python was not found: $Python"
}

Push-Location (Join-Path $Root "backend")
try {
    Write-Host "Starting Qwen3 Reranker: http://127.0.0.1:8004"
    Write-Host "The first /rerank request can take longer while the model is loaded."
    & $Python -m uvicorn app.reranker_main:app --host 127.0.0.1 --port 8004 --workers 1
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    Pop-Location
}
