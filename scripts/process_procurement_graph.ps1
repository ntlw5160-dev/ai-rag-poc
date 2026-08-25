$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonPath = Join-Path $ProjectRoot "backend\.venv\Scripts\python.exe"
$ScriptPath = Join-Path $PSScriptRoot "process_procurement_graph.py"

if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
    throw "backend\.venv가 없습니다. 먼저 노트북 1에서 backend 가상환경을 생성하고 requirements.txt를 설치하세요."
}

& $PythonPath $ScriptPath @args
exit $LASTEXITCODE
