-- =============================================================================
-- RFP Analysis System 2.0 migration
-- Run once against an existing rfp_analysis PostgreSQL database.
-- Example:
--   psql -h 10.11.11.13 -U rfp_user -d rfp_analysis -f 001_rfp_analysis_v2.sql
--
-- Take a database backup before running this file. Existing analysis results are
-- preserved. Re-run an analysis to create workbench data for a past document.
-- =============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS rfp_requirements (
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

CREATE TABLE IF NOT EXISTS requirement_evidences (
    requirement_evidence_id BIGSERIAL PRIMARY KEY,
    rfp_requirement_id      BIGINT       NOT NULL REFERENCES rfp_requirements (rfp_requirement_id) ON DELETE CASCADE,
    evidence_type           VARCHAR(30)  NOT NULL DEFAULT 'REQUIREMENT',
    page_no                 INTEGER,
    excerpt                 TEXT         NOT NULL,
    source_anchor           VARCHAR(200),
    created_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS bid_checklist_items (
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

CREATE TABLE IF NOT EXISTS rfp_issues (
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

CREATE INDEX IF NOT EXISTS idx_rfp_requirements_version_id ON rfp_requirements (analysis_version_id);
CREATE INDEX IF NOT EXISTS idx_rfp_requirements_category ON rfp_requirements (requirement_category);
CREATE INDEX IF NOT EXISTS idx_rfp_requirements_review_status ON rfp_requirements (review_status);
CREATE INDEX IF NOT EXISTS idx_requirement_evidences_requirement_id ON requirement_evidences (rfp_requirement_id);
CREATE INDEX IF NOT EXISTS idx_bid_checklist_items_version_id ON bid_checklist_items (analysis_version_id);
CREATE INDEX IF NOT EXISTS idx_bid_checklist_items_status ON bid_checklist_items (completion_status);
CREATE INDEX IF NOT EXISTS idx_rfp_issues_version_id ON rfp_issues (analysis_version_id);
CREATE INDEX IF NOT EXISTS idx_rfp_issues_status ON rfp_issues (status);

CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_rfp_requirements_updated_at ON rfp_requirements;
CREATE TRIGGER trg_rfp_requirements_updated_at
    BEFORE UPDATE ON rfp_requirements
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

DROP TRIGGER IF EXISTS trg_bid_checklist_items_updated_at ON bid_checklist_items;
CREATE TRIGGER trg_bid_checklist_items_updated_at
    BEFORE UPDATE ON bid_checklist_items
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

DROP TRIGGER IF EXISTS trg_rfp_issues_updated_at ON rfp_issues;
CREATE TRIGGER trg_rfp_issues_updated_at
    BEFORE UPDATE ON rfp_issues
    FOR EACH ROW EXECUTE PROCEDURE set_updated_at();

COMMIT;
