param(
    [Parameter(Mandatory = $true)]
    [string]$Neo4jHome,
    [Parameter(Mandatory = $true)]
    [string]$BackupRoot,
    [string]$Database = "neo4j",
    [switch]$IncludeSystem,
    [switch]$SkipServiceControl
)

$ErrorActionPreference = "Stop"
$resolvedHome = (Resolve-Path -LiteralPath $Neo4jHome -ErrorAction Stop).Path
$admin = Join-Path $resolvedHome "bin\neo4j-admin.bat"
$server = Join-Path $resolvedHome "bin\neo4j.bat"
if (-not (Test-Path -LiteralPath $admin -PathType Leaf)) {
    throw "neo4j-admin.bat was not found under the supplied Neo4jHome."
}
if (-not $SkipServiceControl -and -not (Test-Path -LiteralPath $server -PathType Leaf)) {
    throw "neo4j.bat was not found under the supplied Neo4jHome."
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
$destination = Join-Path $resolvedBackupBase "graphdb-$timestamp"
New-Item -ItemType Directory -Path $destination -ErrorAction Stop | Out-Null

$serverStopped = $false
try {
    if (-not $SkipServiceControl) {
        & $server stop
        if ($LASTEXITCODE -ne 0) { throw "Neo4j could not be stopped safely." }
        $serverStopped = $true
    }

    & $admin database dump $Database "--to-path=$destination" "--overwrite-destination=true"
    if ($LASTEXITCODE -ne 0) { throw "Database dump failed: $Database" }

    if ($IncludeSystem) {
        & $admin database dump system "--to-path=$destination" "--overwrite-destination=true"
        if ($LASTEXITCODE -ne 0) { throw "Database dump failed: system" }
    }
}
finally {
    if ($serverStopped) {
        & $server start
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "The dump completed, but Neo4j did not restart. Start it manually."
        }
    }
}

Write-Host "GraphDB backup completed: $destination"
