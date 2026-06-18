# RFP Analysis System PoC

API 정의서 기준 FastAPI 백엔드 + Streamlit 프론트엔드.  
**Docker Compose 없이** 노트북 3대에 직접 설치·실행합니다.

## 노트북 역할

| 노트북 | IP | 설치/실행 |
|--------|-----|-----------|
| Notebook 1 | 10.11.11.11 | Cursor, Git — 코드 작성·푸시 |
| Notebook 2 | 10.11.11.12 | Python, Ollama, **FastAPI** (:8000) |
| Notebook 3 | 10.11.11.13 | PostgreSQL, Chroma(선택), **Streamlit** (:8501), 파일 저장 |

## 사전 준비 (공통)

- Python 3.11+
- Git
- 같은 LAN에 3대 노트북 IP 고정 (10.11.11.11 / 12 / 13)
- Notebook 2 → Notebook 3 PostgreSQL `:5432` 접속 가능
- Notebook 3 → Notebook 2 FastAPI `:8000` 접속 가능

---

## Notebook 3 — PostgreSQL (네이티브 설치)

### 1) PostgreSQL 설치

[PostgreSQL Windows 설치](https://www.postgresql.org/download/windows/) 후 서비스 실행.  
`postgresql.conf`에서 `listen_addresses = '*'` (또는 `'10.11.11.13'`) 설정,  
`pg_hba.conf`에 Notebook 2 IP 허용 예:

```
host    rfp_analysis    rfp_user    10.11.11.12/32    scram-sha-256
host    rfp_analysis    rfp_user    10.11.11.13/32    scram-sha-256
```

### 2) DB·계정·스키마 생성

```powershell
# 저장소 루트에서
.\scripts\notebook3_init_db.ps1
```

또는 수동:

```powershell
psql -U postgres -f database\setup_native.sql
psql -h localhost -U rfp_user -d rfp_analysis -f database\rfp_analysis_schema.sql
```

### 3) Streamlit UI 실행

```powershell
.\scripts\notebook3_start_ui.ps1
```

브라우저: `http://10.11.11.13:8501`

업로드 파일 저장: Notebook 3 로컬 `backend/storage/uploads` 또는 Backend가 Notebook 2에 있으면 Notebook 2의 `UPLOAD_DIR` 사용 (아래 참고).

---

## Notebook 2 — FastAPI

### 1) Ollama (선택)

```powershell
ollama pull qwen3:8b
ollama serve
```

미설치 시 `.env`의 `USE_MOCK_LLM=true`로 mock 분석 동작.

### 2) Backend 실행

```powershell
copy backend\.env.example backend\.env
# DATABASE_URL → Notebook 3 PostgreSQL (10.11.11.13:5432)
.\scripts\notebook2_start_api.ps1
```

API 확인: `http://10.11.11.12:8000/health`  
Swagger: `http://10.11.11.12:8000/docs`

`backend\.env` 예시:

```
DATABASE_URL=postgresql+psycopg2://rfp_user:change_me@10.11.11.13:5432/rfp_analysis
UPLOAD_DIR=./storage/uploads
CORS_ORIGINS=http://10.11.11.13:8501,http://localhost:8501
```

기본 관리자 (최초 API 기동 시 생성): `admin` / `admin123`

---

## Notebook 1 — 개발

```powershell
git clone <repo>
cd "Cursor AI"
# 코드 수정 후 push → Notebook 2/3에서 pull
```

---

## 화면 ↔ API 매핑

| 화면 | 페이지 | API |
|------|--------|-----|
| SCR-001 | 로그인 | POST /auth/login |
| SCR-002 | 사용자 등록 | POST /users/register |
| SCR-004 | 사용자 관리 | GET/PATCH /users |
| SCR-005 | 사업 관리 | /projects |
| SCR-006 | 문서 등록 | POST /documents/upload |
| SCR-007 | 문서 목록/상세 | GET/DELETE /documents |
| SCR-008 | 참고지식 관리 | /knowledge/* |
| SCR-009 | 지식 검색 테스트 | POST /knowledge/search-test |
| SCR-010 | RFP 분석 실행 | POST /analyses/run |
| SCR-011 | 분석 진행 상태 | /analyses/{id}/* |
| SCR-012 | 분석 결과 조회 | GET /analysis-results |
| SCR-013 | 분석 결과 수정 | POST /analysis-results/manual-edit |
| SCR-014 | 재분석 요청 | /reanalysis-requests |
| SCR-015 | 분석 버전 이력 | /analysis-versions |

`frontend\.env`:

```
API_BASE_URL=http://10.11.11.12:8000
```

---

## PoC 메모

- Docker Compose **사용 안 함** — PostgreSQL·앱 모두 OS에 직접 설치
- LLM/Ollama 미연결 시 mock HTML 분석
- 지식화: pdfplumber 청킹 + mock embedding
- Chroma(:8001)는 추후 연동 가능 (현재 mock vector_id)
