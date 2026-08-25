CREATE SCHEMA IF NOT EXISTS procurement_graph;

CREATE TABLE IF NOT EXISTS procurement_graph.enrichment_jobs (
    id BIGSERIAL PRIMARY KEY,
    target_type VARCHAR(30) NOT NULL,
    target_key VARCHAR(180) NOT NULL,
    operation_name VARCHAR(120) NOT NULL,
    page_no INTEGER NOT NULL DEFAULT 1,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    total_count INTEGER,
    collected_count INTEGER NOT NULL DEFAULT 0,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(target_type, target_key, operation_name, page_no)
);

CREATE TABLE IF NOT EXISTS procurement_graph.enrichment_raw_pages (
    id BIGSERIAL PRIMARY KEY,
    enrichment_job_id BIGINT NOT NULL
        REFERENCES procurement_graph.enrichment_jobs(id),
    request_params JSONB NOT NULL,
    response_body JSONB NOT NULL,
    response_hash VARCHAR(64),
    item_count INTEGER NOT NULL DEFAULT 0,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(enrichment_job_id)
);

CREATE INDEX IF NOT EXISTS ix_enrichment_jobs_status
    ON procurement_graph.enrichment_jobs(target_type, status);

ALTER TABLE procurement_graph.bid_participations
    ADD COLUMN IF NOT EXISTS bid_rank INTEGER;
ALTER TABLE procurement_graph.bid_participations
    ADD COLUMN IF NOT EXISTS bid_datetime TIMESTAMPTZ;
ALTER TABLE procurement_graph.bid_participations
    ADD COLUMN IF NOT EXISTS price_score NUMERIC;
ALTER TABLE procurement_graph.bid_participations
    ADD COLUMN IF NOT EXISTS technology_score NUMERIC;
ALTER TABLE procurement_graph.bid_participations
    ADD COLUMN IF NOT EXISTS technology_raw_score NUMERIC;
ALTER TABLE procurement_graph.bid_participations
    ADD COLUMN IF NOT EXISTS total_score NUMERIC;
ALTER TABLE procurement_graph.bid_participations
    ADD COLUMN IF NOT EXISTS is_winner BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS procurement_graph.supplier_profiles (
    supplier_key VARCHAR(160) PRIMARY KEY,
    english_name VARCHAR(300),
    opening_date TIMESTAMPTZ,
    region_code VARCHAR(20),
    region_name VARCHAR(300),
    postal_code VARCHAR(20),
    address TEXT,
    detail_address TEXT,
    phone VARCHAR(80),
    fax VARCHAR(80),
    country_name VARCHAR(100),
    homepage TEXT,
    manufacturer_division_code VARCHAR(40),
    manufacturer_division_name VARCHAR(100),
    employee_count INTEGER,
    business_division_codes TEXT,
    business_division_names TEXT,
    head_office_division_name VARCHAR(100),
    registered_at TIMESTAMPTZ,
    changed_at TIMESTAMPTZ,
    raw_item JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS procurement_graph.agency_profiles (
    agency_key VARCHAR(160) PRIMARY KEY,
    business_no VARCHAR(20),
    corporation_registration_no VARCHAR(30),
    abbreviation_name VARCHAR(200),
    english_name VARCHAR(400),
    jurisdiction_name VARCHAR(300),
    institution_type_large VARCHAR(300),
    institution_type_middle VARCHAR(300),
    institution_type_small VARCHAR(300),
    business_condition_name VARCHAR(200),
    industry_name VARCHAR(200),
    region_code VARCHAR(20),
    region_name VARCHAR(300),
    postal_code VARCHAR(20),
    address TEXT,
    detail_address TEXT,
    phone VARCHAR(80),
    fax VARCHAR(80),
    homepage TEXT,
    top_level_agency_code VARCHAR(40),
    top_level_agency_name VARCHAR(300),
    registered_at TIMESTAMPTZ,
    changed_at TIMESTAMPTZ,
    raw_item JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS procurement_graph.supplier_industries (
    supplier_key VARCHAR(160) NOT NULL,
    industry_code VARCHAR(40) NOT NULL,
    industry_name VARCHAR(300),
    registered_at TIMESTAMPTZ,
    valid_until TIMESTAMPTZ,
    status_name VARCHAR(100),
    is_representative BOOLEAN NOT NULL DEFAULT FALSE,
    raw_item JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY(supplier_key, industry_code)
);

CREATE TABLE IF NOT EXISTS procurement_graph.supplier_products (
    supplier_key VARCHAR(160) NOT NULL,
    product_code VARCHAR(40) NOT NULL,
    product_name VARCHAR(300),
    registered_at TIMESTAMPTZ,
    changed_at TIMESTAMPTZ,
    is_representative BOOLEAN NOT NULL DEFAULT FALSE,
    is_manufacturer BOOLEAN NOT NULL DEFAULT FALSE,
    raw_item JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY(supplier_key, product_code)
);
