param(
    [int]$Workers = 1,
    [int]$BatchSize = 100,
    [switch]$SkipNeo4j
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot "backend\.venv\Scripts\python.exe"
$collector = Join-Path $PSScriptRoot "collect_procurement_history.py"
$processor = Join-Path $PSScriptRoot "process_procurement_graph.py"
$classifier = Join-Path $PSScriptRoot "classify_procurement_it.py"
$enricher = Join-Path $PSScriptRoot "enrich_procurement_graph.py"
$auditor = Join-Path $PSScriptRoot "audit_procurement_links.py"

function ConvertFrom-CodePoints([int[]]$CodePoints) {
    return -join ($CodePoints | ForEach-Object { [char]$_ })
}

$nhis = ConvertFrom-CodePoints @(0xAD6D,0xBBFC,0xAC74,0xAC15,0xBCF4,0xD5D8,0xACF5,0xB2E8)
$nationalPark = ConvertFrom-CodePoints @(0xAD6D,0xB9BD,0xACF5,0xC6D0,0xACF5,0xB2E8)
$coal = ConvertFrom-CodePoints @(0xB300,0xD55C,0xC11D,0xD0C4,0xACF5,0xC0AC)
$forensic = ConvertFrom-CodePoints @(0xD589,0xC815,0xC548,0xC804,0xBD80,0x20,0xAD6D,0xB9BD,0xACFC,0xD559,0xC218,0xC0AC,0xC5F0,0xAD6C,0xC6D0)
$goods = ConvertFrom-CodePoints @(0xBB3C,0xD488)
$construction = ConvertFrom-CodePoints @(0xACF5,0xC0AC)
$service = ConvertFrom-CodePoints @(0xC6A9,0xC5ED)

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "backend\.venv was not found. Run this script on Notebook 2."
}

$agencies = @(
    "B550928=$nhis",
    "B553991=$nationalPark",
    "B410004=$coal",
    "1741054=$forensic"
)

Write-Host "Step 1/5: retry failed and completed-empty contract API jobs for all four agencies."
$collectArgs = @(
    $collector,
    "--start-month", "2022-01",
    "--end-month", "2025-12",
    "--api", "contract",
    "--business-type", $goods,
    "--business-type", $construction,
    "--business-type", $service,
    "--workers", [string][Math]::Max(1, $Workers),
    "--retry-empty"
)
foreach ($agency in $agencies) {
    $collectArgs += @("--agency", $agency)
}
& $python @collectArgs
if ($LASTEXITCODE -ne 0) {
    throw "Contract API collection is incomplete. Retry this script after the API quota is available."
}

Write-Host "Step 2/5: normalize and classify contract records."
& $python $processor --start-month 2022-01 --end-month 2025-12 --normalize-only
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python $classifier --batch-size 500
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Step 3/5: retry only IT notices without participant links."
& $python $enricher `
    --missing-participants-only `
    --it-only `
    --agency-code B550928 `
    --agency-code B553991 `
    --agency-code B410004 `
    --agency-code 1741054 `
    --workers ([Math]::Max(1, $Workers)) `
    --skip-neo4j
if ($LASTEXITCODE -ne 0) {
    throw "Participant repair is incomplete. Retry this script after the API quota is available."
}

if (-not $SkipNeo4j) {
    Write-Host "Step 4/5: rebuild the four-agency IT-only Neo4j graph."
    & $python $processor --rebuild-it-only --batch-size ([Math]::Max(1, $BatchSize))
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    Write-Host "Step 4/5: Neo4j rebuild skipped."
}

Write-Host "Step 5/5: audit PostgreSQL and Neo4j linkage."
& $python $auditor
exit $LASTEXITCODE
