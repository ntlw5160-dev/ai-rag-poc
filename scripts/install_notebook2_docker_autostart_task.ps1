#Requires -RunAsAdministrator

param(
    [string]$RepoPath = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [string]$DistroName = "Ubuntu",
    [string]$WindowsIp = "10.11.11.12",
    [int]$StreamlitPort = 18502,
    [string]$TaskName = "AI-Docker Notebook2 Startup"
)

$ErrorActionPreference = "Stop"
$runnerPath = Join-Path $PSScriptRoot "notebook2_docker_autostart.ps1"
$legacyTaskName = "Cursor-AI Notebook2 Server Startup"

if (-not (Test-Path -LiteralPath $runnerPath -PathType Leaf)) {
    throw "Runner script was not found: $runnerPath"
}
if (-not (Test-Path -LiteralPath (Join-Path $RepoPath "compose.yaml") -PathType Leaf)) {
    throw "compose.yaml was not found: $RepoPath"
}
if (-not (Test-Path -LiteralPath (Join-Path $RepoPath ".env") -PathType Leaf)) {
    throw ".env was not found: $RepoPath"
}

$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$currentUser = $identity.Name
$powershell = (Get-Command powershell.exe -ErrorAction Stop).Source
$arguments = @(
    "-NoProfile"
    "-ExecutionPolicy Bypass"
    "-WindowStyle Hidden"
    "-File `"$runnerPath`""
    "-RepoPath `"$RepoPath`""
    "-DistroName `"$DistroName`""
    "-WindowsIp `"$WindowsIp`""
    "-StreamlitPort $StreamlitPort"
) -join " "

$action = New-ScheduledTaskAction -Execute $powershell -Argument $arguments
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -RestartCount 5 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Days 3650) `
    -StartWhenAvailable

$legacyTask = Get-ScheduledTask -TaskName $legacyTaskName -ErrorAction SilentlyContinue
if ($legacyTask) {
    Stop-ScheduledTask -TaskName $legacyTaskName -ErrorAction SilentlyContinue
    Disable-ScheduledTask -TaskName $legacyTaskName -ErrorAction Stop | Out-Null
    Write-Host "Disabled legacy native-service task: $legacyTaskName" -ForegroundColor Yellow
}

Get-Process -Name "ollama" -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Description "Keeps WSL alive, starts the AI-Docker stack, and refreshes Notebook 2 LAN forwarding." `
    -Force | Out-Null

Start-ScheduledTask -TaskName $TaskName
Start-Sleep -Seconds 5

$task = Get-ScheduledTask -TaskName $TaskName
$taskInfo = Get-ScheduledTaskInfo -TaskName $TaskName
$documentsPath = [Environment]::GetFolderPath("MyDocuments")
$logPath = Join-Path $documentsPath "AI-Docker-Migration\runtime-logs\notebook2-docker-autostart.log"

Write-Host "Notebook 2 Docker automatic startup is installed." -ForegroundColor Green
Write-Host "Task: $TaskName"
Write-Host "User: $currentUser"
Write-Host "State: $($task.State)"
Write-Host "Last result: $($taskInfo.LastTaskResult)"
Write-Host "LAN URL: http://${WindowsIp}:${StreamlitPort}"
Write-Host "Log: $logPath"
