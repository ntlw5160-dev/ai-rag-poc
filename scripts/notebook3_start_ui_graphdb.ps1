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

$env:API_URL = "http://10.11.11.12:8002"
$env:API_BASE_URL = "http://10.11.11.12:8002"
$env:BACKEND_API_URL = "http://10.11.11.12:8002"
$env:BACKEND_BASE_URL = "http://10.11.11.12:8002"
$env:STREAMLIT_SERVER_PORT = "8502"

Push-Location $Root
try {
    Write-Host "Starting GraphDB V2 Streamlit: http://10.11.11.13:8502"
    & $Python -m streamlit run frontend/app.py --server.address 0.0.0.0 --server.port 8502 --browser.gatherUsageStats false
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    Pop-Location
}
