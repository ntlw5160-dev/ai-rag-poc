param(
    [string]$DataPath = (Join-Path $env:LOCALAPPDATA "RFP-Analysis-System-GraphDB\chroma")
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

try {
    $heartbeat = Invoke-RestMethod -Uri "http://127.0.0.1:8003/api/v2/heartbeat" -TimeoutSec 3
    if ($heartbeat) {
        Write-Host "GraphDB V2 ChromaDB is already running on port 8003."
        exit 0
    }
}
catch {
    # Expected when the V2 Chroma process has not started yet.
}

$chromaCommand = Get-Command chroma -ErrorAction SilentlyContinue
$Chroma = if ($chromaCommand) { $chromaCommand.Source } else { $null }
if (-not $Chroma) {
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCommand) {
        $candidate = Join-Path (Split-Path -Parent $pythonCommand.Source) "Scripts\chroma.exe"
        if (Test-Path -LiteralPath $candidate) { $Chroma = $candidate }
    }
}
if (-not $Chroma) { throw "Chroma CLI was not found. Install chromadb in Notebook 3's Python environment." }

New-Item -ItemType Directory -Path $DataPath -Force | Out-Null
Write-Host "Starting GraphDB V2 ChromaDB: http://10.11.11.13:8003"
Write-Host "Data path: $DataPath"

# Chroma CLI 경로 출력 코드 추가
Write-Host "Chroma CLI: $Chroma"

& $Chroma run --host 0.0.0.0 --port 8003 --path $DataPath
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }