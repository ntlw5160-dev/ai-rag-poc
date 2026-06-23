# Notebook 3: back up rfp_analysis and apply the v2 workbench migration.
# Run from an elevated PowerShell only after pulling the Cursor-AI branch.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Migration = Join-Path $Root "database\migrations\001_rfp_analysis_v2.sql"
$BackupDir = Join-Path $Root "database\backups"
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$BackupFile = Join-Path $BackupDir "rfp_analysis_before_v2_$Timestamp.dump"

if (-not (Get-Command pg_dump -ErrorAction SilentlyContinue)) {
    throw "pg_dump를 찾을 수 없습니다. PostgreSQL bin 경로를 PATH에 추가한 뒤 다시 실행하세요."
}
if (-not (Get-Command psql -ErrorAction SilentlyContinue)) {
    throw "psql을 찾을 수 없습니다. PostgreSQL bin 경로를 PATH에 추가한 뒤 다시 실행하세요."
}
if (-not (Test-Path -LiteralPath $Migration)) {
    throw "마이그레이션 파일을 찾을 수 없습니다: $Migration"
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
Write-Host "[1/2] PostgreSQL 백업 생성: $BackupFile" -ForegroundColor Cyan
pg_dump -h localhost -U rfp_user -d rfp_analysis -Fc -f $BackupFile
if ($LASTEXITCODE -ne 0) {
    throw "DB 백업에 실패했습니다. 마이그레이션을 실행하지 않았습니다."
}

Write-Host "[2/2] v2 마이그레이션 적용" -ForegroundColor Cyan
psql -h localhost -U rfp_user -d rfp_analysis -v ON_ERROR_STOP=1 -f $Migration
if ($LASTEXITCODE -ne 0) {
    throw "마이그레이션 적용에 실패했습니다. 백업 파일은 보존되었습니다: $BackupFile"
}

Write-Host "완료: v2 테이블과 인덱스가 적용되었습니다." -ForegroundColor Green
Write-Host "백업 파일: $BackupFile" -ForegroundColor Green