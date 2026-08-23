param(
    [ValidateSet("Notebook2", "Notebook3", "Notebook3GraphDB")]
    [string]$Role,
    [string]$RepoPath = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [string]$TaskName = ""
)

$ErrorActionPreference = "Stop"

if (-not $TaskName) {
    $TaskName = "Cursor-AI $Role Server Startup"
}

$runnerName = switch ($Role) {
    "Notebook2" { "notebook2_server_watchdog.ps1" }
    "Notebook3" { "notebook3_server_watchdog.ps1" }
    "Notebook3GraphDB" { "notebook3_graphdb_watchdog.ps1" }
}
$runnerPath = Join-Path $PSScriptRoot $runnerName
if (-not (Test-Path -LiteralPath $runnerPath)) {
    throw "Runner script was not found: $runnerPath"
}
if (-not (Test-Path (Join-Path $RepoPath ".git"))) {
    throw "RepoPath is not a git repository: $RepoPath"
}

$powershell = (Get-Command powershell.exe).Source
$arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$runnerPath`" -RepoPath `"$RepoPath`""
$action = New-ScheduledTaskAction -Execute $powershell -Argument $arguments
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Days 365)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description "Starts and monitors Cursor-AI services after Windows startup." -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName

Write-Host "Installed and started: $TaskName"
Write-Host "Role: $Role"
Write-Host "Runner: $runnerPath"
Write-Host "Logs: $(Join-Path $RepoPath '.git\runtime-logs')"
