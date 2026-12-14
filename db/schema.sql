-- ============================================================
-- AI 문서전처리 파이프라인 구축 PoC — PostgreSQL 16 + pgvector
-- 설계 산출물 v3.2 기준 (6개 테이블 · 67개 컬럼 · 4개 인덱스 · 5계정 Seed)
-- 실행 방법: DBeaver에서 파일 열기 후 Alt + X (전체 스크립트 실행)
-- ============================================================

-- 0. 필수 확장(Extension) 활성화
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. users (사용자 계정 · 7개 컬럼)
CREATE TABLE IF NOT EXISTS users (
    user_id       SERIAL       PRIMARY KEY,
    login_id      VARCHAR(50)  NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    user_name     VARCHAR(50)  NOT NULL,
    role          VARCHAR(20)  NOT NULL DEFAULT 'USER'
                  CHECK (role IN ('USER', 'ADMIN')),
    is_active     BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMP    NOT NULL DEFAULT NOW()
);

-- 2. documents (업로드 문서 · 9개 컬럼)
CREATE TABLE IF NOT EXISTS documents (
    document_id     SERIAL       PRIMARY KEY,
    file_name       VARCHAR(255) NOT NULL,
    file_path       VARCHAR(500) NOT NULL,
    file_size_bytes BIGINT       NOT NULL,
    file_hash       VARCHAR(64)  NOT NULL UNIQUE,
    page_count      INTEGER      NOT NULL,
    doc_status      VARCHAR(20)  NOT NULL DEFAULT 'UPLOADED'
                    CHECK (doc_status IN ('UPLOADED', 'ANALYZED')),
    uploaded_by     INTEGER      NOT NULL
                    REFERENCES users(user_id) ON DELETE RESTRICT,
    uploaded_at     TIMESTAMP    NOT NULL DEFAULT NOW()
);

-- 3. analysis_jobs (분석 작업 이력 · 17개 컬럼)
CREATE TABLE IF NOT EXISTS analysis_jobs (
    job_id          SERIAL      PRIMARY KEY,
    document_id     INTEGER     NOT NULL
                    REFERENCES documents(document_id) ON DELETE CASCADE,
    parser_type     VARCHAR(20) NOT NULL
                    CHECK (parser_type IN ('DOCLING', 'UNSTRUCTURED', 'NEMO')),
    chunk_strategy  VARCHAR(30) NOT NULL DEFAULT 'AUTO'
                    CHECK (chunk_strategy IN ('AUTO', 'BY_TITLE', 'FIXED_SIZE')),
    chunk_size      INTEGER     NOT NULL DEFAULT 1000,
    chunk_overlap   INTEGER     NOT NULL DEFAULT 150,
    status          VARCHAR(20) NOT NULL DEFAULT 'QUEUED'
                    CHECK (status IN ('QUEUED', 'PROCESSING', 'COMPLETED', 'FAILED', 'CANCELLED')),
    current_step    VARCHAR(20) NULL
                    CHECK (current_step IN ('PARSING', 'OCR', 'CHUNKING', 'EMBEDDING', 'SAVING')),
    progress_pct    INTEGER     NOT NULL DEFAULT 0
                    CHECK (progress_pct BETWEEN 0 AND 100),
    processed_pages INTEGER     NOT NULL DEFAULT 0,
    total_pages     INTEGER     NOT NULL,
    error_step      VARCHAR(20) NULL
                    CHECK (error_step IN ('PARSING', 'OCR', 'CHUNKING', 'EMBEDDING', 'SAVING')),
    error_message   TEXT        NULL,
    requested_by    INTEGER     NOT NULL
                    REFERENCES users(user_id) ON DELETE RESTRICT,
    requested_at    TIMESTAMP   NOT NULL DEFAULT NOW(),
    started_at      TIMESTAMP   NULL,
    finished_at     TIMESTAMP   NULL,
    CHECK (chunk_overlap >= 0 AND chunk_overlap < chunk_size)
);

-- 4. analysis_results (분석 결과 버전 · 10개 컬럼)
CREATE TABLE IF NOT EXISTS analysis_results (
    result_id         SERIAL       PRIMARY KEY,
    document_id       INTEGER      NOT NULL
                      REFERENCES documents(document_id) ON DELETE CASCADE,
    job_id            INTEGER      NOT NULL UNIQUE
                      REFERENCES analysis_jobs(job_id) ON DELETE CASCADE,
    result_version    INTEGER      NOT NULL,
    parser_type       VARCHAR(20)  NOT NULL
                      CHECK (parser_type IN ('DOCLING', 'UNSTRUCTURED', 'NEMO')),
    embedding_model   VARCHAR(100) NOT NULL DEFAULT 'bge-m3',
    chunk_count       INTEGER      NOT NULL,
    ocr_page_count    INTEGER      NOT NULL DEFAULT 0,
    ocr_warning_pages JSONB        NULL,
    created_at        TIMESTAMP    NOT NULL DEFAULT NOW(),
    UNIQUE (document_id, result_version)
);

-- 5. document_chunks (청크·벡터 저장 · 11개 컬럼)
CREATE TABLE IF NOT EXISTS document_chunks (
    chunk_id       BIGSERIAL    PRIMARY KEY,
    result_id      INTEGER      NOT NULL
                   REFERENCES analysis_results(result_id) ON DELETE CASCADE,
    chunk_index    INTEGER      NOT NULL,
    content        TEXT         NOT NULL,
    page_no        INTEGER      NOT NULL,
    section_title  VARCHAR(255) NULL,
    element_type   VARCHAR(20)  NOT NULL DEFAULT 'TEXT'
                   CHECK (element_type IN ('TEXT', 'TABLE', 'OCR', 'IMAGE_CAPTION')),
    ocr_confidence REAL         NULL,
    is_ocr_warning BOOLEAN      NOT NULL DEFAULT FALSE,
    embedding      VECTOR(1024) NOT NULL,
    created_at     TIMESTAMP    NOT NULL DEFAULT NOW(),
    UNIQUE (result_id, chunk_index)
);

-- 6. rag_query_logs (RAG 질의 로그 · 13개 컬럼 · 전체/단일 문서 질의 지원)
CREATE TABLE IF NOT EXISTS rag_query_logs (
    query_log_id      BIGSERIAL    PRIMARY KEY,
    result_id         INTEGER      NULL
                      REFERENCES analysis_results(result_id) ON DELETE SET NULL,
    asked_by          INTEGER      NOT NULL
                      REFERENCES users(user_id) ON DELETE RESTRICT,
    parser_type       VARCHAR(20)  NOT NULL
                      CHECK (parser_type IN ('DOCLING', 'UNSTRUCTURED', 'NEMO')),
    target_result_ids JSONB        NOT NULL,
    question          TEXT         NOT NULL,
    top_k             INTEGER      NOT NULL DEFAULT 5,
    llm_model         VARCHAR(100) NOT NULL,
    answer            TEXT         NOT NULL,
    is_grounded       BOOLEAN      NOT NULL,
    retrieved_chunks  JSONB        NOT NULL,
    latency_ms        INTEGER      NOT NULL,
    created_at        TIMESTAMP    NOT NULL DEFAULT NOW()
);

-- 7. 필수 인덱스 4종
CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw
    ON document_chunks USING hnsw (embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS idx_chunks_result_warn
    ON document_chunks (result_id, is_ocr_warning, element_type);

CREATE UNIQUE INDEX IF NOT EXISTS uq_active_job_doc_parser
    ON analysis_jobs (document_id, parser_type)
    WHERE status IN ('QUEUED', 'PROCESSING');

CREATE INDEX IF NOT EXISTS idx_qlogs_parser_created
    ON rag_query_logs (parser_type, created_at DESC);

-- 8. 초기 테스트 계정 5건 Seed (bcrypt 암호화 저장, 재실행 시 중복 무시)
INSERT INTO users (login_id, password_hash, user_name, role)
VALUES
    ('admin1', crypt('admin1234!', gen_salt('bf', 12)), '관리자',   'ADMIN'),
    ('user01', crypt('user1234!',  gen_salt('bf', 12)), '팀원 01', 'USER'),
    ('user02', crypt('user1234!',  gen_salt('bf', 12)), '팀원 02', 'USER'),
    ('user03', crypt('user1234!',  gen_salt('bf', 12)), '팀원 03', 'USER'),
    ('user04', crypt('user1234!',  gen_salt('bf', 12)), '팀원 04', 'USER')
ON CONFLICT (login_id) DO NOTHING;
