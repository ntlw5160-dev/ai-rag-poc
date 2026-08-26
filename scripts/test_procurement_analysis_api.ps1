param(
    [string]$ApiUrl = "http://10.11.11.12:8002",
    [string]$Username = "admin",
    [Parameter(Mandatory = $true)]
    [string]$Password,
    [string]$Question = "국민건강보험공단의 최근 사업과 반복 수주업체를 근거와 함께 보여줘"
)

$ErrorActionPreference = "Stop"
$baseUrl = $ApiUrl.TrimEnd("/")

Write-Host "[1/7] API health"
Invoke-RestMethod -Uri "$baseUrl/health" -TimeoutSec 10 | Select-Object status, api_revision

Write-Host "[2/7] Login"
$loginBody = @{ username = $Username; password = $Password } | ConvertTo-Json
$login = Invoke-RestMethod -Uri "$baseUrl/auth/login" -Method Post -ContentType "application/json" -Body $loginBody -TimeoutSec 30
$headers = @{ Authorization = "Bearer $($login.access_token)" }

Write-Host "[3/7] Neo4j / GDS / Vector Index health"
Invoke-RestMethod -Uri "$baseUrl/procurement-analysis/health" -Headers $headers -TimeoutSec 30 | Format-List

Write-Host "[4/7] Hybrid Search / Reranker"
$searchBody = @{
    query = "AI 클라우드 데이터 통합유지보수"
    start_year = 2022
    end_year = 2025
    business_types = @("물품", "공사", "용역")
    top_k = 5
    use_reranker = $true
} | ConvertTo-Json
$search = Invoke-RestMethod -Uri "$baseUrl/procurement-analysis/search" -Method Post -Headers $headers -ContentType "application/json" -Body $searchBody -TimeoutSec 300
$search.hits | Select-Object bid_notice_no, title, agency_name, final_score
$search.metadata | Select-Object vector_candidates, lexical_candidates, reranker_used, reranker_model, warnings | Format-List

Write-Host "[5/7] Question analysis and persistence"
$analysisBody = @{
    question = $Question
    question_type = "auto"
    start_year = 2022
    end_year = 2025
    business_types = @("물품", "공사", "용역")
    top_k = 10
    generate_summary = $true
    use_gds = $true
} | ConvertTo-Json
$analysis = Invoke-RestMethod -Uri "$baseUrl/procurement-analysis/run" -Method Post -Headers $headers -ContentType "application/json" -Body $analysisBody -TimeoutSec 900
$analysis | Select-Object analysis_run_id, question_type, generated_at

Write-Host "[6/7] History and report"
$history = Invoke-RestMethod -Uri "$baseUrl/procurement-analysis/history?limit=5" -Headers $headers -TimeoutSec 30
$history.items | Select-Object analysis_run_id, question_type, status, created_at
$reportPath = Join-Path $PWD "procurement-analysis-$($analysis.analysis_run_id).html"
Invoke-WebRequest -Uri "$baseUrl/procurement-analysis/history/$($analysis.analysis_run_id)/report" -Headers $headers -OutFile $reportPath -TimeoutSec 60
Write-Host "Report: $reportPath"

Write-Host "[7/7] Admin monitoring"
Invoke-RestMethod -Uri "$baseUrl/procurement-analysis/admin/status" -Headers $headers -TimeoutSec 60 | ConvertTo-Json -Depth 8
