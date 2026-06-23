# Notebook 2: move repository-local upload files outside Git and update document paths.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$EnvFile = Join-Path $Backend ".env"
$LegacyUploadDir = Join-Path $Backend "storage\uploads"
$LocalUploadDir = Join-Path $env:LOCALAPPDATA "RFP-Analysis-System\uploads"
$Python = Join-Path $Backend ".venv\Scripts\python.exe"

if (-not (Test-Path $Python)) {
    throw "Backend virtual environment was not found: $Python"
}
if (-not (Test-Path $EnvFile)) {
    throw "backend\.env was not found. Run notebook2_start_api.ps1 once first."
}

$uploadSetting = "UPLOAD_DIR=$LocalUploadDir"
$envContent = Get-Content -LiteralPath $EnvFile -Raw
if ($envContent -match "(?m)^UPLOAD_DIR=") {
    $envContent = [regex]::Replace($envContent, "(?m)^UPLOAD_DIR=.*$", $uploadSetting)
} else {
    $envContent = $envContent.TrimEnd() + [Environment]::NewLine + $uploadSetting + [Environment]::NewLine
}
Set-Content -LiteralPath $EnvFile -Value $envContent -Encoding UTF8

if (-not (Test-Path $LegacyUploadDir)) {
    New-Item -ItemType Directory -Force -Path $LocalUploadDir | Out-Null
    Write-Host "New uploads will be stored outside Git: $LocalUploadDir" -ForegroundColor Green
    exit 0
}

$env:PYTHONPATH = $Backend
& $Python (Join-Path $Backend "scripts\migrate_upload_storage.py") --source-dir $LegacyUploadDir
if ($LASTEXITCODE -ne 0) {
    throw "Upload storage migration failed. Existing files were not deleted."
}