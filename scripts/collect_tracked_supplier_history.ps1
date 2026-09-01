param(
    [string]$StartDate = "2022-01-01",
    [string]$EndDate = "2025-12-31",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot "backend\.venv\Scripts\python.exe"
$script = Join-Path $PSScriptRoot "collect_tracked_supplier_history.py"

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "backend\.venv was not found. Run this script on Notebook 2."
}

$arguments = @(
    $script,
    "--start-date", $StartDate,
    "--end-date", $EndDate
)
if ($Force) { $arguments += "--force" }

& $python @arguments
exit $LASTEXITCODE
