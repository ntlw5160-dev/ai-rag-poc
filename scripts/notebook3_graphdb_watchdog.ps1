param(
    [string]$RepoPath = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [int]$CheckIntervalSeconds = 15,
    [int]$StartupDelaySeconds = 20
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"

$RepoPath = (Resolve-Path -LiteralPath $RepoPath).Path
$BackendPath = Join-Path $RepoPath "backend"
$EnvFile = Join-Path $BackendPath ".env"
$LogDir = Join-Path $RepoPath ".git\runtime-logs"
$UiOut = Join-Path $LogDir "notebook3-graphdb-streamlit.out.log"
$UiErr = Join-Path $LogDir "notebook3-graphdb-streamlit.err.log"
$WatchdogLog = Join-Path $LogDir "notebook3-graphdb-watchdog.log"
$Port = 8502

$pythonCandidates = @(
    (Join-Path $RepoPath "backend\.venv\Scripts\python.exe"),
    (Join-Path $RepoPath "backend\venv\Scripts\python.exe"),
    (Join-Path $RepoPath "frontend\.venv\Scripts\python.exe")
)
$Python = $pythonCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $Python) {
    $pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($pythonCommand) { $Python = $pythonCommand.Source }
}

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

function Write-WatchdogLog([string]$Message) {
    Add-Content -LiteralPath $WatchdogLog -Value "[$(Get-Date -Format s)] $Message" -Encoding UTF8
}

function Test-TcpPort([string]$HostName, [int]$TargetPort) {
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $connection = $client.BeginConnect($HostName, $TargetPort, $null, $null)
        return $connection.AsyncWaitHandle.WaitOne(1000) -and $client.Connected
    }
    catch { return $false }
    finally { $client.Dispose() }
}

function Get-CurrentGitHead {
    $head = & git -C $RepoPath rev-parse HEAD 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $head) { return $null }
    return ($head | Select-Object -First 1).Trim()
}

function Get-GraphDbStreamlitProcesses {
    $escapedPython = [regex]::Escape($Python)
    @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ExecutablePath -and $_.CommandLine -and
        $_.ExecutablePath -match "^$escapedPython$" -and
        $_.CommandLine -match 'streamlit\s+run\s+frontend[\\/]app\.py' -and
        $_.CommandLine -match '--server\.port\s+8502(?:\s|$)'
    })
}

function Stop-GraphDbStreamlit {
    $processes = @(Get-GraphDbStreamlitProcesses)
    foreach ($process in $processes) {
        Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
        Write-WatchdogLog "Stopped GraphDB V2 Streamlit. pid=$($process.ProcessId)"
    }

    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline -and (Test-TcpPort "127.0.0.1" $Port)) {
        Start-Sleep -Milliseconds 500
    }
}

function Start-GraphDbStreamlit {
    if (-not $Python -or -not (Test-Path -LiteralPath $Python)) {
        Write-WatchdogLog "Python was not found. Checked: $($pythonCandidates -join ', ')"
        return
    }
    if (-not (Test-Path -LiteralPath $EnvFile)) {
        Write-WatchdogLog "GraphDB V2 environment file is missing: $EnvFile"
        return
    }
    if (Test-TcpPort "127.0.0.1" $Port) {
        Write-WatchdogLog "Port $Port is already in use; Streamlit start skipped."
        return
    }

    $env:API_URL = "http://10.11.11.12:8002"
    $env:API_BASE_URL = "http://10.11.11.12:8002"
    $env:BACKEND_API_URL = "http://10.11.11.12:8002"
    $env:BACKEND_BASE_URL = "http://10.11.11.12:8002"
    $env:STREAMLIT_SERVER_PORT = "$Port"

    $process = Start-Process -FilePath $Python `
        -ArgumentList "-m streamlit run frontend/app.py --server.address 0.0.0.0 --server.port $Port --browser.gatherUsageStats false" `
        -WorkingDirectory $RepoPath `
        -WindowStyle Hidden `
        -RedirectStandardOutput $UiOut `
        -RedirectStandardError $UiErr `
        -PassThru
    Write-WatchdogLog "Started GraphDB V2 Streamlit. pid=$($process.Id) port=$Port"
}

function Restart-GraphDbStreamlit([string]$Reason) {
    Write-WatchdogLog "Restart requested. reason=$Reason"
    Stop-GraphDbStreamlit
    Start-GraphDbStreamlit
}

Write-WatchdogLog "Watchdog started. repo=$RepoPath interval=${CheckIntervalSeconds}s"
Start-Sleep -Seconds ([Math]::Max(0, $StartupDelaySeconds))
$lastHead = Get-CurrentGitHead

while ($true) {
    try {
        $currentHead = Get-CurrentGitHead
        if ($currentHead -and $lastHead -and $currentHead -ne $lastHead) {
            Restart-GraphDbStreamlit "Git HEAD changed: $($lastHead.Substring(0, 7)) -> $($currentHead.Substring(0, 7))"
        }
        elseif (-not (Test-TcpPort "127.0.0.1" $Port)) {
            Start-GraphDbStreamlit
        }

        if ($currentHead) { $lastHead = $currentHead }
    }
    catch {
        Write-WatchdogLog "Error: $($_.Exception.Message)"
    }

    Start-Sleep -Seconds ([Math]::Max(5, $CheckIntervalSeconds))
}
