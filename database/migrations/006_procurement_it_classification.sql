ALTER TABLE procurement_graph.bid_notices
    ADD COLUMN IF NOT EXISTS is_it BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE procurement_graph.bid_notices
    ADD COLUMN IF NOT EXISTS it_category VARCHAR(40);
ALTER TABLE procurement_graph.bid_notices
    ADD COLUMN IF NOT EXISTS it_categories JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE procurement_graph.bid_notices
    ADD COLUMN IF NOT EXISTS classification_basis JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE procurement_graph.bid_notices
    ADD COLUMN IF NOT EXISTS it_classification_version VARCHAR(40);

CREATE INDEX IF NOT EXISTS ix_procurement_bid_notices_it
    ON procurement_graph.bid_notices(is_it, it_category);

ALTER TABLE procurement_graph.contracts
    ADD COLUMN IF NOT EXISTS is_it BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE procurement_graph.contracts
    ADD COLUMN IF NOT EXISTS it_category VARCHAR(40);
ALTER TABLE procurement_graph.contracts
    ADD COLUMN IF NOT EXISTS it_categories JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE procurement_graph.contracts
    ADD COLUMN IF NOT EXISTS classification_basis JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE procurement_graph.contracts
    ADD COLUMN IF NOT EXISTS it_classification_version VARCHAR(40);

CREATE INDEX IF NOT EXISTS ix_procurement_contracts_it
    ON procurement_graph.contracts(is_it, it_category);

ALTER TABLE procurement_graph.order_plans
    ADD COLUMN IF NOT EXISTS is_it BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE procurement_graph.order_plans
    ADD COLUMN IF NOT EXISTS it_category VARCHAR(40);
ALTER TABLE procurement_graph.order_plans
    ADD COLUMN IF NOT EXISTS it_categories JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE procurement_graph.order_plans
    ADD COLUMN IF NOT EXISTS classification_basis JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE procurement_graph.order_plans
    ADD COLUMN IF NOT EXISTS it_classification_version VARCHAR(40);

ALTER TABLE procurement_graph.prespecs
    ADD COLUMN IF NOT EXISTS is_it BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE procurement_graph.prespecs
    ADD COLUMN IF NOT EXISTS it_category VARCHAR(40);
ALTER TABLE procurement_graph.prespecs
    ADD COLUMN IF NOT EXISTS it_categories JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE procurement_graph.prespecs
    ADD COLUMN IF NOT EXISTS classification_basis JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE procurement_graph.prespecs
    ADD COLUMN IF NOT EXISTS it_classification_version VARCHAR(40);
