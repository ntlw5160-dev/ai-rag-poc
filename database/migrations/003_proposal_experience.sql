-- =============================================================================
-- Proposal Experience Intelligence migration
-- Adds structured proposal-experience entities above raw document chunks.
-- Example:
--   psql -h 10.11.11.13 -U rfp_user -d rfp_analysis -f 003_proposal_experience.sql
-- =============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS proposal_responses (
    proposal_response_id BIGSERIAL PRIMARY KEY,
    project_id           BIGINT      NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    document_id          BIGINT      NOT NULL REFERENCES documents (document_id) ON DELETE CASCADE,
    knowledge_job_id     BIGINT      REFERENCES knowledge_jobs (knowledge_job_id) ON DELETE SET NULL,
    response_code        VARCHAR(50) NOT NULL,
    response_category    VARCHAR(100),
    response_title       VARCHAR(500) NOT NULL,
    response_text        TEXT        NOT NULL,
    source_page_start    INTEGER,
    source_page_end      INTEGER,
    source_anchor        VARCHAR(200),
    evidence_json        JSONB,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_id, document_id, response_code)
);

CREATE TABLE IF NOT EXISTS requirement_response_mappings (
    mapping_id           BIGSERIAL PRIMARY KEY,
    project_id           BIGINT      NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    rfp_requirement_id   BIGINT      REFERENCES rfp_requirements (rfp_requirement_id) ON DELETE CASCADE,
    proposal_response_id BIGINT      REFERENCES proposal_responses (proposal_response_id) ON DELETE CASCADE,
    mapping_status       VARCHAR(30) NOT NULL DEFAULT 'CANDIDATE',
    confidence_score     NUMERIC(10,8),
    mapping_note         TEXT,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_id, rfp_requirement_id, proposal_response_id)
);

CREATE TABLE IF NOT EXISTS strategy_patterns (
    strategy_pattern_id BIGSERIAL PRIMARY KEY,
    project_id          BIGINT      NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    knowledge_card_id   BIGINT      REFERENCES project_knowledge_cards (knowledge_card_id) ON DELETE SET NULL,
    pattern_name        VARCHAR(300) NOT NULL,
    pattern_category    VARCHAR(100),
    pattern_text        TEXT        NOT NULL,
    source_document_id  BIGINT      REFERENCES documents (document_id) ON DELETE SET NULL,
    source_anchor       VARCHAR(200),
    quality_status      VARCHAR(30) NOT NULL DEFAULT 'DRAFT',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS risk_patterns (
    risk_pattern_id    BIGSERIAL PRIMARY KEY,
    project_id         BIGINT      NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    knowledge_card_id  BIGINT      REFERENCES project_knowledge_cards (knowledge_card_id) ON DELETE SET NULL,
    risk_name          VARCHAR(300) NOT NULL,
    risk_category      VARCHAR(100),
    risk_text          TEXT        NOT NULL,
    mitigation_text    TEXT,
    source_document_id BIGINT      REFERENCES documents (document_id) ON DELETE SET NULL,
    source_anchor      VARCHAR(200),
    quality_status     VARCHAR(30) NOT NULL DEFAULT 'DRAFT',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS differentiation_patterns (
    differentiation_pattern_id BIGSERIAL PRIMARY KEY,
    project_id                 BIGINT      NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    knowledge_card_id          BIGINT      REFERENCES project_knowledge_cards (knowledge_card_id) ON DELETE SET NULL,
    differentiation_name       VARCHAR(300) NOT NULL,
    differentiation_category   VARCHAR(100),
    differentiation_text       TEXT        NOT NULL,
    source_document_id         BIGINT      REFERENCES documents (document_id) ON DELETE SET NULL,
    source_anchor              VARCHAR(200),
    quality_status             VARCHAR(30) NOT NULL DEFAULT 'DRAFT',
    created_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS reference_projects (
    reference_project_id BIGSERIAL PRIMARY KEY,
    source_project_id    BIGINT      NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    target_project_id    BIGINT      NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    relation_type        VARCHAR(50) NOT NULL DEFAULT 'SIMILAR',
    similarity_reason    TEXT,
    similarity_score     NUMERIC(10,8),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (source_project_id, target_project_id, relation_type)
);

CREATE INDEX IF NOT EXISTS idx_proposal_responses_project ON proposal_responses (project_id);
CREATE INDEX IF NOT EXISTS idx_proposal_responses_document ON proposal_responses (document_id);
CREATE INDEX IF NOT EXISTS idx_requirement_response_mappings_project ON requirement_response_mappings (project_id);
CREATE INDEX IF NOT EXISTS idx_strategy_patterns_project ON strategy_patterns (project_id);
CREATE INDEX IF NOT EXISTS idx_risk_patterns_project ON risk_patterns (project_id);
CREATE INDEX IF NOT EXISTS idx_differentiation_patterns_project ON differentiation_patterns (project_id);
CREATE INDEX IF NOT EXISTS idx_reference_projects_source ON reference_projects (source_project_id);
CREATE INDEX IF NOT EXISTS idx_reference_projects_target ON reference_projects (target_project_id);

CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_proposal_responses_updated_at ON proposal_responses;
CREATE TRIGGER trg_proposal_responses_updated_at
    BEFORE UPDATE ON proposal_responses
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

DROP TRIGGER IF EXISTS trg_requirement_response_mappings_updated_at ON requirement_response_mappings;
CREATE TRIGGER trg_requirement_response_mappings_updated_at
    BEFORE UPDATE ON requirement_response_mappings
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

DROP TRIGGER IF EXISTS trg_strategy_patterns_updated_at ON strategy_patterns;
CREATE TRIGGER trg_strategy_patterns_updated_at
    BEFORE UPDATE ON strategy_patterns
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

DROP TRIGGER IF EXISTS trg_risk_patterns_updated_at ON risk_patterns;
CREATE TRIGGER trg_risk_patterns_updated_at
    BEFORE UPDATE ON risk_patterns
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

DROP TRIGGER IF EXISTS trg_differentiation_patterns_updated_at ON differentiation_patterns;
CREATE TRIGGER trg_differentiation_patterns_updated_at
    BEFORE UPDATE ON differentiation_patterns
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

DROP TRIGGER IF EXISTS trg_reference_projects_updated_at ON reference_projects;
CREATE TRIGGER trg_reference_projects_updated_at
    BEFORE UPDATE ON reference_projects
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

COMMIT;
