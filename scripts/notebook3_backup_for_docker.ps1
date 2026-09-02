param(
    [Parameter(Mandatory = $true)]
    [string]$BackupRoot,
    [string]$BackendEnv,
    [string]$ChromaDataPath,
    [string]$UploadDataPath,
    [int]$ChromaPort = 8003,
    [switch]$SkipChromaPortCheck
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot

if ([string]::IsNullOrWhiteSpace($BackendEnv)) {
    $BackendEnv = Join-Path $projectRoot "backend\.env"
}
$resolvedEnv = (Resolve-Path -LiteralPath $BackendEnv -ErrorAction Stop).Path

function Get-DotEnvValue {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Name
    )

    $line = Get-Content -LiteralPath $Path | Where-Object {
        $_ -match "^\s*$([regex]::Escape($Name))\s*="
    } | Select-Object -First 1
    if (-not $line) { return $null }

    $value = ($line -split "=", 2)[1].Trim()
    if (($value.StartsWith('"') -and $value.EndsWith('"')) -or
        ($value.StartsWith("'") -and $value.EndsWith("'"))) {
        $value = $value.Substring(1, $value.Length - 2)
    }
    return $value
}

function Get-DirectorySummary {
    param([Parameter(Mandatory = $true)][string]$Path)

    if (-not (Test-Path -LiteralPath $Path -PathType Container)) {
        return [ordered]@{ exists = $false; files = 0; bytes = 0 }
    }
    $files = @(Get-ChildItem -LiteralPath $Path -Recurse -File -Force)
    $bytes = ($files | Measure-Object -Property Length -Sum).Sum
    if ($null -eq $bytes) { $bytes = 0 }
    return [ordered]@{ exists = $true; files = $files.Count; bytes = [int64]$bytes }
}

function Copy-DataDirectory {
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$Destination
    )

    if (-not (Test-Path -LiteralPath $Source -PathType Container)) {
        Write-Warning "Data directory was not found and was skipped: $Source"
        return
    }
    $resolvedSource = (Resolve-Path -LiteralPath $Source -ErrorAction Stop).Path
    $fullDestination = [System.IO.Path]::GetFullPath($Destination)
    $sourceBoundary = $resolvedSource.TrimEnd('\') + '\'
    if ($fullDestination.StartsWith($sourceBoundary, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Backup destination must not be inside its source directory: $resolvedSource"
    }
    New-Item -ItemType Directory -Path $Destination -ErrorAction Stop | Out-Null
    Get-ChildItem -LiteralPath $resolvedSource -Force |
        Copy-Item -Destination $Destination -Recurse -Force -ErrorAction Stop
}

$backupBase = [System.IO.Path]::GetFullPath($BackupRoot)
$backupDriveRoot = [System.IO.Path]::GetPathRoot($backupBase)
if ([string]::IsNullOrWhiteSpace($backupBase) -or $backupBase -eq $backupDriveRoot) {
    throw "BackupRoot must be a dedicated backup directory, not a drive root."
}
if (-not (Test-Path -LiteralPath $backupBase)) {
    New-Item -ItemType Directory -Path $backupBase -ErrorAction Stop | Out-Null
}
$resolvedBackupBase = (Resolve-Path -LiteralPath $backupBase -ErrorAction Stop).Path
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$destination = Join-Path $resolvedBackupBase "notebook3-$timestamp"
New-Item -ItemType Directory -Path $destination -ErrorAction Stop | Out-Null

$databaseUrl = Get-DotEnvValue -Path $resolvedEnv -Name "DATABASE_URL"
if ([string]::IsNullOrWhiteSpace($databaseUrl)) {
    throw "DATABASE_URL was not found in the supplied backend environment file."
}
$postgresUriText = $databaseUrl -replace '^postgresql\+psycopg2://', 'postgresql://'
$postgresUri = [System.Uri]$postgresUriText
$credentials = $postgresUri.UserInfo -split ':', 2
if ($credentials.Count -lt 2) {
    throw "DATABASE_URL must include a PostgreSQL username and password."
}
$pgUser = [System.Uri]::UnescapeDataString($credentials[0])
$pgPassword = [System.Uri]::UnescapeDataString($credentials[1])
$pgDatabase = [System.Uri]::UnescapeDataString($postgresUri.AbsolutePath.TrimStart('/'))
$pgPort = if ($postgresUri.IsDefaultPort) { 5432 } else { $postgresUri.Port }

$pgDumpCommand = Get-Command pg_dump -ErrorAction SilentlyContinue
$pgDump = if ($pgDumpCommand) { $pgDumpCommand.Source } else { $null }
if (-not $pgDump) {
    $candidates = @(Get-ChildItem -Path "C:\Program Files\PostgreSQL\*\bin\pg_dump.exe" -File -ErrorAction SilentlyContinue |
        Sort-Object -Property FullName -Descending)
    if ($candidates.Count -gt 0) { $pgDump = $candidates[0].FullName }
}
if (-not $pgDump) {
    throw "pg_dump.exe was not found. Install PostgreSQL client tools or add pg_dump to PATH."
}

if ([string]::IsNullOrWhiteSpace($ChromaDataPath)) {
    $ChromaDataPath = Get-DotEnvValue -Path $resolvedEnv -Name "CHROMA_DATA_PATH"
}
if ([string]::IsNullOrWhiteSpace($ChromaDataPath)) {
    $ChromaDataPath = Join-Path $env:LOCALAPPDATA "RFP-Analysis-System-GraphDB\chroma"
}
if ([string]::IsNullOrWhiteSpace($UploadDataPath)) {
    $UploadDataPath = Get-DotEnvValue -Path $resolvedEnv -Name "UPLOAD_DIR"
}
if ([string]::IsNullOrWhiteSpace($UploadDataPath)) {
    $UploadDataPath = Join-Path $env:LOCALAPPDATA "RFP-Analysis-System-GraphDB\uploads"
}

if (-not $SkipChromaPortCheck) {
    $chromaRunning = Test-NetConnection -ComputerName "127.0.0.1" -Port $ChromaPort -InformationLevel Quiet -WarningAction SilentlyContinue
    if ($chromaRunning) {
        throw "ChromaDB is still running on port $ChromaPort. Stop it before copying its data, then run this script again."
    }
}

$databaseDump = Join-Path $destination "$pgDatabase.dump"
$previousPgPassword = $env:PGPASSWORD
try {
    $env:PGPASSWORD = $pgPassword
    & $pgDump `
        "--host=$($postgresUri.Host)" `
        "--port=$pgPort" `
        "--username=$pgUser" `
        "--dbname=$pgDatabase" `
        "--format=custom" `
        "--no-owner" `
        "--no-privileges" `
        "--file=$databaseDump"
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL dump failed: $pgDatabase" }
}
finally {
    if ($null -eq $previousPgPassword) {
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    }
    else {
        $env:PGPASSWORD = $previousPgPassword
    }
}

$chromaDestination = Join-Path $destination "chroma"
$uploadsDestination = Join-Path $destination "uploads"
Copy-DataDirectory -Source $ChromaDataPath -Destination $chromaDestination
Copy-DataDirectory -Source $UploadDataPath -Destination $uploadsDestination

$manifest = [ordered]@{
    created_at = (Get-Date).ToString("o")
    source_computer = $env:COMPUTERNAME
    database = [ordered]@{
        host = $postgresUri.Host
        port = $pgPort
        name = $pgDatabase
        dump_file = [System.IO.Path]::GetFileName($databaseDump)
        dump_bytes = (Get-Item -LiteralPath $databaseDump).Length
    }
    chroma = [ordered]@{
        source = $ChromaDataPath
        backup = "chroma"
        summary = Get-DirectorySummary -Path $chromaDestination
    }
    uploads = [ordered]@{
        source = $UploadDataPath
        backup = "uploads"
        summary = Get-DirectorySummary -Path $uploadsDestination
    }
    secrets_copied = $false
}
$manifestPath = Join-Path $destination "manifest.json"
$manifest | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $manifestPath -Encoding UTF8

Write-Host "Notebook 3 Docker migration backup completed: $destination" -ForegroundColor Green
Write-Host "The backend .env file was not copied." -ForegroundColor Green
