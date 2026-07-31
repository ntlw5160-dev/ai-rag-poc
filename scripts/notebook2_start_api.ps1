# Notebook 2 (10.11.11.12) - FastAPI / Ollama qwen3 서버 실행
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location "$Root\backend"

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "backend\.env 파일을 생성했습니다."
    Write-Host "DATABASE_URL, OLLAMA_BASE_URL, USE_MOCK_LLM=false 설정을 확인하세요."
} elseif (Select-String -Path ".env" -Pattern "USE_MOCK_LLM\s*=\s*true" -Quiet) {
    (Get-Content ".env") -replace "USE_MOCK_LLM\s*=\s*true", "USE_MOCK_LLM=false" | Set-Content ".env"
    Write-Host "USE_MOCK_LLM=true 를 false 로 변경했습니다. API 재시작이 필요합니다." -ForegroundColor Yellow
}

if (Select-String -Path ".env" -Pattern "(?m)^UPLOAD_DIR=\./storage/uploads" -Quiet) {
    Write-Host "Legacy upload path detected. Run scripts\notebook2_migrate_upload_storage.ps1 before starting the API." -ForegroundColor Yellow
}

if (-not (Test-Path ".venv")) {
    python -m venv .venv
}

& .\.venv\Scripts\Activate.ps1
# Start package installation through python.exe instead of pip.exe.
# Some Windows application-control policies block generated console wrapper
# executables such as pip.exe and uvicorn.exe.
& .\.venv\Scripts\python.exe -m pip install -q -r requirements.txt

Write-Host "Ollama 준비 명령:"
Write-Host "  ollama pull qwen3:8b"
Write-Host "  ollama serve"
Write-Host "FastAPI 시작: http://10.11.11.12:8000"
# Start through Python rather than uvicorn.exe. Some Windows application-control
# policies block the generated console wrapper executable.
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
