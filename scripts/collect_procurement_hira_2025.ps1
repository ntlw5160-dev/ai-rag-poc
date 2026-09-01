param(
    [int]$Workers = 1,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot "backend\.venv\Scripts\python.exe"
$collector = Join-Path $PSScriptRoot "collect_procurement_history.py"
$processor = Join-Path $PSScriptRoot "process_procurement_graph.py"
$classifier = Join-Path $PSScriptRoot "classify_procurement_it.py"
$enricher = Join-Path $PSScriptRoot "enrich_procurement_graph.py"

# Keep the script ASCII-only so Windows PowerShell 5.1 does not corrupt Korean
# command-line values when the repository file is UTF-8 without a BOM.
function ConvertFrom-CodePoints([int[]]$CodePoints) {
    return -join ($CodePoints | ForEach-Object { [char]$_ })
}

$hira = ConvertFrom-CodePoints @(0xAC74,0xAC15,0xBCF4,0xD5D8,0xC2EC,0xC0AC,0xD3C9,0xAC00,0xC6D0)
$goods = ConvertFrom-CodePoints @(0xBB3C,0xD488)
$construction = ConvertFrom-CodePoints @(0xACF5,0xC0AC)
$service = ConvertFrom-CodePoints @(0xC6A9,0xC5ED)

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "backend\.venv was not found. Run this script on Notebook 2."
}

$collectorArguments = @(
    $collector,
    "--start-month", "2025-01",
    "--end-month", "2025-12",
    "--agency", "B551182=$hira",
    "--business-type", $goods,
    "--business-type", $construction,
    "--business-type", $service,
    "--workers", [string][Math]::Max(1, $Workers)
)
if ($DryRun) { $collectorArguments += "--dry-run" }

Write-Host "Collecting 2025 procurement source data for HIRA (B551182)."
Write-Host "The public API has no IT-only filter; IT filtering follows classification."
& $python @collectorArguments
if ($LASTEXITCODE -ne 0) {
    throw "Collection has incomplete pages. Run the same command again to resume."
}
if ($DryRun) { exit 0 }

Write-Host "Normalizing records collected for 2025."
& $python $processor --start-month 2025-01 --end-month 2025-12 --normalize-only
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Classifying IT procurement records."
& $python $classifier --batch-size 500
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Collecting participants only for HIRA IT notices."
& $python $enricher `
    --participants-only `
    --it-only `
    --agency-code B551182 `
    --workers ([Math]::Max(1, $Workers)) `
    --skip-neo4j
if ($LASTEXITCODE -ne 0) {
    throw "IT participant collection is incomplete. Run the same command again to resume."
}

Write-Host "HIRA 2025 collection, normalization, IT classification, and IT participant collection completed."
Write-Host "Neo4j is not rebuilt by this script."
