CREATE SCHEMA IF NOT EXISTS procurement_graph;

CREATE TABLE IF NOT EXISTS procurement_graph.agencies (
    agency_key VARCHAR(160) PRIMARY KEY,
    agency_code VARCHAR(40),
    name VARCHAR(300) NOT NULL,
    normalized_name VARCHAR(300) NOT NULL,
    source_roles JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_procurement_agencies_code
    ON procurement_graph.agencies(agency_code);
CREATE INDEX IF NOT EXISTS ix_procurement_agencies_name
    ON procurement_graph.agencies(normalized_name);

CREATE TABLE IF NOT EXISTS procurement_graph.suppliers (
    supplier_key VARCHAR(160) PRIMARY KEY,
    business_no VARCHAR(20),
    name VARCHAR(300) NOT NULL,
    normalized_name VARCHAR(300) NOT NULL,
    ceo_name VARCHAR(200),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_procurement_suppliers_business_no
    ON procurement_graph.suppliers(business_no);
CREATE INDEX IF NOT EXISTS ix_procurement_suppliers_name
    ON procurement_graph.suppliers(normalized_name);

CREATE TABLE IF NOT EXISTS procurement_graph.bid_notices (
    bid_key VARCHAR(180) PRIMARY KEY,
    bid_notice_no VARCHAR(80) NOT NULL,
    bid_notice_ord VARCHAR(20) NOT NULL DEFAULT '000',
    business_type VARCHAR(20) NOT NULL,
    title TEXT,
    notice_date TIMESTAMPTZ,
    close_date TIMESTAMPTZ,
    notice_agency_key VARCHAR(160),
    demand_agency_key VARCHAR(160),
    category_code VARCHAR(80),
    category_name VARCHAR(300),
    budget_amount NUMERIC,
    estimated_price NUMERIC,
    search_text TEXT NOT NULL DEFAULT '',
    technologies JSONB NOT NULL DEFAULT '[]'::jsonb,
    detail_url TEXT,
    raw_item JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_procurement_bid_notices_no
    ON procurement_graph.bid_notices(bid_notice_no, bid_notice_ord);
CREATE INDEX IF NOT EXISTS ix_procurement_bid_notices_agencies
    ON procurement_graph.bid_notices(notice_agency_key, demand_agency_key);
CREATE INDEX IF NOT EXISTS ix_procurement_bid_notices_date
    ON procurement_graph.bid_notices(notice_date);

CREATE TABLE IF NOT EXISTS procurement_graph.contracts (
    contract_key VARCHAR(180) PRIMARY KEY,
    unified_contract_no VARCHAR(80),
    decision_contract_no VARCHAR(80),
    bid_notice_no VARCHAR(80),
    business_type VARCHAR(20) NOT NULL,
    title TEXT,
    contract_date DATE,
    amount NUMERIC,
    total_amount NUMERIC,
    contract_agency_key VARCHAR(160),
    category_code VARCHAR(80),
    category_name VARCHAR(300),
    contract_method VARCHAR(200),
    search_text TEXT NOT NULL DEFAULT '',
    technologies JSONB NOT NULL DEFAULT '[]'::jsonb,
    detail_url TEXT,
    source_operations JSONB NOT NULL DEFAULT '[]'::jsonb,
    raw_item JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_procurement_contracts_notice
    ON procurement_graph.contracts(bid_notice_no);
CREATE INDEX IF NOT EXISTS ix_procurement_contracts_date
    ON procurement_graph.contracts(contract_date);

ALTER TABLE procurement_graph.contracts
    ADD COLUMN IF NOT EXISTS source_operations JSONB NOT NULL DEFAULT '[]'::jsonb;

CREATE TABLE IF NOT EXISTS procurement_graph.contract_demands (
    contract_key VARCHAR(180) NOT NULL,
    agency_key VARCHAR(160) NOT NULL,
    source_role VARCHAR(40) NOT NULL DEFAULT 'demand',
    PRIMARY KEY(contract_key, agency_key)
);

CREATE TABLE IF NOT EXISTS procurement_graph.contract_suppliers (
    contract_key VARCHAR(180) NOT NULL,
    supplier_key VARCHAR(160) NOT NULL,
    supplier_role VARCHAR(100),
    joint_method VARCHAR(100),
    share_rate NUMERIC,
    raw_item JSONB NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY(contract_key, supplier_key)
);

CREATE TABLE IF NOT EXISTS procurement_graph.bid_participations (
    bid_key VARCHAR(180) NOT NULL,
    supplier_key VARCHAR(160) NOT NULL,
    source_kind VARCHAR(40) NOT NULL,
    participation_role VARCHAR(40) NOT NULL,
    bid_amount NUMERIC,
    bid_rate NUMERIC,
    result_status VARCHAR(200),
    raw_item JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY(bid_key, supplier_key, source_kind, participation_role)
);

CREATE TABLE IF NOT EXISTS procurement_graph.order_plans (
    order_plan_key VARCHAR(180) PRIMARY KEY,
    business_type VARCHAR(20) NOT NULL,
    agency_key VARCHAR(160),
    title TEXT,
    order_year INTEGER,
    order_month INTEGER,
    planned_amount NUMERIC,
    category_code VARCHAR(80),
    category_name VARCHAR(300),
    bid_notice_numbers JSONB NOT NULL DEFAULT '[]'::jsonb,
    search_text TEXT NOT NULL DEFAULT '',
    technologies JSONB NOT NULL DEFAULT '[]'::jsonb,
    raw_item JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS procurement_graph.prespecs (
    prespec_key VARCHAR(180) PRIMARY KEY,
    business_type VARCHAR(20) NOT NULL,
    order_agency_key VARCHAR(160),
    demand_agency_key VARCHAR(160),
    title TEXT,
    receipt_date TIMESTAMPTZ,
    budget_amount NUMERIC,
    category_code VARCHAR(80),
    category_name VARCHAR(300),
    bid_notice_numbers JSONB NOT NULL DEFAULT '[]'::jsonb,
    search_text TEXT NOT NULL DEFAULT '',
    technologies JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_operations JSONB NOT NULL DEFAULT '[]'::jsonb,
    raw_item JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE procurement_graph.prespecs
    ADD COLUMN IF NOT EXISTS category_code VARCHAR(80);
ALTER TABLE procurement_graph.prespecs
    ADD COLUMN IF NOT EXISTS category_name VARCHAR(300);
ALTER TABLE procurement_graph.prespecs
    ADD COLUMN IF NOT EXISTS source_operations JSONB NOT NULL DEFAULT '[]'::jsonb;

CREATE TABLE IF NOT EXISTS procurement_graph.normalization_runs (
    id BIGSERIAL PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    status VARCHAR(20) NOT NULL DEFAULT 'running',
    start_month DATE,
    end_month DATE,
    raw_page_count INTEGER NOT NULL DEFAULT 0,
    normalized_item_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);
