param(
    [string]$StartDate = "2022-01-01",
    [string]$EndDate = "2025-12-31",
    [int]$BatchSize = 100,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot "backend\.venv\Scripts\python.exe"
$collector = Join-Path $PSScriptRoot "collect_tracked_supplier_history.py"
$processor = Join-Path $PSScriptRoot "process_procurement_graph.py"

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "backend\.venv was not found. Run this script on Notebook 2."
}

$collectArguments = @(
    $collector,
    "--start-date", $StartDate,
    "--end-date", $EndDate
)
if ($Force) { $collectArguments += "--force" }

Write-Host "Step 1/2: collect configured suppliers' IT award, bid, and contract histories."
& $python @collectArguments
if ($LASTEXITCODE -ne 0) {
    throw "Tracked supplier collection is incomplete. Run the same command again to resume."
}

Write-Host "Step 2/2: rebuild the IT-only Neo4j graph and supplier relationships."
& $python $processor --rebuild-it-only --batch-size ([Math]::Max(1, $BatchSize))
exit $LASTEXITCODE
