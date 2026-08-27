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

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "backend\.venv가 없습니다. 이 스크립트는 PostgreSQL이 연결된 노트북 3에서 실행하세요."
}

$collectorArguments = @(
    $collector,
    "--start-month", "2022-01",
    "--end-month", "2025-12",
    "--agency", "B553991=국립공원공단",
    "--agency", "B410004=대한석탄공사",
    "--agency", "1741054=국립과학수사연구원",
    "--business-type", "물품",
    "--business-type", "공사",
    "--business-type", "용역",
    "--workers", [string][Math]::Max(1, $Workers)
)
if ($DryRun) { $collectorArguments += "--dry-run" }

Write-Host "대상 기관 3곳의 2022~2025년 물품·공사·용역 수집을 시작합니다."
Write-Host "나라장터 API에는 IT 전용 조건이 없어 원문 수집 후 다중 근거 IT 분류를 적용합니다."
& $python @collectorArguments
if ($LASTEXITCODE -ne 0) {
    throw "수집 미완료 페이지가 있습니다. 같은 명령을 다시 실행하면 완료 페이지를 건너뛰고 이어서 수집합니다."
}
if ($DryRun) { exit 0 }

Write-Host "원문 정규화를 시작합니다."
& $python $processor --start-month 2022-01 --end-month 2025-12 --normalize-only
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "IT 사업 분류를 시작합니다."
& $python $classifier --batch-size 500
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "수집·정규화·IT 분류가 완료되었습니다."
