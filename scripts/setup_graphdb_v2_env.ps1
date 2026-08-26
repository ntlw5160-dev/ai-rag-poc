param(
    [Parameter(Mandatory = $true)]
    [string]$SourceEnv,
    [string]$TargetEnv = (Join-Path (Split-Path -Parent $PSScriptRoot) "backend\.env")
)

$ErrorActionPreference = "Stop"

function Set-EnvValue {
    param(
        [string[]]$Lines,
        [string]$Name,
        [string]$Value
    )

    $prefix = "$Name="
    $found = $false
    $result = @(
        foreach ($line in $Lines) {
            if ($line.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
                $found = $true
                "$prefix$Value"
            }
            else {
                $line
            }
        }
    )

    if (-not $found) {
        $result += "$prefix$Value"
    }
    return ,$result
}

$sourcePath = (Resolve-Path -LiteralPath $SourceEnv).Path
$targetDirectory = Split-Path -Parent $TargetEnv
if (-not (Test-Path -LiteralPath $targetDirectory)) {
    New-Item -ItemType Directory -Path $targetDirectory -Force | Out-Null
}

$lines = @(Get-Content -LiteralPath $sourcePath -Encoding UTF8)
$databaseLine = $lines | Where-Object { $_ -match '^DATABASE_URL=' } | Select-Object -First 1
if (-not $databaseLine) {
    throw "DATABASE_URL was not found in the source environment file."
}

$databaseUrl = $databaseLine.Substring("DATABASE_URL=".Length)
$urlParts = $databaseUrl -split '\?', 2
$databaseBase = [regex]::Replace($urlParts[0], '/[^/]+$', '/rfp_analysis_graph')
if ($databaseBase -eq $urlParts[0]) {
    throw "DATABASE_URL does not contain a database name that can be replaced."
}
$databaseUrl = if ($urlParts.Count -eq 2) { "$databaseBase?$($urlParts[1])" } else { $databaseBase }

$localBase = $env:LOCALAPPDATA
if (-not $localBase) {
    $localBase = Join-Path $HOME "AppData\Local"
}
$v2Base = Join-Path $localBase "RFP-Analysis-System-GraphDB"
$uploadPath = Join-Path $v2Base "uploads"
$chromaPath = Join-Path $v2Base "chroma"
New-Item -ItemType Directory -Path $uploadPath -Force | Out-Null
New-Item -ItemType Directory -Path $chromaPath -Force | Out-Null

$values = [ordered]@{
    APP_ENV                  = "graphdb_v2"
    DATABASE_URL             = $databaseUrl
    CORS_ORIGINS             = "http://10.11.11.13:8502,http://localhost:8502"
    CHROMA_HOST              = "10.11.11.13"
    CHROMA_PORT              = "8003"
    CHROMA_COLLECTION_NAME   = "rfp_graph_knowledge_chunks"
    EMBEDDING_PROVIDER       = "ollama"
    EMBEDDING_MODEL          = "bge-m3"
    EMBEDDING_TIMEOUT_SECONDS = "120"
    UPLOAD_DIR               = $uploadPath
    CHROMA_DATA_PATH         = $chromaPath
    FASTAPI_PORT             = "8002"
    STREAMLIT_PORT           = "8502"
    NEO4J_URI                = "bolt://10.11.11.14:7687"
    NEO4J_USERNAME           = "neo4j"
    NEO4J_DATABASE           = "neo4j"
    PROCUREMENT_EMBEDDING_MODEL = "qwen3-embedding:0.6b"
    PROCUREMENT_EMBEDDING_BATCH_SIZE = "16"
    PROCUREMENT_RERANKER_ENABLED = "true"
    PROCUREMENT_RERANKER_MODEL = "Qwen/Qwen3-Reranker-0.6B"
    PROCUREMENT_RERANKER_BASE_URL = "http://127.0.0.1:8004"
    PROCUREMENT_RERANKER_TIMEOUT_SECONDS = "300"
    PROCUREMENT_RERANKER_CANDIDATES = "12"
}

foreach ($item in $values.GetEnumerator()) {
    $lines = Set-EnvValue -Lines $lines -Name $item.Key -Value $item.Value
}

Set-Content -LiteralPath $TargetEnv -Value $lines -Encoding UTF8
Write-Host "GraphDB V2 environment created: $TargetEnv"
Write-Host "Isolation: PostgreSQL=rfp_analysis_graph, FastAPI=8002, Streamlit=8502, Chroma=8003"
Write-Host "Secrets were copied locally from the source file and were not printed."
