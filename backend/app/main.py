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
from app.routers import analyses, auth, codes, documents, knowledge, projects, prompts, results, users, workbench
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
        db.execute(text("ALTER TABLE analyses ADD COLUMN IF NOT EXISTS error_message TEXT"))
        db.execute(text("ALTER TABLE vector_embeddings ADD COLUMN IF NOT EXISTS embedding_json JSONB"))
        Base.metadata.create_all(bind=db.get_bind())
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
app.include_router(analyses.router)
app.include_router(results.router_results)
app.include_router(results.router_versions)
app.include_router(results.router_reanalysis)
app.include_router(workbench.router)
app.include_router(codes.router)
app.include_router(prompts.router)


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
