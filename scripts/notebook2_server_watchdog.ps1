param(
    [string]$RepoPath = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [int]$CheckIntervalSeconds = 15
)

$ErrorActionPreference = "Continue"
$BackendPath = Join-Path $RepoPath "backend"
$Python = Join-Path $BackendPath ".venv\Scripts\python.exe"
$LogDir = Join-Path $RepoPath ".git\runtime-logs"
$ApiOut = Join-Path $LogDir "notebook2-fastapi.out.log"
$ApiErr = Join-Path $LogDir "notebook2-fastapi.err.log"

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

function Test-TcpPort([string]$HostName, [int]$Port) {
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $connection = $client.BeginConnect($HostName, $Port, $null, $null)
        return $connection.AsyncWaitHandle.WaitOne(1000) -and $client.Connected
    }
    catch { return $false }
    finally { $client.Dispose() }
}

function Start-OllamaIfNeeded {
    if (Test-TcpPort "127.0.0.1" 11434) { return }
    $ollama = Get-Command ollama.exe -ErrorAction SilentlyContinue
    if (-not $ollama) { $ollama = Get-Command ollama -ErrorAction SilentlyContinue }
    if (-not $ollama) {
        $ollama = Get-ChildItem -Path "C:\Users\*\AppData\Local\Programs\Ollama\ollama.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    }
    if ($ollama) {
        Start-Process -FilePath $ollama.Source -ArgumentList "serve" -WindowStyle Hidden
        Add-Content -Path $ApiOut -Value "[$(Get-Date -Format s)] Started Ollama."
    }
    else {
        Add-Content -Path $ApiErr -Value "[$(Get-Date -Format s)] Ollama command was not found."
    }
}

function Start-FastApiIfNeeded {
    if (Test-TcpPort "127.0.0.1" 8000) { return }
    if (-not (Test-Path $Python)) {
        Add-Content -Path $ApiErr -Value "[$(Get-Date -Format s)] Python venv was not found: $Python"
        return
    }
    Start-Process -FilePath $Python `
        -ArgumentList "-m uvicorn app.main:app --host 0.0.0.0 --port 8000" `
        -WorkingDirectory $BackendPath `
        -WindowStyle Hidden `
        -RedirectStandardOutput $ApiOut `
        -RedirectStandardError $ApiErr
    Add-Content -Path $ApiOut -Value "[$(Get-Date -Format s)] Started FastAPI."
}

Start-Sleep -Seconds 15
while ($true) {
    Start-OllamaIfNeeded
    Start-FastApiIfNeeded
    Start-Sleep -Seconds ([Math]::Max(5, $CheckIntervalSeconds))
}