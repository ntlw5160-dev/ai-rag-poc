# Notebook 3 (10.11.11.13) - Streamlit UI 실행
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location "$Root\frontend"

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "frontend\.env 파일을 생성했습니다."
    Write-Host "API_BASE_URL=http://10.11.11.12:8000 설정을 확인하세요."
}

if (-not (Test-Path ".venv")) {
    python -m venv .venv
}

& .\.venv\Scripts\Activate.ps1
pip install -q -r requirements.txt

Write-Host "Streamlit 시작: http://10.11.11.13:8501"
streamlit run app.py --server.port 8501 --server.address 0.0.0.0
