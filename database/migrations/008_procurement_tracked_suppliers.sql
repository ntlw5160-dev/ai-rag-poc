CREATE SCHEMA IF NOT EXISTS procurement_graph;

CREATE TABLE IF NOT EXISTS procurement_graph.tracked_suppliers (
    tracked_key VARCHAR(160) PRIMARY KEY,
    supplier_key VARCHAR(160) NOT NULL,
    business_no VARCHAR(20),
    name VARCHAR(300) NOT NULL,
    normalized_name VARCHAR(300) NOT NULL,
    is_our_company BOOLEAN NOT NULL DEFAULT FALSE,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    last_collected_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_tracked_suppliers_business_no
    ON procurement_graph.tracked_suppliers(business_no)
    WHERE business_no IS NOT NULL AND business_no <> '';
CREATE INDEX IF NOT EXISTS ix_tracked_suppliers_normalized_name
    ON procurement_graph.tracked_suppliers(normalized_name);

CREATE TABLE IF NOT EXISTS procurement_graph.tracked_supplier_collection_jobs (
    job_key VARCHAR(160) PRIMARY KEY,
    tracked_key VARCHAR(160) NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    business_types JSONB NOT NULL DEFAULT '[]'::jsonb,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    result_count INTEGER NOT NULL DEFAULT 0,
    participant_count INTEGER NOT NULL DEFAULT 0,
    contract_count INTEGER NOT NULL DEFAULT 0,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_tracked_supplier_jobs_status
    ON procurement_graph.tracked_supplier_collection_jobs(status, tracked_key);

ALTER TABLE procurement_graph.tracked_supplier_collection_jobs
    ADD COLUMN IF NOT EXISTS contract_count INTEGER NOT NULL DEFAULT 0;
