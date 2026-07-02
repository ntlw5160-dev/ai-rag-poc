-- =============================================================================
-- RFP Analysis System - Full PostgreSQL DDL
-- Database: rfp_analysis | Host: 10.11.11.13:5432
-- Usage (Notebook 3 native PostgreSQL):
--   psql -U postgres -f setup_native.sql
--   psql -h localhost -U rfp_user -d rfp_analysis -f rfp_analysis_schema.sql
-- =============================================================================

BEGIN;

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ---------------------------------------------------------------------------
-- Reference / Code Tables
-- ---------------------------------------------------------------------------

CREATE TABLE document_types (
    document_type_code VARCHAR(20) PRIMARY KEY,
    type_name            VARCHAR(100) NOT NULL,
    description          TEXT
);

CREATE TABLE result_types (
    result_type_code VARCHAR(20) PRIMARY KEY,
    type_name        VARCHAR(100) NOT NULL,
    description      TEXT
);

CREATE TABLE change_types (
    change_type_code VARCHAR(20) PRIMARY KEY,
    type_name        VARCHAR(100) NOT NULL,
    description      TEXT
);

-- ---------------------------------------------------------------------------
-- User & Project Management
-- ---------------------------------------------------------------------------

CREATE TABLE users (
    user_id        BIGSERIAL PRIMARY KEY,
    username       VARCHAR(50)  NOT NULL UNIQUE,
    password_hash  VARCHAR(255) NOT NULL,
    name           VARCHAR(100) NOT NULL,
    email          VARCHAR(255) NOT NULL UNIQUE,
    phone          VARCHAR(20),
    role           VARCHAR(50)  NOT NULL DEFAULT 'USER',
    status         VARCHAR(20)  NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'INACTIVE')),
    last_login_at  TIMESTAMPTZ,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE projects (
    project_id   BIGSERIAL PRIMARY KEY,
    project_name VARCHAR(200) NOT NULL,
    description  TEXT,
    created_by   BIGINT       NOT NULL REFERENCES users (user_id),
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE documents (
    document_id          BIGSERIAL PRIMARY KEY,
    document_type_code   VARCHAR(20)  NOT NULL REFERENCES document_types (document_type_code),
    project_id           BIGINT       NOT NULL REFERENCES projects (project_id),
    title                VARCHAR(300) NOT NULL,
    original_file_name   VARCHAR(255) NOT NULL,
    stored_file_name     VARCHAR(255) NOT NULL,
    file_path            TEXT         NOT NULL,
    file_size            BIGINT       NOT NULL CHECK (file_size >= 0),
    mime_type            VARCHAR(100) NOT NULL DEFAULT 'application/pdf',
    uploader_id          BIGINT       NOT NULL REFERENCES users (user_id),
    uploaded_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    description          TEXT
);

-- ---------------------------------------------------------------------------
-- Analysis Workflow
-- ---------------------------------------------------------------------------

CREATE TABLE analyses (
    analysis_id   BIGSERIAL PRIMARY KEY,
    document_id   BIGINT       NOT NULL REFERENCES documents (document_id),
    requested_by  BIGINT       NOT NULL REFERENCES users (user_id),
    requested_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    status        VARCHAR(30)  NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'IN_PROGRESS', 'COMPLETED', 'FAILED', 'CANCELLED')),
    memo          TEXT,
    error_message TEXT
);

CREATE TABLE analysis_versions (
    analysis_version_id BIGSERIAL PRIMARY KEY,
    analysis_id         BIGINT       NOT NULL REFERENCES analyses (analysis_id) ON DELETE CASCADE,
    version_no          INTEGER      NOT NULL CHECK (version_no > 0),
    change_type_code    VARCHAR(20)  NOT NULL REFERENCES change_types (change_type_code),
    change_reason       TEXT,
    version_memo        TEXT,
    created_by          BIGINT       NOT NULL REFERENCES users (user_id),
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (analysis_id, version_no)
);

CREATE TABLE analysis_results (
    analysis_result_id  BIGSERIAL PRIMARY KEY,
    analysis_version_id BIGINT       NOT NULL REFERENCES analysis_versions (analysis_version_id) ON DELETE CASCADE,
    result_type_code    VARCHAR(20)  NOT NULL REFERENCES result_types (result_type_code),
    result_html         TEXT         NOT NULL,
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (analysis_version_id, result_type_code)
);

-- ---------------------------------------------------------------------------
-- RFP Analysis 2.0: traceable requirements and bid workbench
-- ---------------------------------------------------------------------------

CREATE TABLE rfp_requirements (
    rfp_requirement_id        BIGSERIAL PRIMARY KEY,
    analysis_version_id       BIGINT       NOT NULL REFERENCES analysis_versions (analysis_version_id) ON DELETE CASCADE,
    requirement_code          VARCHAR(30)  NOT NULL,
    requirement_category      VARCHAR(20)  NOT NULL,
    requirement_name          VARCHAR(500) NOT NULL,
    requirement_definition    TEXT,
    requirement_text          TEXT         NOT NULL,
    mandatory_conditions_json JSONB,
    source_page_start         INTEGER,
    source_page_end           INTEGER,
    source_anchor             VARCHAR(200),
    review_status             VARCHAR(30)  NOT NULL DEFAULT 'UNREVIEWED'
        CHECK (review_status IN ('UNREVIEWED', 'REVIEWING', 'RESPONDED', 'CONFIRMED', 'EXCLUDED')),
    response_strategy         TEXT,
    risk_level                VARCHAR(20)  NOT NULL DEFAULT 'NONE'
        CHECK (risk_level IN ('NONE', 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    risk_note                 TEXT,
    review_note               TEXT,
    reviewed_by               BIGINT       REFERENCES users (user_id),
    reviewed_at               TIMESTAMPTZ,
    created_at                TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at                TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (analysis_version_id, requirement_code)
);

CREATE TABLE requirement_evidences (
    requirement_evidence_id BIGSERIAL PRIMARY KEY,
    rfp_requirement_id      BIGINT       NOT NULL REFERENCES rfp_requirements (rfp_requirement_id) ON DELETE CASCADE,
    evidence_type           VARCHAR(30)  NOT NULL DEFAULT 'REQUIREMENT',
    page_no                 INTEGER,
    excerpt                 TEXT         NOT NULL,
    source_anchor           VARCHAR(200),
    created_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE bid_checklist_items (
    checklist_item_id    BIGSERIAL PRIMARY KEY,
    analysis_version_id  BIGINT       NOT NULL REFERENCES analysis_versions (analysis_version_id) ON DELETE CASCADE,
    item_type            VARCHAR(30)  NOT NULL,
    item_name            VARCHAR(500) NOT NULL,
    item_description     TEXT,
    source_page_no       INTEGER,
    source_anchor        VARCHAR(200),
    is_required          BOOLEAN      NOT NULL DEFAULT TRUE,
    completion_status    VARCHAR(30)  NOT NULL DEFAULT 'TODO'
        CHECK (completion_status IN ('TODO', 'IN_PROGRESS', 'DONE', 'NOT_APPLICABLE')),
    owner_name           VARCHAR(100),
    due_at               TIMESTAMPTZ,
    note                 TEXT,
    created_at           TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE rfp_issues (
    rfp_issue_id        BIGSERIAL PRIMARY KEY,
    analysis_version_id BIGINT       NOT NULL REFERENCES analysis_versions (analysis_version_id) ON DELETE CASCADE,
    issue_type          VARCHAR(30)  NOT NULL DEFAULT 'RISK',
    title               VARCHAR(500) NOT NULL,
    description         TEXT         NOT NULL,
    severity            VARCHAR(20)  NOT NULL DEFAULT 'MEDIUM'
        CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    source_anchor       VARCHAR(200),
    status              VARCHAR(30)  NOT NULL DEFAULT 'OPEN'
        CHECK (status IN ('OPEN', 'RESOLVED', 'ACCEPTED', 'DISMISSED')),
    resolution_note     TEXT,
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE rfp_decision_items (
    decision_item_id    BIGSERIAL PRIMARY KEY,
    analysis_version_id BIGINT       NOT NULL REFERENCES analysis_versions (analysis_version_id) ON DELETE CASCADE,
    section_code        VARCHAR(20)  NOT NULL,
    section_name        VARCHAR(100) NOT NULL,
    item_title          VARCHAR(500) NOT NULL,
    item_summary        TEXT,
    source_anchor       VARCHAR(200),
    metadata_json       JSONB,
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE reanalysis_requests (
    request_id    BIGSERIAL PRIMARY KEY,
    analysis_id   BIGINT       NOT NULL REFERENCES analyses (analysis_id),
    requested_by  BIGINT       NOT NULL REFERENCES users (user_id),
    requested_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    reason        TEXT         NOT NULL,
    status        VARCHAR(30)  NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'IN_PROGRESS', 'COMPLETED', 'REJECTED'))
);

-- ---------------------------------------------------------------------------
-- Vector DB Integration (RAG Support)
-- ---------------------------------------------------------------------------

CREATE TABLE knowledge_jobs (
    knowledge_job_id BIGSERIAL PRIMARY KEY,
    document_id      BIGINT       NOT NULL REFERENCES documents (document_id),
    requested_by     BIGINT       NOT NULL REFERENCES users (user_id),
    status           VARCHAR(30)  NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'IN_PROGRESS', 'COMPLETED', 'FAILED')),
    started_at       TIMESTAMPTZ,
    completed_at     TIMESTAMPTZ,
    chunk_count      INTEGER      NOT NULL DEFAULT 0 CHECK (chunk_count >= 0),
    embedding_count  INTEGER      NOT NULL DEFAULT 0 CHECK (embedding_count >= 0),
    error_message    TEXT
);

CREATE TABLE knowledge_chunks (
    chunk_id         BIGSERIAL PRIMARY KEY,
    knowledge_job_id BIGINT       NOT NULL REFERENCES knowledge_jobs (knowledge_job_id) ON DELETE CASCADE,
    document_id      BIGINT       NOT NULL REFERENCES documents (document_id),
    chunk_no         INTEGER      NOT NULL CHECK (chunk_no > 0),
    page_no          INTEGER      CHECK (page_no IS NULL OR page_no > 0),
    section_title    VARCHAR(500),
    chunk_text       TEXT         NOT NULL,
    metadata_json    JSONB,
    created_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (knowledge_job_id, chunk_no)
);

CREATE TABLE vector_embeddings (
    embedding_id      BIGSERIAL PRIMARY KEY,
    chunk_id            BIGINT       NOT NULL UNIQUE REFERENCES knowledge_chunks (chunk_id) ON DELETE CASCADE,
    vector_id           VARCHAR(255) NOT NULL,
    embedding_model     VARCHAR(100) NOT NULL,
    vector_store_name   VARCHAR(100) NOT NULL DEFAULT 'chroma',
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE rag_search_logs (
    rag_search_log_id BIGSERIAL PRIMARY KEY,
    analysis_id       BIGINT        NOT NULL REFERENCES analyses (analysis_id),
    chunk_id          BIGINT        NOT NULL REFERENCES knowledge_chunks (chunk_id),
    query_text        TEXT          NOT NULL,
    similarity_score  NUMERIC(10, 8) CHECK (similarity_score IS NULL OR (similarity_score >= 0 AND similarity_score <= 1)),
    rank_no           INTEGER       NOT NULL CHECK (rank_no > 0),
    created_at        TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- System Administration
-- ---------------------------------------------------------------------------

CREATE TABLE system_prompts (
    prompt_id        BIGSERIAL PRIMARY KEY,
    result_type_code VARCHAR(20)  NOT NULL REFERENCES result_types (result_type_code),
    prompt_title     VARCHAR(200) NOT NULL,
    prompt_content   TEXT         NOT NULL,
    is_active        BOOLEAN      NOT NULL DEFAULT TRUE,
    created_by       BIGINT       NOT NULL REFERENCES users (user_id),
    created_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE system_logs (
    log_id      BIGSERIAL PRIMARY KEY,
    user_id     BIGINT       REFERENCES users (user_id),
    action_type VARCHAR(50)  NOT NULL,
    target_type VARCHAR(50),
    target_id   BIGINT,
    message     TEXT,
    ip_address  INET,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- Indexes
-- ---------------------------------------------------------------------------

CREATE INDEX idx_projects_created_by ON projects (created_by);

CREATE INDEX idx_documents_project_id ON documents (project_id);
CREATE INDEX idx_documents_uploader_id ON documents (uploader_id);
CREATE INDEX idx_documents_document_type_code ON documents (document_type_code);
CREATE INDEX idx_documents_uploaded_at ON documents (uploaded_at DESC);

CREATE INDEX idx_analyses_document_id ON analyses (document_id);
CREATE INDEX idx_analyses_requested_by ON analyses (requested_by);
CREATE INDEX idx_analyses_status ON analyses (status);

CREATE INDEX idx_analysis_versions_analysis_id ON analysis_versions (analysis_id);
CREATE INDEX idx_analysis_results_analysis_version_id ON analysis_results (analysis_version_id);
CREATE INDEX idx_analysis_results_result_type_code ON analysis_results (result_type_code);

CREATE INDEX idx_rfp_requirements_version_id ON rfp_requirements (analysis_version_id);
CREATE INDEX idx_rfp_requirements_category ON rfp_requirements (requirement_category);
CREATE INDEX idx_rfp_requirements_review_status ON rfp_requirements (review_status);
CREATE INDEX idx_requirement_evidences_requirement_id ON requirement_evidences (rfp_requirement_id);
CREATE INDEX idx_bid_checklist_items_version_id ON bid_checklist_items (analysis_version_id);
CREATE INDEX idx_bid_checklist_items_status ON bid_checklist_items (completion_status);
CREATE INDEX idx_rfp_issues_version_id ON rfp_issues (analysis_version_id);
CREATE INDEX idx_rfp_issues_status ON rfp_issues (status);
CREATE INDEX idx_rfp_decision_items_version ON rfp_decision_items (analysis_version_id);
CREATE INDEX idx_rfp_decision_items_section ON rfp_decision_items (section_code);

CREATE INDEX idx_reanalysis_requests_analysis_id ON reanalysis_requests (analysis_id);
CREATE INDEX idx_reanalysis_requests_status ON reanalysis_requests (status);

CREATE INDEX idx_knowledge_jobs_document_id ON knowledge_jobs (document_id);
CREATE INDEX idx_knowledge_jobs_status ON knowledge_jobs (status);

CREATE INDEX idx_knowledge_chunks_document_id ON knowledge_chunks (document_id);
CREATE INDEX idx_knowledge_chunks_knowledge_job_id ON knowledge_chunks (knowledge_job_id);

CREATE INDEX idx_vector_embeddings_vector_id ON vector_embeddings (vector_id);

CREATE INDEX idx_rag_search_logs_analysis_id ON rag_search_logs (analysis_id);
CREATE INDEX idx_rag_search_logs_chunk_id ON rag_search_logs (chunk_id);

CREATE INDEX idx_system_prompts_result_type_code ON system_prompts (result_type_code);
CREATE INDEX idx_system_prompts_is_active ON system_prompts (is_active) WHERE is_active = TRUE;

CREATE INDEX idx_system_logs_user_id ON system_logs (user_id);
CREATE INDEX idx_system_logs_created_at ON system_logs (created_at DESC);
CREATE INDEX idx_system_logs_action_type ON system_logs (action_type);

-- ---------------------------------------------------------------------------
-- updated_at trigger
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_users_updated_at
    BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

CREATE TRIGGER trg_projects_updated_at
    BEFORE UPDATE ON projects
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

CREATE TRIGGER trg_system_prompts_updated_at
    BEFORE UPDATE ON system_prompts
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

CREATE TRIGGER trg_rfp_requirements_updated_at
    BEFORE UPDATE ON rfp_requirements
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

CREATE TRIGGER trg_bid_checklist_items_updated_at
    BEFORE UPDATE ON bid_checklist_items
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

CREATE TRIGGER trg_rfp_issues_updated_at
    BEFORE UPDATE ON rfp_issues
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

-- ---------------------------------------------------------------------------
-- Reference Data (Seed)
-- ---------------------------------------------------------------------------

INSERT INTO document_types (document_type_code, type_name, description) VALUES
    ('RFP',      'Request for Proposal',  'RFP 원본 문서'),
    ('PROPOSAL', 'Proposal Document',     '제안서 문서'),
    ('COMPANY',  'Company Reference',     '회사 참고 자료');

INSERT INTO result_types (result_type_code, type_name, description) VALUES
    ('REPORT', '제안검토 종합 리포트', 'RFP 원문과 지식화된 경험 자산을 종합한 제안 착수 판단 리포트'),
    ('BIZ',   '사업 판단',       '사업명, 예산, 기간, 목적, 계약/입찰 방식 등 제안 의사결정 핵심 정보'),
    ('ELIG',  '참여 조건',       '참가자격, 공동수급, 실적, 인증/면허, 하도급, 제안 제한사항'),
    ('REQ',   '요구사항',        '기능, 장비, 보안, 성능, 운영, 유지보수, 프로젝트관리 요구사항'),
    ('GUIDE', '제안 전략',       '요구사항·평가·경험 자산 기반 제안 대응 전략'),
    ('EVAL',  '평가 대응',       '평가항목, 배점, 고득점 포인트, 감점 위험'),
    ('DOC',   '제출 체크',       '제출서류, 제출방식, 일정, 발표, 질의응답, 가격입찰, 산출물'),
    ('RISK',  '리스크',          '리스크, 제약 조건, 계약상 불리 조건, 확인 필요 사항'),
    ('ETC',   '리스크',          '과거 기타항목 분석 호환 코드');

INSERT INTO change_types (change_type_code, type_name, description) VALUES
    ('INITIAL',     'Initial Analysis',  '최초 분석'),
    ('MANUAL_EDIT', 'Manual Edit',       '내용 수정'),
    ('REANALYSIS',  'Re-analysis',       '재분석 요청 결과');

COMMIT;
