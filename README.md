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
