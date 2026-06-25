-- =============================================================================
-- Project Knowledge Card migration
-- Adds project-level proposal experience cards above raw knowledge chunks.
-- Example:
--   psql -h 10.11.11.13 -U rfp_user -d rfp_analysis -f 002_project_knowledge_cards.sql
-- =============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS project_knowledge_cards (
    knowledge_card_id      BIGSERIAL PRIMARY KEY,
    project_id             BIGINT      NOT NULL REFERENCES projects (project_id) ON DELETE CASCADE,
    document_id            BIGINT      NOT NULL REFERENCES documents (document_id) ON DELETE CASCADE,
    knowledge_job_id       BIGINT      REFERENCES knowledge_jobs (knowledge_job_id) ON DELETE SET NULL,
    card_category          VARCHAR(100),
    business_type          VARCHAR(200),
    environment            VARCHAR(200),
    requirements_json      JSONB,
    strategies_json        JSONB,
    differentiation_json   JSONB,
    risks_json             JSONB,
    checkpoints_json       JSONB,
    evidence_json          JSONB,
    summary                TEXT        NOT NULL,
    search_text            TEXT        NOT NULL,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_id, document_id)
);

CREATE INDEX IF NOT EXISTS idx_project_knowledge_cards_project ON project_knowledge_cards (project_id);
CREATE INDEX IF NOT EXISTS idx_project_knowledge_cards_document ON project_knowledge_cards (document_id);

CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_project_knowledge_cards_updated_at ON project_knowledge_cards;
CREATE TRIGGER trg_project_knowledge_cards_updated_at
    BEFORE UPDATE ON project_knowledge_cards
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

COMMIT;