import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.config import ENV_FILE_PATH, settings
from app.database import Base, SessionLocal
from app.models import User
from app.routers import (
    analyses,
    auth,
    bids,
    codes,
    documents,
    knowledge,
    procurement_analysis,
    projects,
    results,
    users,
    workbench,
)
from app.services.file_storage import ensure_upload_dir

logger = logging.getLogger("uvicorn.error")


def seed_admin_user() -> None:
    db: Session = SessionLocal()
    try:
        if db.query(User).filter(User.username == "admin").first():
            return
        admin = User(
            username="admin",
            password_hash=hash_password("admin123"),
            name="관리자",
            email="admin@example.com",
            phone="010-0000-0000",
            role="ADMIN",
            status="APPROVED",
        )
        db.add(admin)
        db.commit()
    finally:
        db.close()


def ensure_schema_updates() -> None:
    db: Session = SessionLocal()
    try:
        db.execute(text("CREATE SCHEMA IF NOT EXISTS procurement_graph"))
        db.commit()
        db.execute(text("ALTER TABLE analyses ADD COLUMN IF NOT EXISTS error_message TEXT"))
        db.execute(text("ALTER TABLE vector_embeddings ADD COLUMN IF NOT EXISTS embedding_json JSONB"))
        Base.metadata.create_all(bind=db.get_bind())
        db.execute(text("""
            INSERT INTO result_types (result_type_code, type_name, description) VALUES
                ('REPORT', '제안검토 종합 리포트', 'RFP 원문과 지식화된 경험 자산을 종합한 제안 착수 판단 리포트'),
                ('BIZ',   '사업 판단',   '사업명, 예산, 기간, 목적, 계약/입찰 방식 등 제안 의사결정 핵심 정보'),
                ('ELIG',  '참여 조건',   '참가자격, 공동수급, 실적, 인증/면허, 하도급, 제안 제한사항'),
                ('REQ',   '요구사항',    '기능, 장비, 보안, 성능, 운영, 유지보수, 프로젝트관리 요구사항'),
                ('GUIDE', '제안 전략',   '요구사항·평가·경험 자산 기반 제안 대응 전략'),
                ('EVAL',  '평가 대응',   '평가항목, 배점, 고득점 포인트, 감점 위험'),
                ('DOC',   '제출 체크',   '제출서류, 제출방식, 일정, 발표, 질의응답, 가격입찰, 산출물'),
                ('RISK',  '리스크',      '리스크, 제약 조건, 계약상 불리 조건, 확인 필요 사항')
            ON CONFLICT (result_type_code) DO UPDATE SET
                type_name = EXCLUDED.type_name,
                description = EXCLUDED.description
        """))
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS project_knowledge_cards (
                knowledge_card_id BIGSERIAL PRIMARY KEY,
                project_id BIGINT NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
                document_id BIGINT NOT NULL REFERENCES documents (document_id) ON DELETE CASCADE,
                knowledge_job_id BIGINT REFERENCES knowledge_jobs (knowledge_job_id) ON DELETE SET NULL,
                card_category VARCHAR(100),
                business_type VARCHAR(200),
                environment VARCHAR(200),
                requirements_json JSONB,
                strategies_json JSONB,
                differentiation_json JSONB,
                risks_json JSONB,
                checkpoints_json JSONB,
                evidence_json JSONB,
                summary TEXT NOT NULL,
                search_text TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE (project_id, document_id)
            )
        """))
        db.execute(text("CREATE INDEX IF NOT EXISTS idx_project_knowledge_cards_project ON project_knowledge_cards (project_id)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS idx_project_knowledge_cards_document ON project_knowledge_cards (document_id)"))
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS rfp_decision_items (
                decision_item_id BIGSERIAL PRIMARY KEY,
                analysis_version_id BIGINT NOT NULL REFERENCES analysis_versions (analysis_version_id) ON DELETE CASCADE,
                section_code VARCHAR(20) NOT NULL,
                section_name VARCHAR(100) NOT NULL,
                item_title VARCHAR(500) NOT NULL,
                item_summary TEXT,
                source_anchor VARCHAR(200),
                metadata_json JSONB,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """))
        db.execute(text("CREATE INDEX IF NOT EXISTS idx_rfp_decision_items_version ON rfp_decision_items (analysis_version_id)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS idx_rfp_decision_items_section ON rfp_decision_items (section_code)"))
        workbench_table = db.scalar(text("SELECT to_regclass('public.rfp_requirements')"))
        if workbench_table is None:
            logger.warning(
                "RFP 분석 2.0 워크벤치 테이블이 없습니다. "
                "database/migrations/001_rfp_analysis_v2.sql 을 적용한 뒤 RFP를 재분석하세요."
            )
        db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_upload_dir()
    if settings.use_mock_llm:
        logger.warning(
            "USE_MOCK_LLM=true — Mock 분석 모드입니다. qwen3 사용 시 backend/.env 에 USE_MOCK_LLM=false 설정"
        )
    else:
        logger.info(
            "qwen3 분석 모드: Ollama %s / model=%s",
            settings.ollama_base_url,
            settings.ollama_model,
        )
    try:
        ensure_schema_updates()
        seed_admin_user()
    except Exception as exc:
        logger.error(
            "Application startup failed: PostgreSQL 연결/초기화 실패. "
            "backend/.env의 DATABASE_URL, Notebook 3 PostgreSQL(5432) 실행, "
            "listen_addresses='*', pg_hba.conf(10.11.11.12 허용), 방화벽 5432 확인. "
            "Notebook 2에서: psql -h 10.11.11.13 -U rfp_user -d rfp_analysis"
        )
        raise RuntimeError(
            "PostgreSQL 연결 실패. backend/.env DATABASE_URL과 Notebook 3 DB 설정을 확인하세요."
        ) from exc
    yield


app = FastAPI(title="RFP Analysis API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(projects.router)
app.include_router(documents.router)
app.include_router(knowledge.router)
app.include_router(bids.router)
app.include_router(analyses.router)
app.include_router(results.router_results)
app.include_router(results.router_versions)
app.include_router(results.router_reanalysis)
app.include_router(workbench.router)
app.include_router(codes.router)
app.include_router(procurement_analysis.router)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "api_revision": "rfp-workbench-v2-20260623",
        "use_mock_llm": settings.use_mock_llm,
        "ollama_model": settings.ollama_model,
        "ollama_base_url": settings.ollama_base_url,
        "ollama_timeout_seconds": settings.ollama_timeout_seconds,
        "ollama_num_predict": settings.ollama_num_predict,
        "ollama_num_ctx": settings.ollama_num_ctx,
        "analysis_max_chars": settings.analysis_max_chars,
        "env_file": ENV_FILE_PATH,
    }
