param(
    [int]$BatchSize = 500,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot "backend\.venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "Python virtual environment was not found: $python"
}

$arguments = @((Join-Path $PSScriptRoot "classify_procurement_it.py"), "--batch-size", $BatchSize)
if ($Force) { $arguments += "--force" }
& $python @arguments
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
