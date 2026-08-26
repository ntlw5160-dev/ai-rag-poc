CREATE SCHEMA IF NOT EXISTS procurement_graph;

CREATE TABLE IF NOT EXISTS procurement_graph.analysis_runs (
    analysis_run_id BIGSERIAL PRIMARY KEY,
    requested_by BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    question TEXT NOT NULL,
    question_type VARCHAR(50) NOT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'COMPLETED',
    filters_json JSONB,
    result_json JSONB NOT NULL,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_procurement_analysis_runs_user
    ON procurement_graph.analysis_runs(requested_by);
CREATE INDEX IF NOT EXISTS ix_procurement_analysis_runs_created
    ON procurement_graph.analysis_runs(created_at DESC);
