param(
    [string]$RepoPath = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [int]$CheckIntervalSeconds = 15
)

$ErrorActionPreference = "Continue"
$FrontendPath = Join-Path $RepoPath "frontend"
$Python = Join-Path $FrontendPath ".venv\Scripts\python.exe"
$LogDir = Join-Path $RepoPath ".git\runtime-logs"
$UiOut = Join-Path $LogDir "notebook3-streamlit.out.log"
$UiErr = Join-Path $LogDir "notebook3-streamlit.err.log"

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

function Start-PostgreSqlIfNeeded {
    if (Test-TcpPort "127.0.0.1" 5432) { return }
    $services = Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue
    foreach ($service in $services) {
        if ($service.Status -ne "Running") {
            Start-Service -Name $service.Name -ErrorAction SilentlyContinue
            Add-Content -Path $UiOut -Value "[$(Get-Date -Format s)] Started PostgreSQL service: $($service.Name)"
        }
    }
}

function Start-StreamlitIfNeeded {
    if (Test-TcpPort "127.0.0.1" 8501) { return }
    if (-not (Test-Path $Python)) {
        Add-Content -Path $UiErr -Value "[$(Get-Date -Format s)] Python venv was not found: $Python"
        return
    }
    Start-Process -FilePath $Python `
        -ArgumentList "-m streamlit run app.py --server.port 8501 --server.address 0.0.0.0" `
        -WorkingDirectory $FrontendPath `
        -WindowStyle Hidden `
        -RedirectStandardOutput $UiOut `
        -RedirectStandardError $UiErr
    Add-Content -Path $UiOut -Value "[$(Get-Date -Format s)] Started Streamlit."
}

Start-Sleep -Seconds 20
while ($true) {
    Start-PostgreSqlIfNeeded
    Start-StreamlitIfNeeded
    Start-Sleep -Seconds ([Math]::Max(5, $CheckIntervalSeconds))
}