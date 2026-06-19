param(
    [string]$RepoPath = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [string]$Branch = "Cursor-AI",
    [string]$Remote = "origin",
    [int]$IntervalSeconds = 30,
    [string]$LogPath = "",
    [switch]$Once
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($LogPath)) {
    $LogPath = Join-Path $RepoPath ".git\auto-pull.log"
}

function Write-AutoPullLog {
    param([string]$Message)

    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$timestamp] $Message"
    $logDir = Split-Path -Parent $LogPath
    if ($logDir -and -not (Test-Path $logDir)) {
        New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    }
    Add-Content -Path $LogPath -Value $line -Encoding UTF8
}

function Invoke-Git {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Args)

    $previousErrorActionPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        $output = & git -C $RepoPath @Args 2>&1 | ForEach-Object { $_.ToString() }
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousErrorActionPreference
    }

    if ($exitCode -ne 0) {
        throw "git $($Args -join ' ') failed: $($output -join ' ')"
    }
    return $output
}

function Get-RepoMutexName {
    $bytes = [System.Text.Encoding]::UTF8.GetBytes((Resolve-Path $RepoPath).Path.ToLowerInvariant())
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $hash = $sha.ComputeHash($bytes)
        $hex = [System.BitConverter]::ToString($hash).Replace("-", "")
    }
    finally {
        $sha.Dispose()
    }
    return "Local\CursorAIAutoPull_$hex"
}

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "git command was not found. Install Git for Windows first."
}

if (-not (Test-Path (Join-Path $RepoPath ".git"))) {
    throw "RepoPath is not a git repository: $RepoPath"
}

if ($IntervalSeconds -lt 10) {
    throw "IntervalSeconds must be 10 or greater."
}

$created = $false
$mutex = [System.Threading.Mutex]::new($true, (Get-RepoMutexName), [ref]$created)
if (-not $created) {
    Write-AutoPullLog "Another auto-pull process is already running for $RepoPath."
    exit 0
}

try {
    Write-AutoPullLog "Started auto pull. repo=$RepoPath remote=$Remote branch=$Branch interval=${IntervalSeconds}s"

    while ($true) {
        try {
            $currentBranch = (Invoke-Git branch --show-current | Select-Object -First 1).Trim()
            if ($currentBranch -ne $Branch) {
                Write-AutoPullLog "Skipped: current branch is '$currentBranch', expected '$Branch'."
                if ($Once) {
                    break
                }
                Start-Sleep -Seconds $IntervalSeconds
                continue
            }

            Invoke-Git fetch $Remote $Branch | Out-Null

            $dirty = Invoke-Git status --porcelain
            if ($dirty.Count -gt 0) {
                Write-AutoPullLog "Skipped: working tree has local changes."
                if ($Once) {
                    break
                }
                Start-Sleep -Seconds $IntervalSeconds
                continue
            }

            $local = (Invoke-Git rev-parse HEAD | Select-Object -First 1).Trim()
            $upstream = (Invoke-Git rev-parse "$Remote/$Branch" | Select-Object -First 1).Trim()
            $base = (Invoke-Git merge-base HEAD "$Remote/$Branch" | Select-Object -First 1).Trim()

            if ($local -eq $upstream) {
                if ($Once) {
                    break
                }
                Start-Sleep -Seconds $IntervalSeconds
                continue
            }

            if ($local -eq $base) {
                Invoke-Git pull --ff-only $Remote $Branch | Out-Null
                $newHead = (Invoke-Git rev-parse --short HEAD | Select-Object -First 1).Trim()
                Write-AutoPullLog "Pulled latest changes. head=$newHead"
            }
            elseif ($upstream -eq $base) {
                Write-AutoPullLog "Skipped: local branch is ahead of $Remote/$Branch."
            }
            else {
                Write-AutoPullLog "Skipped: local and remote branches have diverged."
            }
        }
        catch {
            Write-AutoPullLog "Error: $($_.Exception.Message)"
        }

        if ($Once) {
            break
        }

        Start-Sleep -Seconds $IntervalSeconds
    }
}
finally {
    if ($created) {
        $mutex.ReleaseMutex()
    }
    $mutex.Dispose()
}
