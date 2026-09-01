param(
    [string]$StartMonth = "2022-01",
    [string]$EndMonth = "2024-12",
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

function ConvertFrom-CodePoints([int[]]$CodePoints) {
    return -join ($CodePoints | ForEach-Object { [char]$_ })
}

$hira = ConvertFrom-CodePoints @(0xAC74,0xAC15,0xBCF4,0xD5D8,0xC2EC,0xC0AC,0xD3C9,0xAC00,0xC6D0)
$goods = ConvertFrom-CodePoints @(0xBB3C,0xD488)
$construction = ConvertFrom-CodePoints @(0xACF5,0xC0AC)
$service = ConvertFrom-CodePoints @(0xC6A9,0xC5ED)

if ($StartMonth -notmatch '^\d{4}-(0[1-9]|1[0-2])$' -or $EndMonth -notmatch '^\d{4}-(0[1-9]|1[0-2])$') {
    throw "StartMonth and EndMonth must use YYYY-MM."
}
if ([string]::CompareOrdinal($StartMonth, $EndMonth) -gt 0) {
    throw "StartMonth must not be later than EndMonth."
}
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "backend\.venv was not found. Run this script on Notebook 2."
}

$collectorArguments = @(
    $collector,
    "--start-month", $StartMonth,
    "--end-month", $EndMonth,
    "--agency", "B551182=$hira",
    "--business-type", $goods,
    "--business-type", $construction,
    "--business-type", $service,
    "--workers", [string][Math]::Max(1, $Workers)
)
if ($DryRun) { $collectorArguments += "--dry-run" }

Write-Host "Collecting HIRA (B551182) procurement source data from $StartMonth through $EndMonth."
Write-Host "The public API has no IT-only filter; IT filtering follows normalization and classification."
& $python @collectorArguments
if ($LASTEXITCODE -ne 0) {
    throw "Collection has incomplete pages. Run the same command again to resume."
}
if ($DryRun) { exit 0 }

Write-Host "Normalizing records from $StartMonth through $EndMonth."
& $python $processor --start-month $StartMonth --end-month $EndMonth --normalize-only
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Classifying IT procurement records."
& $python $classifier --batch-size 500
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Collecting participants for HIRA IT notices."
& $python $enricher `
    --participants-only `
    --it-only `
    --agency-code B551182 `
    --workers ([Math]::Max(1, $Workers)) `
    --skip-neo4j
if ($LASTEXITCODE -ne 0) {
    throw "IT participant collection is incomplete. Run the same command again to resume."
}

Write-Host "HIRA collection, normalization, IT classification, and participant collection completed."
Write-Host "Neo4j is not rebuilt by this script."
