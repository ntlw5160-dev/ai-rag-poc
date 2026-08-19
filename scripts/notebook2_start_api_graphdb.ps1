$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

$pythonCandidates = @(
    (Join-Path $Root "backend\.venv\Scripts\python.exe"),
    (Join-Path $Root "backend\venv\Scripts\python.exe")
)
$Python = $pythonCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $Python) {
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCommand) { $Python = $pythonCommand.Source }
}
if (-not $Python) { throw "Python was not found." }

$envFile = Join-Path $Root "backend\.env"
if (-not (Test-Path -LiteralPath $envFile)) {
    throw "GraphDB V2 backend\.env is missing. Run setup_graphdb_v2_env.ps1 first."
}

$env:PYTHONPATH = Join-Path $Root "backend"
Push-Location (Join-Path $Root "backend")
try {
    Write-Host "Starting GraphDB V2 FastAPI: http://10.11.11.12:8002"
    & $Python -m uvicorn app.main:app --host 0.0.0.0 --port 8002
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    Pop-Location
}
