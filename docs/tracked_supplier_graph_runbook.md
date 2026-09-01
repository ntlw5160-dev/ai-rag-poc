# 추적 업체 수집·GraphDB 재구성 실행 절차

## 적용되는 환경설정

노트북 2의 `backend/.env`에 이미 있는 다음 값을 그대로 사용한다.

- `PROCUREMENT_OUR_COMPANY_BIZNO`
- `PROCUREMENT_TRACKED_SUPPLIER_NAMES`
- `PROCUREMENT_START_MONTH`, `PROCUREMENT_END_MONTH`
- `PROCUREMENT_BUSINESS_TYPES`
- `DATA_GO_KR_SERVICE_KEY`, `NARA_RESULT_API_KEY` 또는 `NARA_API_KEY`

첫 번째 추적 업체명을 우리 회사명으로 보고 `PROCUREMENT_OUR_COMPANY_BIZNO`와 연결한다.

## 노트북 2 실행

저장소를 pull한 뒤 다음 명령 하나를 실행한다.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\rebuild_tracked_supplier_graph.ps1 -StartDate 2022-01-01 -EndDate 2025-12-31 -BatchSize 100
```

이 명령은 순서대로 다음 작업을 수행한다.

1. 추적 업체 6개를 사업자번호·업체명 기준으로 PostgreSQL에 등록한다.
2. 업체별 IT 수주·투찰 결과와 개찰 참여업체를 수집한다.
3. 공고번호로 계약 API를 다시 조회해 연결 계약을 저장한다.
4. 대상 기관의 IT 공고·계약과 추적 업체의 외부 IT 이력을 Neo4j에 재적재한다.
5. `COMPETED_WITH`, `COOPERATED_WITH` 관계를 다시 계산한다.

중간 실패 후 같은 명령을 다시 실행하면 완료된 업체는 건너뛴다. 전체를 다시 조회하려면 `-Force`를 추가한다.

## 적재 확인

PostgreSQL에서 추적 설정과 수집 상태를 확인한다.

```sql
SELECT name, business_no, is_our_company, last_collected_at
FROM procurement_graph.tracked_suppliers
WHERE enabled = TRUE
ORDER BY is_our_company DESC, name;

SELECT t.name, j.status, j.result_count, j.contract_count, j.participant_count, j.last_error
FROM procurement_graph.tracked_supplier_collection_jobs j
JOIN procurement_graph.tracked_suppliers t ON t.tracked_key = j.tracked_key
ORDER BY j.updated_at DESC;
```

Neo4j에서 추적 업체와 관계를 확인한다.

```cypher
MATCH (s:Supplier)
WHERE s.is_tracked = true
RETURN s.name, s.business_no, s.is_our_company,
       count { (s)-[:PARTICIPATED_IN]->() } AS 투찰공고수,
       count { (s)<-[:AWARDED_TO]-() } AS 계약수
ORDER BY s.is_our_company DESC, s.name;

MATCH (ours:Supplier {is_our_company: true})-[r:COMPETED_WITH|COOPERATED_WITH]-(other:Supplier)
RETURN ours.name, type(r) AS 관계, other.name, properties(r)
ORDER BY 관계, other.name;
```

## 노트북 4 GraphDB 오프라인 백업

Neo4j Community Edition은 안전한 전체 덤프를 위해 데이터베이스를 중지한 상태에서 실행한다.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\notebook4_backup_graphdb.ps1 `
  -Neo4jHome "C:\neo4j" `
  -BackupRoot "D:\GraphDB-Backup" `
  -IncludeSystem
```

실제 Neo4j 설치 경로와 백업 전용 경로로 바꿔 실행한다. 결과는 `graphdb-yyyyMMdd-HHmmss` 폴더에 저장된다.

복원은 Neo4j를 중지하고 백업 폴더에서 다음처럼 수행한다. 복원은 기존 DB를 덮어쓰므로 백업 파일을 별도 보관한 뒤 실행한다.

```powershell
& "C:\neo4j\bin\neo4j-admin.bat" database load neo4j --from-path="D:\GraphDB-Backup\graphdb-yyyyMMdd-HHmmss" --overwrite-destination=true
```
