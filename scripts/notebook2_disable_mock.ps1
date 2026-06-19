# Notebook 2 - USE_MOCK_LLM=false 로 변경
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$EnvPath = Join-Path $Root "backend\.env"

if (-not (Test-Path $EnvPath)) {
    Copy-Item (Join-Path $Root "backend\.env.example") $EnvPath
    Write-Host "backend\.env 파일을 생성했습니다." -ForegroundColor Green
}

$content = Get-Content $EnvPath -Raw
if ($content -match "USE_MOCK_LLM\s*=") {
    $newContent = $content -replace "(?m)^USE_MOCK_LLM\s*=.*$", "USE_MOCK_LLM=false"
    Set-Content -Path $EnvPath -Value $newContent -Encoding utf8
} else {
    Add-Content -Path $EnvPath -Value "`nUSE_MOCK_LLM=false" -Encoding utf8
}

Write-Host "완료: $EnvPath" -ForegroundColor Green
Write-Host "USE_MOCK_LLM=false 로 설정했습니다."
Write-Host "Notebook 2에서 uvicorn API를 재시작하세요." -ForegroundColor Yellow
Select-String -Path $EnvPath -Pattern "USE_MOCK_LLM"
