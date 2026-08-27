$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonPath = Join-Path $ProjectRoot "backend\.venv\Scripts\python.exe"
$ScriptPath = Join-Path $PSScriptRoot "process_procurement_graph.py"

if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
    throw "backend\.venv가 없습니다. PostgreSQL, Neo4j, Ollama에 연결 가능한 노트북 2에서 실행하세요."
}

& $PythonPath $ScriptPath @args
exit $LASTEXITCODE
