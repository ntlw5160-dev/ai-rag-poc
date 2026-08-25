$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonPath = Join-Path $ProjectRoot "backend\.venv\Scripts\python.exe"
$ScriptPath = Join-Path $PSScriptRoot "enrich_procurement_graph.py"

if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
    throw "backend\.venv가 없습니다. 노트북 2에서 backend 가상환경과 requirements.txt를 먼저 설치하세요."
}

& $PythonPath $ScriptPath @args
exit $LASTEXITCODE
