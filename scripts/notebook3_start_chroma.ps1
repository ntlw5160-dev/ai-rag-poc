# Notebook 3 (10.11.11.13) - ChromaDB HTTP server start
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"

function Find-Python {
    $candidates = @()

    if ($env:PYTHON) {
        $candidates += $env:PYTHON
    }

    $candidates += (Join-Path $Backend ".venv\Scripts\python.exe")

    $pythonCmd = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($pythonCmd) {
        $candidates += $pythonCmd.Source
    }

    $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCmd) {
        $candidates += $pythonCmd.Source
    }

    $commonRoots = @(
        "$env:LOCALAPPDATA\Programs\Python",
        "$env:ProgramFiles\Python*",
        "${env:ProgramFiles(x86)}\Python*"
    )
    foreach ($root in $commonRoots) {
        $candidates += Get-ChildItem -Path $root -Recurse -Filter python.exe -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty FullName
    }

    foreach ($candidate in $candidates | Where-Object { $_ } | Select-Object -Unique) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }

    throw "Python executable was not found. Install Python or set `$env:PYTHON to python.exe path."
}

$Python = Find-Python
Write-Host "Python: $Python"

try {
    & $Python -c "import chromadb; print('chromadb', getattr(chromadb, '__version__', 'unknown'))"
}
catch {
    Write-Host "chromadb is not installed in this Python environment." -ForegroundColor Yellow
    Write-Host "Install command:" -ForegroundColor Yellow
    Write-Host "  `"$Python`" -m pip install chromadb>=0.5.23" -ForegroundColor Yellow
    throw
}

$DataDir = Join-Path $env:LOCALAPPDATA "RFP-Analysis-System\chroma"
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null

Write-Host "Starting ChromaDB HTTP server: http://10.11.11.13:8001"
Write-Host "Data path: $DataDir"

function Find-ChromaCli {
    param([string]$PythonPath)

    $pythonDir = Split-Path -Parent $PythonPath
    $pythonRoot = Split-Path -Parent $pythonDir
    $candidates = @(
        (Join-Path $pythonDir "chroma.exe"),
        (Join-Path $pythonRoot "Scripts\chroma.exe")
    )

    $pathCmd = Get-Command chroma.exe -ErrorAction SilentlyContinue
    if ($pathCmd) {
        $candidates += $pathCmd.Source
    }

    foreach ($candidate in $candidates | Where-Object { $_ } | Select-Object -Unique) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }

    return $null
}

$Chroma = Find-ChromaCli -PythonPath $Python
if ($Chroma) {
    Write-Host "Chroma CLI: $Chroma"
    & $Chroma run --host 0.0.0.0 --port 8001 --path $DataDir
}
else {
    Write-Host "Chroma CLI was not found on PATH/Scripts. Trying python module launcher..."
    & $Python -m chromadb.cli.cli run --host 0.0.0.0 --port 8001 --path $DataDir
}
