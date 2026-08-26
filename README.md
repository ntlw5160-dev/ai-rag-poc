# RFP 분석 시스템 PoC

FastAPI 백엔드와 Streamlit 프론트엔드로 구성한 RFP 분석 시스템입니다. Docker는 사용하지 않고, 노트북 3대에 직접 설치해서 실행합니다.

## 노트북 역할

| 장비 | IP | 역할 |
| --- | --- | --- |
| Notebook 1 | 10.11.11.11 | 개발/통제 PC, Cursor, GitHub 관리 |
| Notebook 2 | 10.11.11.12 | FastAPI, pdfplumber, Ollama qwen3:8b, RAG/분석 처리 |
| Notebook 3 | 10.11.11.13 | Streamlit UI, PostgreSQL, 파일 저장소, 결과 조회 |

## 네트워크 포트

| 서비스 | 장비 | 포트 |
| --- | --- | --- |
| FastAPI | Notebook 2 | 8000 |
| Ollama | Notebook 2 | 11434 |
| Streamlit | Notebook 3 | 8501 |
| PostgreSQL | Notebook 3 | 5432 |

Notebook 3에서 Notebook 2의 `http://10.11.11.12:8000`에 접근 가능해야 합니다. Notebook 2에서 Notebook 3의 PostgreSQL `10.11.11.13:5432`에 접근 가능해야 합니다.

## Notebook 3 - PostgreSQL 및 Streamlit

PostgreSQL을 설치한 뒤 `postgresql.conf`에서 `listen_addresses = '*'` 또는 `listen_addresses = '10.11.11.13'`를 설정합니다.

`pg_hba.conf` 예시:

```text
host    rfp_analysis    rfp_user    10.11.11.12/32    scram-sha-256
host    rfp_analysis    rfp_user    10.11.11.13/32    scram-sha-256
```

DB 초기화:

```powershell
.\scripts\notebook3_init_db.ps1
```

기존 DB를 RFP 분석 2.0 구조로 확장할 때는, PostgreSQL 백업 후 아래 마이그레이션을 한 번 실행합니다. 기존 분석 이력은 보존되며, 기존 문서는 재분석해야 요구사항 대응 워크벤치 데이터가 생성됩니다.

```powershell
psql -h 10.11.11.13 -U rfp_user -d rfp_analysis -f database\migrations\001_rfp_analysis_v2.sql
```

Streamlit 실행:

```powershell
.\scripts\notebook3_start_ui.ps1
```

접속 주소:

```text
http://10.11.11.13:8501
```

## Notebook 2 - FastAPI 및 qwen3

Ollama 모델 준비:

```powershell
ollama pull qwen3:8b
ollama serve
```

첫 qwen3 호출은 모델 로딩 때문에 오래 걸릴 수 있습니다. 분석 요청 timeout은 기본 300초입니다.

백엔드 환경 파일:

```powershell
copy backend\.env.example backend\.env
```

`backend\.env` 핵심 설정:

```env
DATABASE_URL=postgresql+psycopg2://rfp_user:change_me@10.11.11.13:5432/rfp_analysis
OLLAMA_BASE_URL=http://10.11.11.12:11434
OLLAMA_MODEL=qwen3:8b
KNOWLEDGE_CHUNK_SIZE=800
KNOWLEDGE_CHUNK_OVERLAP=100
USE_MOCK_LLM=false
CORS_ORIGINS=http://10.11.11.13:8501,http://localhost:8501
```

FastAPI 실행:

```powershell
.\scripts\notebook2_start_api.ps1
```

확인 주소:

```text
http://10.11.11.12:8000/health
http://10.11.11.12:8000/docs
```

## Notebook 1 - 개발

```powershell
git clone https://github.com/parkju-GIT/Cursor-AI.git "Cursor AI"
cd "Cursor AI"
git checkout Cursor-AI
```

개발 후 `Cursor-AI` 브랜치에 push하면 Notebook 2/3에서 pull 받아 실행합니다.

## 분석 흐름

1. 사용자가 Notebook 3 Streamlit에 접속합니다.
2. RFP PDF를 업로드합니다.
3. Streamlit이 Notebook 2 FastAPI `/documents/upload`, `/analyses/run`을 호출합니다.
4. FastAPI가 PDF 텍스트를 추출하고 Ollama qwen3:8b에 분석을 요청합니다.
5. 분석 결과가 PostgreSQL에 버전별로 저장됩니다.
6. 사용자는 Streamlit에서 결과를 확인하고 수정/재분석할 수 있습니다.

## 나라장터 관계분석 데이터 보강

2022~2025년 기본 수집과 정규화가 끝난 뒤 노트북 2에서 실행합니다. 전체 투찰업체,
수주·추적업체의 기본정보·업종·공급품목을 이어받기 방식으로 수집하고 Neo4j 경쟁·협력 관계까지 갱신합니다.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\enrich_procurement_graph.ps1
```

중단해도 같은 명령을 다시 실행하면 완료된 API 페이지는 건너뜁니다.

## 나라장터 분석 API

노트북 2 FastAPI는 Neo4j Vector Index, Full-text Index, GDS와 Ollama 모델을 조합해
다섯 가지 관계분석 질문을 처리합니다. Cypher는 질문 유형별 고정 템플릿과 파라미터만
사용하며 LLM이 쿼리를 직접 생성하지 않습니다.

```env
PROCUREMENT_VECTOR_INDEX_NAME=bid_notice_qwen3_embedding_v1
PROCUREMENT_FULLTEXT_INDEX_NAME=bid_notice_fulltext_v1
PROCUREMENT_RERANKER_ENABLED=true
PROCUREMENT_RERANKER_MODEL=qwen3-reranker:0.6b
PROCUREMENT_RERANKER_TIMEOUT_SECONDS=180
PROCUREMENT_RERANKER_CANDIDATES=12
PROCUREMENT_ANALYSIS_TOP_K=10
```

Reranker 모델을 아직 준비하지 않았다면 API는 RRF 하이브리드 순위로 자동 대체하고
응답의 `warnings`에 사유를 기록합니다.

주요 엔드포인트:

| 메서드 | 경로 | 용도 |
| --- | --- | --- |
| GET | `/procurement-analysis/health` | Neo4j·GDS·검색 인덱스 상태 확인 |
| GET | `/procurement-analysis/question-types` | 5가지 질문 유형 조회 |
| POST | `/procurement-analysis/search` | Vector+Full-text+Reranker 유사사업 검색 |
| POST | `/procurement-analysis/run` | 질문 유형별 관계분석과 근거·그래프 반환 |
| GET | `/procurement-analysis/gds/suppliers` | 경쟁·협력 PageRank 순위 |
| GET | `/procurement-analysis/filters/agencies` | 기관 필터 검색 |
| GET | `/procurement-analysis/filters/suppliers` | 업체 필터 검색 |

Swagger에서 인증 후 테스트합니다.

```text
http://10.11.11.12:8000/docs
```

## RFP 분석 2.0

분석 결과는 기존의 6개 요약 탭과 함께 다음 데이터를 별도로 저장합니다.

- 원문 요구사항 ID(SFR/PER/SIR/SER/QUR/PSR), 제목, 전체 근거 문구, PDF 페이지
- 요구사항별 제안 대응방안, 검토 상태, 리스크 및 검토 메모
- 제출·평가·보안·일정 점검 항목과 자동 발견 리스크

이 데이터는 `분석 결과` 화면의 **요구사항 대응 워크벤치**에서 검토합니다. 새 분석 또는 재분석을 실행하면 해당 분석 버전의 요구사항 스냅샷이 생성됩니다.

지식화 청크 기본값:

```env
KNOWLEDGE_CHUNK_SIZE=800
KNOWLEDGE_CHUNK_OVERLAP=100
```

## 기본 관리자

최초 API 기동 시 기본 관리자 계정이 생성됩니다.

```text
admin / admin123
```

PoC 이후에는 반드시 비밀번호와 `SECRET_KEY`를 변경하세요.
