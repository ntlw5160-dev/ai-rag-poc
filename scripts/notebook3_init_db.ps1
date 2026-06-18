# Notebook 3 (10.11.11.13) - PostgreSQL 초기 설정 (관리자 postgres 계정)
# 사용: psql -U postgres -f setup_native.sql
# 스키마 적용: psql -h localhost -U rfp_user -d rfp_analysis -f rfp_analysis_schema.sql

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

Write-Host "=== Notebook 3 DB 초기화 ===" -ForegroundColor Cyan
Write-Host "1) setup_native.sql (DB/계정 생성) - postgres 슈퍼유저로 실행"
psql -U postgres -f "$Root\database\setup_native.sql"

Write-Host "2) rfp_analysis_schema.sql (테이블/시드)"
psql -h localhost -U rfp_user -d rfp_analysis -f "$Root\database\rfp_analysis_schema.sql"

Write-Host "완료" -ForegroundColor Green
