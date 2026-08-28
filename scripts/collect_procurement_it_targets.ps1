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

# Windows PowerShell 5.1 can parse a UTF-8 script without a BOM using the
# system code page. Build every Korean command-line value from Unicode code
# points so the script remains ASCII-only and works on every notebook.
function ConvertFrom-CodePoints([int[]]$CodePoints) {
    return -join ($CodePoints | ForEach-Object { [char]$_ })
}

$nationalParkAgency = ConvertFrom-CodePoints @(0xAD6D,0xB9BD,0xACF5,0xC6D0,0xACF5,0xB2E8)
$coalAgency = ConvertFrom-CodePoints @(0xB300,0xD55C,0xC11D,0xD0C4,0xACF5,0xC0AC)
$forensicAgency = ConvertFrom-CodePoints @(0xAD6D,0xB9BD,0xACFC,0xD559,0xC218,0xC0AC,0xC5F0,0xAD6C,0xC6D0)
$goodsType = ConvertFrom-CodePoints @(0xBB3C,0xD488)
$constructionType = ConvertFrom-CodePoints @(0xACF5,0xC0AC)
$serviceType = ConvertFrom-CodePoints @(0xC6A9,0xC5ED)

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "backend\.venv was not found. Run this script on a notebook that has the backend virtual environment and can connect to PostgreSQL."
}

$collectorArguments = @(
    $collector,
    "--start-month", "2022-01",
    "--end-month", "2025-12",
    "--agency", "B553991=$nationalParkAgency",
    "--agency", "B410004=$coalAgency",
    "--agency", "1741054=$forensicAgency",
    "--business-type", $goodsType,
    "--business-type", $constructionType,
    "--business-type", $serviceType,
    "--workers", [string][Math]::Max(1, $Workers)
)
if ($DryRun) { $collectorArguments += "--dry-run" }

Write-Host "Collecting 2022-2025 procurement data for three agencies."
Write-Host "IT-only filtering is applied after raw API collection."
& $python @collectorArguments
if ($LASTEXITCODE -ne 0) {
    throw "Collection has incomplete pages. Run the same command again to resume."
}
if ($DryRun) { exit 0 }

Write-Host "Normalizing collected records."
& $python $processor --start-month 2022-01 --end-month 2025-12 --normalize-only
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Classifying IT procurement records."
& $python $classifier --batch-size 500
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Collecting participants only for IT notices of the four target agencies."
& $python $enricher `
    --participants-only `
    --it-only `
    --agency-code B550928 `
    --agency-code B553991 `
    --agency-code B410004 `
    --agency-code 1741054 `
    --workers 1 `
    --skip-neo4j
if ($LASTEXITCODE -ne 0) {
    throw "IT participant collection is incomplete. Run the same participant command again to resume."
}

Write-Host "Collection, normalization, IT classification, and IT participant collection completed."
