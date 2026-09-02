param(
    [ValidateSet("config", "pull", "build", "infra-up", "ai-up", "app-up", "up", "status", "logs", "stop", "down")]
    [string]$Action = "config"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$WslScriptWindows = Join-Path $PSScriptRoot "docker_stack_wsl.sh"

if (-not (Test-Path -LiteralPath (Join-Path $Root ".env.docker"))) {
    throw "$(Join-Path $Root '.env.docker') 파일이 없습니다. .env.docker.example을 복사하고 실제 값을 입력하세요."
}

$WslScript = (& wsl.exe -d Ubuntu -- wslpath -a $WslScriptWindows).Trim()
if ($LASTEXITCODE -ne 0 -or -not $WslScript) {
    throw "WSL 경로 변환에 실패했습니다: $WslScriptWindows"
}

& wsl.exe -d Ubuntu -- bash $WslScript $Action
if ($LASTEXITCODE -ne 0) {
    throw "Docker 작업 실패: $Action"
}
