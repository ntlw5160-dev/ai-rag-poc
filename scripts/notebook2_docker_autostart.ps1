param(
    [string]$RepoPath = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [string]$DistroName = "Ubuntu",
    [string]$WindowsIp = "10.11.11.12",
    [int]$StreamlitPort = 18502,
    [int]$CheckIntervalSeconds = 30
)

$ErrorActionPreference = "Continue"
$WslExe = Join-Path $env:WINDIR "System32\wsl.exe"
$FirewallRuleName = "AI-Docker Streamlit 18502 Internal"
$LegacyTaskName = "Cursor-AI Notebook2 Server Startup"
$LastStackStart = [datetime]::MinValue
$LastNetworkRefresh = [datetime]::MinValue

$documentsPath = [Environment]::GetFolderPath("MyDocuments")
if ([string]::IsNullOrWhiteSpace($documentsPath)) {
    $documentsPath = Join-Path $env:USERPROFILE "Documents"
}
$LogDir = Join-Path $documentsPath "AI-Docker-Migration\runtime-logs"
$LogPath = Join-Path $LogDir "notebook2-docker-autostart.log"
New-Item -ItemType Directory -Path $LogDir -Force -ErrorAction Stop | Out-Null

function Write-RunnerLog {
    param([string]$Message, [string]$Level = "INFO")

    $line = "[{0}] [{1}] {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Level, $Message
    Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8
}

function Stop-NativeWindowsOllama {
    $processes = @(Get-Process -Name "ollama" -ErrorAction SilentlyContinue)
    if ($processes.Count -eq 0) {
        return
    }

    $processes | Stop-Process -Force -ErrorAction SilentlyContinue
    Write-RunnerLog "Stopped $($processes.Count) native Windows Ollama process(es); Docker Ollama remains active."
}

function Disable-LegacyNativeStartupTask {
    $legacyTask = Get-ScheduledTask -TaskName $LegacyTaskName -ErrorAction SilentlyContinue
    if (-not $legacyTask -or $legacyTask.State -eq "Disabled") {
        return
    }

    Stop-ScheduledTask -TaskName $LegacyTaskName -ErrorAction SilentlyContinue
    Disable-ScheduledTask -TaskName $LegacyTaskName -ErrorAction Stop | Out-Null
    Write-RunnerLog "Disabled legacy native-service task: $LegacyTaskName"
}

function Ensure-WslKeepAlive {
    $keepAlive = @(
        Get-CimInstance Win32_Process -Filter "Name = 'wsl.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -match "sleep\s+infinity" }
    )
    if ($keepAlive.Count -gt 0) {
        return
    }

    Start-Process -FilePath $WslExe `
        -ArgumentList @("-d", $DistroName, "--", "sleep", "infinity") `
        -WindowStyle Hidden
    Write-RunnerLog "Started WSL keepalive for $DistroName."
    Start-Sleep -Seconds 3
}

function Test-DockerEngine {
    & $WslExe -d $DistroName -- docker info *> $null
    return ($LASTEXITCODE -eq 0)
}

function Ensure-DockerEngine {
    if (Test-DockerEngine) {
        return $true
    }

    Write-RunnerLog "Docker Engine is not ready; requesting systemd start."
    & $WslExe -d $DistroName -u root -- systemctl start docker *> $null

    for ($attempt = 1; $attempt -le 30; $attempt++) {
        Start-Sleep -Seconds 2
        if (Test-DockerEngine) {
            Write-RunnerLog "Docker Engine is ready."
            return $true
        }
    }

    Write-RunnerLog "Docker Engine did not become ready within 60 seconds." "ERROR"
    return $false
}

function Get-WslIpv4Address {
    $rawAddress = (& $WslExe -d $DistroName -- hostname -I 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to read the WSL IP address."
    }

    $match = [regex]::Match($rawAddress, "(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
    if (-not $match.Success) {
        throw "No IPv4 address was found in WSL output: $rawAddress"
    }

    return $match.Value
}

function Get-WslRepoPath {
    $converted = (& $WslExe -d $DistroName -- wslpath -a $RepoPath 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($converted)) {
        throw "Unable to convert the repository path for WSL: $RepoPath"
    }

    return $converted
}

function Start-DockerStack {
    $wslRepoPath = Get-WslRepoPath
    & $WslExe -d $DistroName --cd $wslRepoPath -- docker compose --env-file .env up -d
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose up failed with exit code $LASTEXITCODE."
    }

    $script:LastStackStart = Get-Date
    Write-RunnerLog "Docker Compose stack is up."
}

function Set-StreamlitPortProxy {
    param([string]$WslIp)

    $windowsAddress = Get-NetIPAddress -AddressFamily IPv4 -IPAddress $WindowsIp -ErrorAction SilentlyContinue
    if (-not $windowsAddress) {
        throw "Windows IP $WindowsIp is not currently assigned to this computer."
    }

    Set-Service -Name iphlpsvc -StartupType Automatic -ErrorAction Stop
    Start-Service -Name iphlpsvc -ErrorAction Stop

    $proxyText = (& netsh.exe interface portproxy show v4tov4 | Out-String)
    $listenPattern = "(?m)^\s*{0}\s+{1}\s+" -f [regex]::Escape($WindowsIp), $StreamlitPort
    $operation = if ($proxyText -match $listenPattern) { "set" } else { "add" }

    & netsh.exe interface portproxy $operation v4tov4 `
        "listenaddress=$WindowsIp" `
        "listenport=$StreamlitPort" `
        "connectaddress=$WslIp" `
        "connectport=$StreamlitPort" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Windows portproxy update failed with exit code $LASTEXITCODE."
    }

    Start-Sleep -Seconds 2
    $listener = @(
        Get-NetTCPConnection -LocalPort $StreamlitPort -State Listen -ErrorAction SilentlyContinue |
            Where-Object { $_.LocalAddress -eq $WindowsIp }
    )

    if ($listener.Count -eq 0) {
        Write-RunnerLog "Portproxy configuration exists but no Windows listener is active; rebuilding it."

        & netsh.exe interface portproxy delete v4tov4 `
            "listenaddress=$WindowsIp" `
            "listenport=$StreamlitPort" | Out-Null

        & netsh.exe interface portproxy add v4tov4 `
            "listenaddress=$WindowsIp" `
            "listenport=$StreamlitPort" `
            "connectaddress=$WslIp" `
            "connectport=$StreamlitPort" | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Windows portproxy rebuild failed with exit code $LASTEXITCODE."
        }

        Restart-Service -Name iphlpsvc -Force -ErrorAction Stop
        Start-Sleep -Seconds 3

        $listener = @(
            Get-NetTCPConnection -LocalPort $StreamlitPort -State Listen -ErrorAction SilentlyContinue |
                Where-Object { $_.LocalAddress -eq $WindowsIp }
        )
        if ($listener.Count -eq 0) {
            throw "Portproxy was rebuilt, but ${WindowsIp}:${StreamlitPort} is still not listening."
        }
    }

    Write-RunnerLog "Port forwarding listener is active: ${WindowsIp}:${StreamlitPort} -> ${WslIp}:${StreamlitPort}"
}

function Ensure-StreamlitFirewallRule {
    $rule = Get-NetFirewallRule -DisplayName $FirewallRuleName -ErrorAction SilentlyContinue
    if (-not $rule) {
        New-NetFirewallRule `
            -DisplayName $FirewallRuleName `
            -Direction Inbound `
            -Action Allow `
            -Protocol TCP `
            -LocalPort $StreamlitPort `
            -Profile Any `
            -RemoteAddress LocalSubnet | Out-Null
        Write-RunnerLog "Created internal Streamlit firewall rule."
        return
    }

    Set-NetFirewallRule `
        -DisplayName $FirewallRuleName `
        -Enabled True `
        -Direction Inbound `
        -Action Allow `
        -Profile Any | Out-Null

    $rule |
        Get-NetFirewallAddressFilter |
        Set-NetFirewallAddressFilter -RemoteAddress LocalSubnet | Out-Null
}

if (-not (Test-Path -LiteralPath (Join-Path $RepoPath "compose.yaml") -PathType Leaf)) {
    throw "compose.yaml was not found: $RepoPath"
}
if (-not (Test-Path -LiteralPath (Join-Path $RepoPath ".env") -PathType Leaf)) {
    throw ".env was not found: $RepoPath"
}
if (-not (Test-Path -LiteralPath $WslExe -PathType Leaf)) {
    throw "wsl.exe was not found: $WslExe"
}

Write-RunnerLog "AI-Docker Notebook 2 autostart runner started. Repo=$RepoPath"

while ($true) {
    try {
        Stop-NativeWindowsOllama
        Disable-LegacyNativeStartupTask
        Ensure-WslKeepAlive

        if (Ensure-DockerEngine) {
            if (((Get-Date) - $LastStackStart).TotalMinutes -ge 5) {
                Start-DockerStack
            }

            if (((Get-Date) - $LastNetworkRefresh).TotalMinutes -ge 5) {
                try {
                    $wslIp = Get-WslIpv4Address
                    Set-StreamlitPortProxy -WslIp $wslIp
                    Ensure-StreamlitFirewallRule
                    $script:LastNetworkRefresh = Get-Date
                }
                catch {
                    Write-RunnerLog "LAN forwarding refresh failed: $($_.Exception.Message)" "ERROR"
                }
            }
        }
    }
    catch {
        Write-RunnerLog $_.Exception.Message "ERROR"
    }

    Start-Sleep -Seconds ([Math]::Max(15, $CheckIntervalSeconds))
}
