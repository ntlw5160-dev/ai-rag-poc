param(
    [string]$RepoPath = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [string]$Branch = "Cursor-AI",
    [string]$Remote = "origin",
    [int]$IntervalSeconds = 30,
    [string]$TaskName = "Cursor-AI Auto Pull"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $PSScriptRoot "auto_pull_cursor_ai.ps1"
if (-not (Test-Path $scriptPath)) {
    throw "auto_pull_cursor_ai.ps1 was not found: $scriptPath"
}

if (-not (Test-Path (Join-Path $RepoPath ".git"))) {
    throw "RepoPath is not a git repository: $RepoPath"
}

$powershell = (Get-Command powershell.exe).Source
$argument = @(
    "-NoProfile",
    "-ExecutionPolicy", "Bypass",
    "-WindowStyle", "Hidden",
    "-File", "`"$scriptPath`"",
    "-RepoPath", "`"$RepoPath`"",
    "-Branch", "`"$Branch`"",
    "-Remote", "`"$Remote`"",
    "-IntervalSeconds", $IntervalSeconds
) -join " "

$action = New-ScheduledTaskAction -Execute $powershell -Argument $argument
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Automatically pulls $Remote/$Branch for $RepoPath every $IntervalSeconds seconds." `
    -Force | Out-Null

Start-ScheduledTask -TaskName $TaskName

Write-Host "Installed and started scheduled task: $TaskName"
Write-Host "Repo: $RepoPath"
Write-Host "Branch: $Branch"
Write-Host "Interval: ${IntervalSeconds}s"
Write-Host "Log: $(Join-Path $RepoPath '.git\auto-pull.log')"
